import socket
import time
import random
import logging
import argparse
import platform
import subprocess
import atexit
from typing import List
from protocol import TinyTelemV1Encoder, SensorReading, MSG_DATA, MSG_HEARTBEAT

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')


class IoTSensorClient:
    """IoT Sensor client that sends telemetry data"""

    def __init__(self, device_id: int, server_host: str, server_port: int,
                 loss_rate: float = 0.0, jitter_ms: int = 0, use_netem: bool = False,
                 disable_simulation: bool = False):
        self.device_id = device_id
        self.server_host = server_host
        self.server_port = server_port
        self.sequence = 0
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.settimeout(1.0)  # Add timeout to prevent hanging
        self.batch_buffer: List[SensorReading] = []
        
        # Network simulation parameters
        self.disable_simulation = disable_simulation  # Disable all simulation (for external tools)
        if disable_simulation:
            self.loss_rate = 0.0  # Force disable
            self.jitter_ms = 0    # Force disable
            logging.info("⚠️  Client simulation DISABLED (for external network tools like Clumsy)")
        else:
            self.loss_rate = loss_rate  # Percentage (0-100)
            self.jitter_ms = jitter_ms  # Jitter in milliseconds
        self.use_netem = use_netem  # Use kernel-level netem if available
        self.netem_active = False  # Track if netem was successfully enabled
        
        # Statistics
        self.dropped_packets = 0
        self.sent_packets = 0
        
        # Determine simulation method
        self.simulation_method = self._setup_network_simulation()

    def _setup_network_simulation(self) -> str:
        """Setup network simulation - netem or application-level"""
        sim_info = []
        if self.loss_rate > 0:
            sim_info.append(f"loss={self.loss_rate}%")
        if self.jitter_ms > 0:
            sim_info.append(f"jitter={self.jitter_ms}ms")
        
        sim_str = f" [{', '.join(sim_info)}]" if sim_info else ""
        
        # Try to use netem if requested and on Linux
        if self.use_netem and (self.loss_rate > 0 or self.jitter_ms > 0):
            if platform.system() == 'Linux':
                if self._setup_netem():
                    method = "kernel-level (tc netem)"
                    logging.info(f"✓ Initialized sensor client: device_id={self.device_id}, "
                               f"server={self.server_host}:{self.server_port}{sim_str}")
                    logging.info(f"  Simulation method: {method} on lo interface")
                    return method
                else:
                    logging.warning("⚠️  Failed to setup netem, falling back to application-level simulation")
            else:
                logging.warning(f"⚠️  netem not available on {platform.system()}, "
                              f"using application-level simulation")
        
        # Application-level simulation
        method = "application-level (Python)"
        logging.info(f"✓ Initialized sensor client: device_id={self.device_id}, "
                   f"server={self.server_host}:{self.server_port}{sim_str}")
        if sim_info:
            logging.info(f"  Simulation method: {method}")
        return method
    
    def _setup_netem(self) -> bool:
        """Setup Linux tc netem for network simulation"""
        try:
            # Build netem command
            netem_params = []
            
            # Add delay/jitter
            if self.jitter_ms > 0:
                # Convert jitter to delay with distribution
                # netem expects: delay <time> <jitter> <correlation>
                delay_ms = self.jitter_ms / 2  # Average delay
                netem_params.append(f"delay {delay_ms}ms {self.jitter_ms}ms")
            
            # Add loss
            if self.loss_rate > 0:
                netem_params.append(f"loss {self.loss_rate}%")
            
            if not netem_params:
                return False
            
            netem_str = " ".join(netem_params)
            
            # Clear any existing rules on lo
            subprocess.run(['sudo', 'tc', 'qdisc', 'del', 'dev', 'lo', 'root'],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            
            # Add netem rule
            cmd = ['sudo', 'tc', 'qdisc', 'add', 'dev', 'lo', 'root', 'netem'] + netem_str.split()
            result = subprocess.run(cmd, capture_output=True, text=True)
            
            if result.returncode == 0:
                self.netem_active = True
                logging.info(f"  ✓ netem configured: tc qdisc add dev lo root netem {netem_str}")
                return True
            else:
                logging.error(f"  ✗ netem setup failed: {result.stderr}")
                return False
                
        except FileNotFoundError:
            logging.warning("  ✗ 'tc' command not found - netem not available")
            return False
        except Exception as e:
            logging.error(f"  ✗ netem setup error: {e}")
            return False
    
    def cleanup_netem(self):
        """Remove netem rules if they were set"""
        if self.netem_active:
            try:
                subprocess.run(['sudo', 'tc', 'qdisc', 'del', 'dev', 'lo', 'root'],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                logging.info("✓ Cleaned up netem rules")
            except Exception as e:
                logging.warning(f"Could not cleanup netem: {e}")
    
    def generate_sensor_data(self) -> SensorReading:
        """Generate simulated sensor data"""
        return SensorReading(
            temperature=round(20.0 + random.uniform(-5, 5), 2),
            humidity=round(50.0 + random.uniform(-20, 20), 2),
            voltage=round(3.3 + random.uniform(-0.5, 0.5), 2)
        )

    def send_heartbeat(self):
        """Send heartbeat message"""
        try:
            packet = TinyTelemV1Encoder.create_packet(
                self.device_id, self.sequence, MSG_HEARTBEAT, [])
            self.socket.sendto(packet, (self.server_host, self.server_port))
            logging.info(f"Sent heartbeat seq={self.sequence}")
            self.sequence = (self.sequence + 1) % 65536  # Wrap around at 16-bit limit
        except Exception as e:
            logging.error(f"Error sending heartbeat: {e}")

    def send_data(self, readings: List[SensorReading]):
        """Send sensor data with optional network simulation"""
        if not readings:
            return

        try:
            packet = TinyTelemV1Encoder.create_packet(
                self.device_id, self.sequence, MSG_DATA, readings)

            # Application-level simulation (only if NOT using netem AND not disabled)
            if not self.netem_active and not self.disable_simulation:
                # Application-level packet loss simulation
                if self.loss_rate > 0 and random.uniform(0, 100) < self.loss_rate:
                    self.dropped_packets += 1
                    logging.warning(f"🔴 APP-LEVEL LOSS: Dropped packet seq={self.sequence} "
                                  f"(loss_rate={self.loss_rate}%, total_dropped={self.dropped_packets})")
                    self.sequence = (self.sequence + 1) % 65536
                    return

                # Application-level jitter simulation
                jitter_delay = 0
                if self.jitter_ms > 0:
                    jitter_delay = random.uniform(0, self.jitter_ms / 1000.0)
                    time.sleep(jitter_delay)
            else:
                jitter_delay = 0

            # Calculate packet size for logging
            packet_size = len(packet)
            self.socket.sendto(packet, (self.server_host, self.server_port))
            self.sent_packets += 1

            # Enhanced logging with simulation info
            log_msg = f"✓ Sent seq={self.sequence}, readings={len(readings)}, size={packet_size}B"
            if jitter_delay > 0:
                log_msg += f", app_jitter={jitter_delay*1000:.1f}ms"
            logging.info(log_msg)
            
            self.sequence = (self.sequence + 1) % 65536  # Wrap around at 16-bit limit
        except Exception as e:
            logging.error(f"Error sending data: {e}")

    def batch_and_send(self, reading: SensorReading, batch_size: int = 8):
        """Batch readings and send when batch is full"""
        self.batch_buffer.append(reading)
        if len(self.batch_buffer) >= batch_size:
            self.send_data(self.batch_buffer)
            self.batch_buffer = []

    def run(self, interval: int, duration: int = 0, use_batching: bool = False, batch_size: int = 8):
        """Main client loop with precise interval timing"""
        heartbeat_counter = 0
        heartbeat_interval = 5  # Send heartbeat every 5 cycles
        start_time = time.time()
        next_send_time = start_time  # Schedule first send immediately
        packet_count = 0

        logging.info(
            f"Starting client: interval={interval}s, duration={duration}s, batching={use_batching}, batch_size={batch_size}")

        try:
            while True:
                current_time = time.time()
                elapsed = current_time - start_time
                
                # STRICT duration check: stop if next scheduled send exceeds duration
                if duration > 0 and next_send_time - start_time >= duration:
                    logging.info(f"Duration limit reached ({elapsed:.1f}s/{duration}s), "
                               f"stopping client (sent {packet_count} packets)")
                    break

                # Wait until the scheduled send time
                sleep_time = next_send_time - current_time
                if sleep_time > 0:
                    time.sleep(sleep_time)
                
                # Double-check duration after sleeping
                elapsed = time.time() - start_time
                if duration > 0 and elapsed >= duration:
                    logging.info(f"Duration limit reached ({elapsed:.1f}s/{duration}s), "
                               f"stopping client (sent {packet_count} packets)")
                    break

                # Send packet
                if use_batching:
                    # Generate batch_size readings and send them all at once
                    readings = []
                    for _ in range(batch_size):
                        readings.append(self.generate_sensor_data())
                    
                    self.send_data(readings)
                    packet_count += 1
                else:
                    # Send single reading
                    reading = self.generate_sensor_data()
                    self.send_data([reading])
                    packet_count += 1

                heartbeat_counter += 1

                # Send heartbeat periodically
                if heartbeat_counter >= heartbeat_interval:
                    self.send_heartbeat()
                    heartbeat_counter = 0
                    packet_count += 1
                
                # Schedule next send AFTER sending (prevents drift)
                next_send_time += interval

        except KeyboardInterrupt:
            logging.info("Client stopped by user")
        except Exception as e:
            logging.error(f"Client error: {e}")
        finally:
            # Send any remaining batched readings
            if self.batch_buffer:
                self.send_data(self.batch_buffer)
                logging.info("Sent remaining batched readings")

            # Cleanup netem if used
            self.cleanup_netem()
            
            self.socket.close()
            
            # Summary with network simulation stats
            elapsed = time.time() - start_time
            total_attempts = self.sent_packets + self.dropped_packets
            actual_loss_rate = (self.dropped_packets / total_attempts * 100) if total_attempts > 0 else 0
            
            logging.info(f"\n{'='*60}")
            logging.info(f"CLIENT SHUTDOWN SUMMARY - Device {self.device_id}")
            logging.info(f"{'='*60}")
            logging.info(f"Runtime: {elapsed:.1f}s")
            logging.info(f"Packets sent successfully: {self.sent_packets}")
            if not self.netem_active:
                logging.info(f"Packets dropped (app-level): {self.dropped_packets}")
                logging.info(f"Total transmission attempts: {total_attempts}")
            if self.loss_rate > 0:
                logging.info(f"Configured loss rate: {self.loss_rate}%")
                if not self.netem_active:
                    logging.info(f"Actual loss rate (app-level): {actual_loss_rate:.1f}%")
            if self.jitter_ms > 0:
                logging.info(f"Configured jitter: 0-{self.jitter_ms}ms")
            logging.info(f"Simulation method: {self.simulation_method}")
            logging.info(f"{'='*60}")


def main():
    parser = argparse.ArgumentParser(description='TinyTelemV1 IoT Sensor Client')
    parser.add_argument('--device-id', type=int, default=1001, help='Device ID')
    parser.add_argument('--host', default='localhost', help='Server hostname')
    parser.add_argument('--port', type=int, default=8888, help='Server port')
    parser.add_argument('--interval', type=int, default=1, help='Reporting interval in seconds')
    parser.add_argument('--duration', type=int, default=0, help='Run duration in seconds (0 = forever)')
    parser.add_argument('--batch-size', type=int, default=8, help='Batch size for readings')
    parser.add_argument('--no-batching', action='store_true', help='Disable batching')
    parser.add_argument('--loss-rate', type=float, default=0.0, 
                       help='Simulated packet loss rate (0-100 percent)')
    parser.add_argument('--jitter-ms', type=int, default=0, 
                       help='Simulated jitter in milliseconds')
    parser.add_argument('--use-netem', action='store_true',
                       help='Use Linux tc netem for kernel-level simulation (requires sudo, Linux only)')
    parser.add_argument('--disable-simulation', action='store_true',
                       help='Disable all client-side simulation (use with external tools like Clumsy, WANem, etc.)')
    parser.add_argument('--seed', type=int, default=None,
                       help='Random seed for reproducible results (default: None, non-deterministic)')

    args = parser.parse_args()
    
    # Set random seed if provided
    if args.seed is not None:
        random.seed(args.seed)
        logging.info(f"Random seed set to {args.seed} for reproducibility")

    client = IoTSensorClient(args.device_id, args.host, args.port, 
                            args.loss_rate, args.jitter_ms, args.use_netem,
                            args.disable_simulation)
    client.run(
        interval=args.interval,
        duration=args.duration,
        use_batching=not args.no_batching,
        batch_size=args.batch_size
    )


if __name__ == "__main__":
    main()