import socket
import time
import csv
import logging
import argparse
import os
import signal
import subprocess
import sys
from typing import Dict, Tuple, List
from protocol import TinyTelemV1Encoder, TelemetryPacket, MSG_DATA, MSG_HEARTBEAT

# Try to import psutil for CPU time tracking
try:
    import psutil
    PSUTIL_AVAILABLE = True
except ImportError:
    PSUTIL_AVAILABLE = False
    logging.warning("psutil not available - CPU time metrics will not be calculated")

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')


class TelemetryCollector:
    """Smart telemetry server - captures, stores, analyzes, and visualizes data"""
    
    def __init__(self, host: str, port: int, session_name: str = "telemetry_session"):
        self.host = host
        self.port = port
        self.session_name = session_name
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.settimeout(1.0)
        self.device_states: Dict[int, dict] = {}
        self.packet_buffer = []
        self.tcpdump_process = None
        self.packet_count = 0
        self.start_time = time.time()
        
        # CPU time tracking for performance metrics
        self.initial_cpu_times = None
        if PSUTIL_AVAILABLE:
            try:
                self.server_process = psutil.Process()
                self.initial_cpu_times = self.server_process.cpu_times()
            except Exception as e:
                logging.warning(f"Could not initialize CPU time tracking: {e}")
                self.server_process = None
        else:
            self.server_process = None
        
        # Track client metadata for advanced plots
        self.client_metadata: Dict[int, dict] = {}  # device_id -> {interval, batch_size, loss_rate, etc.}
        
        # Create output directories
        os.makedirs("output", exist_ok=True)
        # Create run-specific plots directory
        self.plot_dir = os.path.join("output", "plots", session_name)
        os.makedirs(self.plot_dir, exist_ok=True)
        
        # Single unified CSV for ALL data
        self.csv_filename = os.path.join("output", f"{session_name}.csv")
        
        # Load client configuration if available
        self.load_client_config()
        self.pcap_filename = os.path.join("output", f"{session_name}.pcap")
        
        # Initialize CSV
        self.initialize_csv()
        
        # Setup signal handlers for graceful shutdown
        signal.signal(signal.SIGINT, self.signal_handler)
        signal.signal(signal.SIGTERM, self.signal_handler)

    def initialize_csv(self):
        """Initialize single unified CSV file"""
        try:
            with open(self.csv_filename, 'w', newline='') as f:
                writer = csv.writer(f)
                writer.writerow([
                    'timestamp', 'device_id', 'seq', 'packet_time', 'arrival_time',
                    'duplicate_flag', 'gap_flag', 'msg_type', 'readings_count',
                    'checksum_flag', 'checksum_value', 'checksum_valid',
                    'packet_size_bytes', 'temperature', 'humidity', 'voltage',
                    'processing_delay_ms'
                ])
            logging.info(f"✓ Initialized CSV: {self.csv_filename}")
        except Exception as e:
            logging.error(f"Error initializing CSV: {e}")
            raise
    
    def start_pcap_capture(self):
        """Start packet capture"""
        if os.name == 'nt':
            logging.warning("Windows: PCAP capture not supported (tcpdump unavailable)")
            logging.warning(f"  PCAP file would be: {self.pcap_filename}")
            return
        
        try:
            # Check if tcpdump is available
            tcpdump_check = subprocess.run(['which', 'tcpdump'], 
                                          capture_output=True, text=True)
            if tcpdump_check.returncode != 0:
                logging.warning("tcpdump not found in PATH")
                logging.warning(f"  PCAP file would be: {self.pcap_filename}")
                return
            
            # Check if we can run tcpdump without sudo (some systems allow this)
            # Try non-interactive sudo first (requires passwordless sudo or cached credentials)
            abs_pcap_path = os.path.abspath(self.pcap_filename)
            
            # Strategy: Try multiple approaches in order of preference
            # 1. Try passwordless sudo (sudo -n)
            # 2. Try without sudo (some systems allow this)
            # 3. If both fail, skip PCAP with clear instructions
            
            # Check 1: Passwordless sudo available?
            sudo_check = subprocess.run(['sudo', '-n', 'true'], 
                                       capture_output=True, 
                                       timeout=2)
            
            if sudo_check.returncode == 0:
                # Passwordless sudo available - use it
                cmd = ['sudo', '-n', 'tcpdump', '-i', 'lo', '-w', abs_pcap_path, 
                       'port', str(self.port)]
                logging.info(f"Starting packet capture (passwordless sudo)...")
            else:
                # Check 2: Can we run tcpdump without sudo?
                # Test by trying to list interfaces (doesn't require capture)
                test_cmd = ['tcpdump', '-D']
                test_result = subprocess.run(test_cmd, capture_output=True, timeout=2)
                
                if test_result.returncode == 0:
                    # tcpdump works without sudo - try capture
                    cmd = ['tcpdump', '-i', 'lo', '-w', abs_pcap_path, 
                           'port', str(self.port)]
                    logging.info(f"Starting packet capture (no sudo needed)...")
                else:
                    # Need sudo but passwordless not available
                    username = os.getenv('USER', 'your_username')
                    logging.warning("⚠️  PCAP capture requires sudo, but passwordless sudo not configured")
                    logging.warning("  PCAP capture will be skipped.")
                    logging.warning("  Solutions:")
                    logging.warning("    1. Run server with sudo: sudo python3 server.py --session manual_test")
                    logging.warning("    2. Configure passwordless sudo for tcpdump:")
                    logging.warning(f"       echo '{username} ALL=(ALL) NOPASSWD: /usr/sbin/tcpdump' | sudo tee /etc/sudoers.d/tcpdump")
                    logging.warning("    3. Continue without PCAP (CSV logging will still work)")
                    logging.warning(f"  PCAP file would be: {abs_pcap_path}")
                    return
            
            logging.info(f"  Command: {' '.join(cmd)}")
            logging.info(f"  PCAP file: {abs_pcap_path}")
            
            # Start tcpdump process
            # Use shell=False but handle sudo password prompt
            self.tcpdump_process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL  # Don't allow stdin (prevents hanging on password prompt)
            )
            
            # Wait a moment and check if process started successfully
            time.sleep(2)  # Increased wait time for sudo prompt
            
            if self.tcpdump_process.poll() is not None:
                # Process exited immediately - likely permission error or password prompt failed
                stdout, stderr = self.tcpdump_process.communicate()
                error_msg = stderr.decode() if stderr else stdout.decode() if stdout else "Unknown error"
                
                if "password" in error_msg.lower() or "sudo" in error_msg.lower():
                    logging.error("✗ tcpdump failed: sudo password required but cannot be provided interactively")
                    logging.error("  Solutions:")
                    logging.error("    1. Run server with sudo: sudo python server.py")
                    logging.error("    2. Configure passwordless sudo for tcpdump:")
                    logging.error("       echo 'your_username ALL=(ALL) NOPASSWD: /usr/sbin/tcpdump' | sudo tee /etc/sudoers.d/tcpdump")
                    logging.error("    3. Use CAP_NET_RAW capability: sudo setcap cap_net_raw,cap_net_admin=eip /usr/sbin/tcpdump")
                else:
                    logging.error(f"✗ tcpdump failed to start: {error_msg}")
                
                logging.warning(f"  PCAP capture disabled. File would be: {abs_pcap_path}")
                self.tcpdump_process = None
                return
            
            # Verify tcpdump is actually running and capturing
            time.sleep(0.5)
            if self.tcpdump_process.poll() is not None:
                # Process died after initial check
                stdout, stderr = self.tcpdump_process.communicate()
                error_msg = stderr.decode() if stderr else "Process exited"
                logging.error(f"✗ tcpdump process exited: {error_msg}")
                self.tcpdump_process = None
                return
            
            logging.info(f"✓ PCAP capture started successfully")
            logging.info(f"  Saving to: {abs_pcap_path}")
            logging.info(f"  Process PID: {self.tcpdump_process.pid}")
            
        except FileNotFoundError:
            logging.warning("tcpdump command not found")
            logging.warning(f"  PCAP file would be: {self.pcap_filename}")
        except subprocess.TimeoutExpired:
            logging.warning("tcpdump check timed out")
            logging.warning(f"  PCAP file would be: {self.pcap_filename}")
        except Exception as e:
            logging.error(f"Failed to start tcpdump: {e}")
            logging.error(f"  PCAP file would be: {self.pcap_filename}")
            import traceback
            traceback.print_exc()
    
    def stop_pcap_capture(self):
        """Stop packet capture"""
        if self.tcpdump_process:
            logging.info("Stopping packet capture...")
            self.tcpdump_process.terminate()
            try:
                self.tcpdump_process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                logging.warning("tcpdump didn't stop gracefully, forcing kill...")
                self.tcpdump_process.kill()
                self.tcpdump_process.wait()
            
            self.tcpdump_process = None
            
            # Verify PCAP file was created
            abs_pcap_path = os.path.abspath(self.pcap_filename)
            if os.path.exists(abs_pcap_path):
                file_size = os.path.getsize(abs_pcap_path)
                logging.info(f"✓ PCAP saved: {abs_pcap_path}")
                logging.info(f"  File size: {file_size:,} bytes")
            else:
                logging.warning(f"⚠️  PCAP file not found: {abs_pcap_path}")
                logging.warning("  Packet capture may have failed")

    def signal_handler(self, signum, frame):
        """Handle shutdown signals gracefully"""
        logging.info(f"\n{'='*70}")
        logging.info("Shutdown signal received - analyzing data and generating plots...")
        logging.info(f"{'='*70}")
        self.shutdown()
        sys.exit(0)

    def calculate_packet_size(self, packet: TelemetryPacket) -> int:
        """Calculate estimated packet size in bytes"""
        header_size = 14  # 12 header + 2 checksum
        readings_size = len(packet.readings) * 12  # 12 bytes per reading
        return header_size + readings_size


    def log_packet(self, packet: TelemetryPacket, arrival_time: float,
                   duplicate: bool, gap: bool):
        """Log packet to unified CSV"""
        try:
            timestamp_str = time.strftime("%Y-%m-%d %H:%M:%S")
            processing_delay = (arrival_time - packet.timestamp) * 1000

            with open(self.csv_filename, 'a', newline='') as f:
                writer = csv.writer(f)
                
                # Log each reading separately for data packets
                if packet.msg_type == MSG_DATA and packet.readings:
                    for reading in packet.readings:
                        writer.writerow([
                            timestamp_str, packet.device_id, packet.sequence,
                            packet.timestamp, arrival_time, int(duplicate), int(gap),
                            packet.msg_type, packet.payload_size, int(packet.checksum_flag),
                            packet.checksum, int(packet.checksum_valid),
                            self.calculate_packet_size(packet),
                            reading.temperature, reading.humidity, reading.voltage,
                            processing_delay
                        ])
                else:
                    # Heartbeat packets
                    writer.writerow([
                        timestamp_str, packet.device_id, packet.sequence,
                        packet.timestamp, arrival_time, int(duplicate), int(gap),
                        packet.msg_type, packet.payload_size, int(packet.checksum_flag),
                        packet.checksum, int(packet.checksum_valid),
                        self.calculate_packet_size(packet),
                        None, None, None, processing_delay
                    ])

        except Exception as e:
            logging.error(f"Error logging packet: {e}")

    def update_device_state(self, device_id: int, sequence: int, timestamp: int) -> Tuple[bool, bool]:
        """Update device state and check for duplicates/gaps"""
        duplicate = False
        gap = False

        if device_id not in self.device_states:
            self.device_states[device_id] = {'last_sequence': sequence, 'last_timestamp': timestamp}
        else:
            state = self.device_states[device_id]

            # Check for duplicate
            if sequence == state['last_sequence']:
                duplicate = True
            # Check for gap (account for sequence wrap-around)
            elif (sequence > state['last_sequence'] + 1) and not (state['last_sequence'] > 65000 and sequence < 1000):
                gap = True

            # Update state
            state['last_sequence'] = sequence
            state['last_timestamp'] = timestamp

        return duplicate, gap

    def reorder_by_timestamp(self):
        """Reorder buffered packets by timestamp"""
        if not self.packet_buffer:
            return

        self.packet_buffer.sort(key=lambda p: p.timestamp)
        logging.info(f"Reordered {len(self.packet_buffer)} packets by timestamp")

        # Process and clear buffer
        for packet in self.packet_buffer:
            self.process_packet_ordered(packet)
        self.packet_buffer.clear()

    def process_packet_ordered(self, packet: TelemetryPacket):
        """Process a single packet (for ordered processing)"""
        pass  # Simplified - just for buffer management
    
    def save_cpu_metrics(self, total_cpu_time):
        """Save CPU time metrics to JSON file for aggregation"""
        if total_cpu_time is None:
            return
        
        try:
            import json
            metrics_file = os.path.join("output", f"{self.session_name}_metrics.json")
            metrics = {
                'session_name': self.session_name,
                'total_cpu_time_seconds': total_cpu_time,
                'total_packets': self.packet_count,
                'timestamp': time.time()
            }
            
            with open(metrics_file, 'w') as f:
                json.dump(metrics, f, indent=2)
            
            logging.info(f"CPU metrics saved to {metrics_file}")
        except Exception as e:
            logging.warning(f"Could not save CPU metrics: {e}")
    
    def shutdown(self):
        """Graceful shutdown with analysis and plot generation"""
        logging.info(f"\n{'='*70}")
        logging.info("SHUTTING DOWN SERVER")
        logging.info(f"{'='*70}")
        
        # Process remaining buffered packets
        if self.packet_buffer:
            self.reorder_by_timestamp()
        
        # Stop PCAP capture
        self.stop_pcap_capture()
        
        # Calculate runtime and CPU time
        runtime = time.time() - self.start_time
        total_cpu_time = None
        
        if PSUTIL_AVAILABLE and self.server_process is not None and self.initial_cpu_times is not None:
            try:
                final_cpu_times = self.server_process.cpu_times()
                cpu_user = final_cpu_times.user - self.initial_cpu_times.user
                cpu_system = final_cpu_times.system - self.initial_cpu_times.system
                total_cpu_time = cpu_user + cpu_system
                logging.info(f"Runtime: {runtime:.1f} seconds")
                logging.info(f"Total CPU time: {total_cpu_time:.3f} seconds (user: {cpu_user:.3f}s, system: {cpu_system:.3f}s)")
            except Exception as e:
                logging.warning(f"Could not calculate CPU time: {e}")
                total_cpu_time = None
        
        if total_cpu_time is None:
            logging.info(f"Runtime: {runtime:.1f} seconds")
        
        logging.info(f"Total packets received: {self.packet_count}")
        
        # Store CPU time for statistics
        self.total_cpu_time = total_cpu_time
        
        # Save CPU time to metrics file for aggregation
        self.save_cpu_metrics(total_cpu_time)
        
        # Analyze data and generate plots
        self.analyze_and_visualize()
        
        logging.info(f"{'='*70}")
        logging.info("SHUTDOWN COMPLETE")
        logging.info(f"{'='*70}")
    
    def analyze_and_visualize(self):
        """Analyze collected data and generate plots"""
        logging.info(f"\n{'='*70}")
        logging.info("ANALYZING DATA AND GENERATING VISUALIZATIONS")
        logging.info(f"{'='*70}")
        
        try:
            import pandas as pd
            import matplotlib
            matplotlib.use('Agg')  # Non-interactive backend
            import matplotlib.pyplot as plt
            
            # Read CSV
            if not os.path.exists(self.csv_filename):
                logging.warning("No data file found")
                return
            
            df = pd.read_csv(self.csv_filename)
            logging.info(f"Loaded {len(df)} records from CSV")
            
            if len(df) == 0:
                logging.warning("No data to analyze")
                return
            
            # Calculate metrics (pass CPU time if available)
            self.print_statistics(df, self.total_cpu_time if hasattr(self, 'total_cpu_time') else None)
            
            # Generate plots
            logging.info("Starting plot generation...")
            self.generate_plots(df)
            logging.info("✓ Plot generation complete")
            
        except ImportError as e:
            logging.error(f"Missing required library: {e}")
            logging.error("Install with: pip install pandas matplotlib")
            import traceback
            traceback.print_exc()
        except Exception as e:
            logging.error(f"Error during analysis: {e}")
            import traceback
            traceback.print_exc()
            raise  # Re-raise to ensure we know about the error
    
    def print_statistics(self, df, total_cpu_time=None):
        """Print comprehensive statistics"""
        logging.info(f"\n{'-'*70}")
        logging.info("DATA STATISTICS")
        logging.info(f"{'-'*70}")
        
        # Overall stats
        total_packets = len(df)
        unique_devices = df['device_id'].nunique()
        data_packets = len(df[df['msg_type'] == 0])
        heartbeat_packets = len(df[df['msg_type'] == 1])
        
        logging.info(f"Total packets: {total_packets}")
        logging.info(f"Unique devices: {unique_devices}")
        logging.info(f"Data packets: {data_packets}")
        logging.info(f"Heartbeat packets: {heartbeat_packets}")
        
        # Calculate total readings (only data packets with sensor readings)
        total_readings = len(df[df['temperature'].notna()])
        
        # Calculate overall CPU time per reading if available
        if total_cpu_time is not None and total_readings > 0:
            overall_cpu_ms_per_reading = (total_cpu_time * 1000) / total_readings
            logging.info(f"Total readings: {total_readings}")
            logging.info(f"Overall CPU time per reading: {overall_cpu_ms_per_reading:.3f} ms")
        
        # Per-device stats
        logging.info(f"\n{'-'*70}")
        logging.info("PER-DEVICE STATISTICS")
        logging.info(f"{'-'*70}")
        
        for device_id in sorted(df['device_id'].unique()):
            device_data = df[df['device_id'] == device_id]
            packets = len(device_data)
            duplicates = device_data['duplicate_flag'].sum()
            gaps = device_data['gap_flag'].sum()
            dup_rate = (duplicates / packets * 100) if packets > 0 else 0
            
            # Count readings for this device (data packets with sensor readings)
            device_readings = len(device_data[device_data['temperature'].notna()])
            
            logging.info(f"Device {device_id}:")
            logging.info(f"  Packets: {packets}")
            logging.info(f"  Readings: {device_readings}")
            logging.info(f"  Duplicates: {duplicates} ({dup_rate:.2f}%)")
            logging.info(f"  Gaps: {gaps}")
            
            # Calculate CPU time per reading for this device
            if total_cpu_time is not None and total_readings > 0 and device_readings > 0:
                # Allocate CPU time proportionally based on number of readings
                device_cpu_time = (total_cpu_time * device_readings) / total_readings
                cpu_ms_per_reading = (device_cpu_time * 1000) / device_readings
                logging.info(f"  CPU time per reading: {cpu_ms_per_reading:.3f} ms")
            elif total_cpu_time is None:
                logging.info(f"  CPU time per reading: N/A (psutil not available)")
        
        # Sensor statistics (only for data packets with readings)
        sensor_data = df[df['temperature'].notna()]
        if len(sensor_data) > 0:
            logging.info(f"\n{'-'*70}")
            logging.info("SENSOR STATISTICS (Min/Median/Max)")
            logging.info(f"{'-'*70}")
            
            # Calculate statistics for each sensor
            for sensor_name, column, unit in [
                ('Temperature', 'temperature', '°C'),
                ('Humidity', 'humidity', '%'),
                ('Voltage', 'voltage', 'V')
            ]:
                # Use pandas Series methods (not numpy array methods)
                series = sensor_data[column]
                min_val = float(series.min())
                median_val = float(series.median())
                max_val = float(series.max())
                range_val = max_val - min_val
                std_val = float(series.std())
                
                logging.info(f"{sensor_name}:")
                logging.info(f"  Min:    {min_val:.2f}{unit}")
                logging.info(f"  Median: {median_val:.2f}{unit}")
                logging.info(f"  Max:    {max_val:.2f}{unit}")
                logging.info(f"  Range:  {range_val:.2f}{unit}")
                logging.info(f"  Std Dev: {std_val:.2f}{unit}")
                logging.info("")
            
            # Variance explanation
            logging.info(f"{'-'*70}")
            logging.info("VARIANCE EXPLANATION")
            logging.info(f"{'-'*70}")
            logging.info("Observed variance in sensor readings is due to:")
            logging.info("  1. Random sensor noise simulation (intentional)")
            logging.info("  2. Network conditions (packet loss, jitter)")
            logging.info("  3. System timing variations")
            logging.info("  4. Natural sensor measurement variability")
            logging.info("")
            logging.info("The median provides a robust central tendency measure")
            logging.info("that is less affected by outliers than the mean.")
            logging.info("")
        
        logging.info(f"{'-'*70}")
    
    def register_client_metadata(self, device_id: int, interval: int = None, 
                                 batch_size: int = None, loss_rate: float = 0.0):
        """Register client configuration metadata for plotting"""
        self.client_metadata[device_id] = {
            'interval': interval,
            'batch_size': batch_size,
            'loss_rate': loss_rate
        }
    
    def load_client_config(self):
        """Load client configuration from JSON file written by test_runner"""
        import json
        
        config_file = os.path.join('output', f'{self.session_name}_config.json')
        if os.path.exists(config_file):
            try:
                with open(config_file, 'r') as f:
                    config = json.load(f)
                
                # Convert string keys to int and store
                for device_id_str, metadata in config.items():
                    device_id = int(device_id_str)
                    self.client_metadata[device_id] = metadata
                
                logging.info(f"✓ Loaded configuration for {len(self.client_metadata)} devices from {config_file}")
                for device_id, meta in self.client_metadata.items():
                    logging.info(f"  Device {device_id}: interval={meta['interval']}s, "
                               f"batch={meta['batch_size']}, loss={meta['loss_rate']}%, "
                               f"jitter={meta['jitter_ms']}ms")
            except Exception as e:
                logging.warning(f"Could not load client config: {e}")
                logging.info("Will infer metadata from packet patterns")
    
    def infer_client_metadata(self, df):
        """Infer client metadata from packet patterns"""
        import pandas as pd
        
        for device_id in df['device_id'].unique():
            if device_id not in self.client_metadata:
                device_data = df[df['device_id'] == device_id]
                
                # Group by packet (seq + arrival_time) to get unique packets
                # Since CSV has one row per reading, we need to deduplicate packets
                packets = device_data.groupby(['seq', 'arrival_time']).first().reset_index()
                packets = packets.sort_values('arrival_time')
                
                # Infer interval from PACKET timing (not reading timing)
                if len(packets) > 1:
                    packet_times = packets['arrival_time'].values
                    intervals = []
                    
                    # Calculate intervals between consecutive packets
                    for i in range(1, len(packet_times)):
                        interval = packet_times[i] - packet_times[i-1]
                        if interval > 0.5:  # Filter out noise (must be > 500ms)
                            intervals.append(interval)
                    
                    if intervals:
                        # Use median instead of mean (more robust to outliers)
                        median_interval = sorted(intervals)[len(intervals) // 2]
                        
                        # Smart rounding: round to nearest common interval (1, 5, 10, 30, 60)
                        common_intervals = [1, 5, 10, 30, 60]
                        inferred_interval = min(common_intervals, 
                                               key=lambda x: abs(x - median_interval))
                    else:
                        median_interval = 0.0
                        inferred_interval = 1
                else:
                    inferred_interval = 1
                
                # Infer batch size from readings_count (max value for data packets)
                data_packets = device_data[device_data['msg_type'] == 0]
                if len(data_packets) > 0:
                    inferred_batch = int(data_packets['readings_count'].max())
                else:
                    inferred_batch = 1
                
                # Infer loss rate from gaps (more conservative estimate)
                gap_count = packets['gap_flag'].sum()
                total_packets = len(packets)
                if total_packets > 0 and gap_count > 0:
                    inferred_loss = round((gap_count / total_packets) * 100, 1)
                else:
                    inferred_loss = 0.0
                
                self.client_metadata[device_id] = {
                    'interval': inferred_interval,
                    'batch_size': inferred_batch,
                    'loss_rate': inferred_loss
                }
                
                logging.info(f"Inferred metadata for device {device_id}: "
                           f"interval={inferred_interval}s (from {len(intervals)} samples, "
                           f"median={median_interval if intervals else 0:.1f}s), "
                           f"batch={inferred_batch}, loss={inferred_loss}%")
    
    def generate_plots(self, df):
        """Generate visualization plots"""
        import matplotlib.pyplot as plt
        
        logging.info(f"\nGenerating plots...")
        logging.info(f"  Plot directory: {self.plot_dir}")
        
        # Verify plot directory exists
        if not os.path.exists(self.plot_dir):
            logging.warning(f"Plot directory doesn't exist, creating: {self.plot_dir}")
            os.makedirs(self.plot_dir, exist_ok=True)
        
        # Infer client metadata if not explicitly provided
        logging.info("  Inferring client metadata...")
        self.infer_client_metadata(df)
        
        # Original 3 plots
        logging.info("  Generating plot 1/5: packets_per_device...")
        self.plot_packets_per_device(df, self.plot_dir)
        logging.info("  Generating plot 2/5: temperature_over_time...")
        self.plot_temperature_over_time(df, self.plot_dir)
        logging.info("  Generating plot 3/5: quality_metrics...")
        self.plot_quality_metrics(df, self.plot_dir)
        
        # Advanced plots (if we have enough data variety)
        logging.info("  Generating plot 4/5: bytes_per_report_vs_interval...")
        self.plot_bytes_per_report_vs_interval(df, self.plot_dir)
        logging.info("  Generating plot 5/5: duplicate_rate_vs_loss...")
        self.plot_duplicate_rate_vs_loss(df, self.plot_dir)
        
        logging.info(f"✓ All plots saved to {self.plot_dir}/")
        
        # Verify plots were created
        plot_files = [
            'packets_per_device.png',
            'temperature_over_time.png',
            'quality_metrics.png',
            'bytes_per_report_vs_interval.png',
            'duplicate_rate_vs_loss.png'
        ]
        for plot_file in plot_files:
            plot_path = os.path.join(self.plot_dir, plot_file)
            if os.path.exists(plot_path):
                file_size = os.path.getsize(plot_path)
                logging.info(f"  ✓ {plot_file} ({file_size:,} bytes)")
            else:
                logging.warning(f"  ⚠️  {plot_file} not found!")
    
    def plot_packets_per_device(self, df, plot_dir):
        """Plot packet counts per device"""
        import matplotlib.pyplot as plt
        
        plt.figure(figsize=(10, 6))
        device_counts = df.groupby('device_id').size().sort_index()
        
        plt.bar(device_counts.index.astype(str), device_counts.values, color='#2E86AB')
        plt.xlabel('Device ID', fontsize=12, fontweight='bold')
        plt.ylabel('Number of Packets', fontsize=12, fontweight='bold')
        plt.title('Packets Received per Device', fontsize=14, fontweight='bold')
        plt.grid(True, alpha=0.3, axis='y')
        
        # Add value labels on bars
        for idx, val in zip(device_counts.index, device_counts.values):
            plt.text(str(idx), val, str(val), ha='center', va='bottom', fontweight='bold')
        
        plt.tight_layout()
        plt.savefig(os.path.join(plot_dir, 'packets_per_device.png'), dpi=300)
        plt.close()
        logging.info("  ✓ packets_per_device.png")
    
    def plot_temperature_over_time(self, df, plot_dir):
        """Plot temperature readings over time"""
        import matplotlib.pyplot as plt
        
        sensor_data = df[df['temperature'].notna()].copy()
        if len(sensor_data) == 0:
            return
        
        plt.figure(figsize=(12, 6))
        
        for device_id in sorted(sensor_data['device_id'].unique()):
            device_temps = sensor_data[sensor_data['device_id'] == device_id]
            plt.plot(range(len(device_temps)), device_temps['temperature'], 
                    marker='o', markersize=3, label=f'Device {device_id}', alpha=0.7)
        
        plt.xlabel('Reading Number', fontsize=12, fontweight='bold')
        plt.ylabel('Temperature (°C)', fontsize=12, fontweight='bold')
        plt.title('Temperature Readings Over Time', fontsize=14, fontweight='bold')
        plt.legend()
        plt.grid(True, alpha=0.3)
        plt.tight_layout()
        plt.savefig(os.path.join(plot_dir, 'temperature_over_time.png'), dpi=300)
        plt.close()
        logging.info("  ✓ temperature_over_time.png")
    
    def plot_quality_metrics(self, df, plot_dir):
        """Plot duplicate and gap rates per device"""
        import matplotlib.pyplot as plt
        import numpy as np
        
        devices = sorted(df['device_id'].unique())
        dup_rates = []
        gap_rates = []
        
        for device_id in devices:
            device_data = df[df['device_id'] == device_id]
            packets = len(device_data)
            dup_rates.append(device_data['duplicate_flag'].sum() / packets * 100 if packets > 0 else 0)
            gap_rates.append(device_data['gap_flag'].sum() / packets * 100 if packets > 0 else 0)
        
        fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 6))
        
        # Duplicate rates
        ax1.bar([str(d) for d in devices], dup_rates, color='#A23B72')
        ax1.set_xlabel('Device ID', fontsize=12, fontweight='bold')
        ax1.set_ylabel('Duplicate Rate (%)', fontsize=12, fontweight='bold')
        ax1.set_title('Duplicate Detection Rate per Device', fontsize=12, fontweight='bold')
        ax1.grid(True, alpha=0.3, axis='y')
        
        # Gap rates
        ax2.bar([str(d) for d in devices], gap_rates, color='#F18F01')
        ax2.set_xlabel('Device ID', fontsize=12, fontweight='bold')
        ax2.set_ylabel('Gap Rate (%)', fontsize=12, fontweight='bold')
        ax2.set_title('Gap Detection Rate per Device', fontsize=12, fontweight='bold')
        ax2.grid(True, alpha=0.3, axis='y')
        
        plt.tight_layout()
        plt.savefig(os.path.join(plot_dir, 'quality_metrics.png'), dpi=300)
        plt.close()
        logging.info("  ✓ quality_metrics.png")
    
    def plot_bytes_per_report_vs_interval(self, df, plot_dir):
        """Plot bytes per report vs reporting interval"""
        import matplotlib.pyplot as plt
        
        # Group by device and calculate metrics
        plot_data = []
        for device_id in sorted(df['device_id'].unique()):
            device_data = df[df['device_id'] == device_id]
            metadata = self.client_metadata.get(device_id, {})
            interval = metadata.get('interval', 1)
            
            # Calculate average bytes per report
            total_readings = device_data['readings_count'].sum()
            if total_readings > 0:
                total_bytes = 0
                for _, row in device_data.iterrows():
                    readings = row['readings_count']
                    packet_bytes = 14 + (readings * 12)  # Header + payload
                    total_bytes += packet_bytes
                bytes_per_report = total_bytes / total_readings
                
                plot_data.append({
                    'interval': interval,
                    'bytes_per_report': bytes_per_report
                })
        
        if not plot_data or len(plot_data) < 2:
            logging.info("  ⚠️ Not enough data variety for bytes_per_report_vs_interval plot")
            return
        
        # Group by interval and average
        import pandas as pd
        plot_df = pd.DataFrame(plot_data)
        grouped = plot_df.groupby('interval')['bytes_per_report'].mean().reset_index()
        grouped = grouped.sort_values('interval')
        
        # Create plot
        plt.figure(figsize=(10, 6))
        plt.plot(grouped['interval'], grouped['bytes_per_report'], 
                marker='o', linewidth=2, markersize=10, color='#2E86AB')
        plt.xlabel('Reporting Interval (seconds)', fontsize=12, fontweight='bold')
        plt.ylabel('Average Bytes per Report\n(Header + Payload)', fontsize=12, fontweight='bold')
        plt.title('Bytes per Report vs Reporting Interval', fontsize=14, fontweight='bold')
        plt.grid(True, alpha=0.3, linestyle='--')
        
        # Format x-axis
        plt.xticks(grouped['interval'], [f'{int(x)} s' for x in grouped['interval']])
        
        # Add value labels
        for _, row in grouped.iterrows():
            plt.annotate(f'{row["bytes_per_report"]:.1f} B',
                        xy=(row['interval'], row['bytes_per_report']),
                        xytext=(0, 10), textcoords='offset points',
                        fontsize=10, fontweight='bold', ha='center')
        
        plt.tight_layout()
        plt.savefig(os.path.join(plot_dir, 'bytes_per_report_vs_interval.png'), dpi=300)
        plt.close()
        logging.info("  ✓ bytes_per_report_vs_interval.png")
    
    def plot_duplicate_rate_vs_loss(self, df, plot_dir):
        """Plot duplicate rate vs packet loss level"""
        import matplotlib.pyplot as plt
        import pandas as pd
        
        # Group by device and calculate metrics
        plot_data = []
        for device_id in sorted(df['device_id'].unique()):
            device_data = df[df['device_id'] == device_id]
            metadata = self.client_metadata.get(device_id, {})
            loss_rate = metadata.get('loss_rate', 0.0)
            
            # Calculate duplicate rate
            packets = len(device_data)
            if packets > 0:
                duplicate_rate = device_data['duplicate_flag'].sum() / packets
                
                plot_data.append({
                    'loss_percent': loss_rate,
                    'duplicate_rate': duplicate_rate
                })
        
        if not plot_data or len(set(d['loss_percent'] for d in plot_data)) < 2:
            logging.info("  ⚠️ Not enough loss rate variety for duplicate_rate_vs_loss plot")
            return
        
        # Group by loss rate and average
        plot_df = pd.DataFrame(plot_data)
        grouped = plot_df.groupby('loss_percent')['duplicate_rate'].mean().reset_index()
        grouped = grouped.sort_values('loss_percent')
        
        # Create plot
        plt.figure(figsize=(10, 6))
        plt.plot(grouped['loss_percent'], grouped['duplicate_rate'], 
                marker='s', linewidth=2, markersize=12, color='#A23B72')
        plt.xlabel('Packet Loss Level (%)', fontsize=12, fontweight='bold')
        plt.ylabel('Fraction of Duplicate Messages\n(Detected by Server)', fontsize=12, fontweight='bold')
        plt.title('Duplicate Rate vs Packet Loss', fontsize=14, fontweight='bold')
        plt.grid(True, alpha=0.3, linestyle='--')
        
        # Format axes
        plt.gca().yaxis.set_major_formatter(plt.FuncFormatter(lambda y, _: f'{y:.3f}'))
        
        # Add value labels
        for _, row in grouped.iterrows():
            plt.annotate(f'{row["duplicate_rate"]:.3f}',
                        xy=(row['loss_percent'], row['duplicate_rate']),
                        xytext=(0, 10), textcoords='offset points',
                        fontsize=10, fontweight='bold', ha='center')
        
        plt.tight_layout()
        plt.savefig(os.path.join(plot_dir, 'duplicate_rate_vs_loss.png'), dpi=300)
        plt.close()
        logging.info("  ✓ duplicate_rate_vs_loss.png")

    def start(self):
        """Start the telemetry collector server"""
        try:
            # Allow socket reuse to avoid "Address already in use" errors
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.socket.bind((self.host, self.port))
            logging.info(f"{'='*70}")
            logging.info(f"TELEMETRY SERVER STARTED")
            logging.info(f"{'='*70}")
            logging.info(f"Host: {self.host}:{self.port}")
            logging.info(f"Session: {self.session_name}")
            logging.info(f"CSV: {self.csv_filename}")
            logging.info(f"PCAP: {self.pcap_filename}")
            logging.info(f"{'='*70}")
            
            # Start packet capture
            self.start_pcap_capture()
            
            logging.info("Waiting for incoming packets...")
            logging.info("Press Ctrl+C to stop and analyze data")
            logging.info(f"{'='*70}\n")

            reorder_interval = 10

            while True:
                try:
                    data, addr = self.socket.recvfrom(212)
                    arrival_time = time.time()
                    self.packet_count += 1

                    # Parse packet
                    packet = TinyTelemV1Encoder.parse_packet(data)
                    if not packet:
                        logging.warning(f"Failed to parse packet from {addr}")
                        continue

                    # Update device state and detect issues
                    duplicate, gap = self.update_device_state(
                        packet.device_id, packet.sequence, packet.timestamp)

                    # Log packet
                    self.log_packet(packet, arrival_time, duplicate, gap)

                    # Buffer for reordering
                    self.packet_buffer.append(packet)

                    # Log reception
                    if self.packet_count % 100 == 0:
                        logging.info(f"Progress: {self.packet_count} packets received")

                    # Periodic reordering
                    if len(self.packet_buffer) >= reorder_interval:
                        self.reorder_by_timestamp()

                except socket.timeout:
                    continue
                except Exception as e:
                    logging.error(f"Error receiving packet: {e}")
                    continue

        except KeyboardInterrupt:
            logging.info("\nShutdown requested by user")
            self.shutdown()
        except Exception as e:
            logging.error(f"Server error: {e}")
            self.shutdown()
        finally:
            self.socket.close()


def main():
    parser = argparse.ArgumentParser(description='TinyTelemV1 Smart Telemetry Server')
    parser.add_argument('--host', default='localhost', help='Server hostname')
    parser.add_argument('--port', type=int, default=8888, help='Server port')
    parser.add_argument('--session', default='telemetry_session', 
                       help='Session name (used for output files)')

    args = parser.parse_args()

    server = TelemetryCollector(args.host, args.port, args.session)
    server.start()


if __name__ == "__main__":
    main()