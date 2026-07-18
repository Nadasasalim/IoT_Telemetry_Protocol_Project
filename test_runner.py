#!/usr/bin/env python3
"""
Simple Test Orchestrator for TinyTelemV1 Protocol
Starts one server and multiple clients with different configurations
"""

import subprocess
import time
import sys
import argparse
import os
import json
import random


class SimpleTestOrchestrator:
    """Simple orchestrator - just starts server and clients"""
    
    def __init__(self, session_name="test_session"):
        self.session_name = session_name
        self.server_process = None
        self.client_processes = []
    
    def start_server(self, host='localhost', port=8888, session_name=None):
        """Start the server"""
        if session_name is None:
            session_name = self.session_name
        
        # Ensure previous server is fully stopped
        if self.server_process is not None:
            if self.server_process.poll() is None:
                print("⚠️  Previous server still running, stopping it...")
                self.server_process.terminate()
                try:
                    self.server_process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.server_process.kill()
                    self.server_process.wait()
            self.server_process = None
            time.sleep(1)  # Wait for port to be released
            
        print(f"\n{'='*70}")
        print("STARTING SERVER")
        print(f"{'='*70}")
        
        server_cmd = [
            sys.executable, 'server.py',
            '--host', host,
            '--port', str(port),
            '--session', session_name
        ]
        
        self.server_process = subprocess.Popen(server_cmd)
        time.sleep(3)  # Give server time to start
        
        # Check if server started successfully
        if self.server_process.poll() is not None:
            # Server exited immediately - likely an error
            print(f"✗ Server failed to start (exit code: {self.server_process.returncode})")
            print(f"  Check server logs above for error details")
            self.server_process = None
            raise RuntimeError(f"Server failed to start on {host}:{port}")
        
        print(f"✓ Server started (PID: {self.server_process.pid})")
        print(f"  Session: {session_name}")
        print(f"  Listening on {host}:{port}")
        return self.server_process
    
    def start_client(self, device_id, interval=1, duration=60, 
                     batch_size=None, loss_rate=0.0, jitter_ms=0, 
                     host='localhost', port=8888, seed=None):
        """Start a client with network simulation"""
        client_cmd = [
            sys.executable, 'client.py',
            '--device-id', str(device_id),
            '--host', host,
            '--port', str(port),
            '--interval', str(interval),
            '--duration', str(duration)
        ]
        
        # Add random seed if provided
        if seed is not None:
            client_cmd.extend(['--seed', str(seed)])
        
        if batch_size:
            client_cmd.extend(['--batch-size', str(batch_size)])
        else:
            client_cmd.append('--no-batching')
        
        # Add network simulation parameters
        if loss_rate > 0:
            client_cmd.extend(['--loss-rate', str(loss_rate)])
        if jitter_ms > 0:
            client_cmd.extend(['--jitter-ms', str(jitter_ms)])
        
        client_proc = subprocess.Popen(client_cmd, 
                                      stdout=subprocess.DEVNULL, 
                                      stderr=subprocess.DEVNULL)
        self.client_processes.append(client_proc)
        
        # Build info string
        info_parts = [f"interval={interval}s"]
        if batch_size:
            info_parts.append(f"batch={batch_size}")
        if loss_rate > 0:
            info_parts.append(f"loss={loss_rate}%")
        if jitter_ms > 0:
            info_parts.append(f"jitter={jitter_ms}ms")
        info_str = ", ".join(info_parts)
        
        print(f"  ✓ Client {device_id} started ({info_str})")
        return client_proc
    
    def wait_for_clients(self):
        """Wait for all clients to complete"""
        print(f"\nWaiting for {len(self.client_processes)} clients to complete...")
        
        for i, client in enumerate(self.client_processes, 1):
            client.wait()
            print(f"  ✓ Client {i}/{len(self.client_processes)} completed")
        
        print("\n✓ All clients completed")
        print("Stopping server (Ctrl+C)...")
        print("Server will analyze data and generate plots on shutdown")
    
    def stop_server(self):
        """Stop the server (triggers analysis)"""
        if self.server_process:
            print("\nSending shutdown signal to server...")
            print("  Waiting for server to complete analysis and generate plots...")
            self.server_process.terminate()
            
            # Wait for server to finish analysis and plot generation (longer timeout)
            # Analysis can take 10-30 seconds depending on data size
            try:
                self.server_process.wait(timeout=60)  # Increased to 60 seconds
                print("✓ Server stopped gracefully and analysis complete")
            except subprocess.TimeoutExpired:
                print("⚠️  Server didn't stop within 60 seconds, forcing kill...")
                print("  Note: Plots may not have been generated")
                self.server_process.kill()
                self.server_process.wait()
            
            # Clear the process reference
            self.server_process = None
            
            # Wait a bit longer for OS to release the port
            time.sleep(1)
    
    def write_client_metadata(self, scenarios, session_name=None):
        """Write client configuration metadata for server to use"""
        import json
        
        if session_name is None:
            session_name = self.session_name
        
        # Ensure output directory exists
        os.makedirs('output', exist_ok=True)
        
        metadata = {}
        for device_id, interval, batch_size, loss_rate, jitter_ms, description in scenarios:
            metadata[str(device_id)] = {
                'interval': interval,
                'batch_size': batch_size if batch_size else 1,
                'loss_rate': loss_rate,
                'jitter_ms': jitter_ms,
                'description': description
            }
        
        config_file = os.path.join('output', f'{session_name}_config.json')
        with open(config_file, 'w') as f:
            json.dump(metadata, f, indent=2)
        
        print(f"✓ Wrote client configuration to {config_file}")
    
    def cleanup(self):
        """Cleanup any remaining processes"""
        for client in self.client_processes:
            if client.poll() is None:
                client.terminate()
        
        if self.server_process and self.server_process.poll() is None:
            self.server_process.terminate()
    
    def aggregate_results(self, run_results, seed):
        """Aggregate statistics across multiple runs and calculate median/range"""
        import pandas as pd
        import numpy as np
        
        print("Loading data from all runs...")
        
        all_dataframes = []
        for result in run_results:
            csv_path = result['csv']
            if os.path.exists(csv_path):
                df = pd.read_csv(csv_path)
                df['run_number'] = result['run']  # Tag with run number
                all_dataframes.append(df)
                print(f"  ✓ Loaded {len(df)} records from run {result['run']}")
            else:
                print(f"  ⚠️  CSV not found: {csv_path}")
        
        if not all_dataframes:
            print("  ⚠️  No data to aggregate")
            return
        
        # Combine all dataframes
        combined_df = pd.concat(all_dataframes, ignore_index=True)
        
        # Calculate aggregated statistics
        output_lines = []
        output_lines.append("=" * 70)
        output_lines.append("AGGREGATED STATISTICS ACROSS ALL RUNS")
        output_lines.append("=" * 70)
        output_lines.append(f"Total runs: {len(run_results)}")
        output_lines.append(f"Random seed: {seed}")
        output_lines.append(f"Total records: {len(combined_df)}")
        output_lines.append("")
        
        # Overall statistics
        output_lines.append("-" * 70)
        output_lines.append("OVERALL STATISTICS")
        output_lines.append("-" * 70)
        output_lines.append(f"Total packets: {len(combined_df)}")
        output_lines.append(f"Unique devices: {combined_df['device_id'].nunique()}")
        output_lines.append("")
        
        # Per-device aggregated statistics
        output_lines.append("-" * 70)
        output_lines.append("PER-DEVICE AGGREGATED STATISTICS")
        output_lines.append("-" * 70)
        
        # Load CPU metrics from each run
        cpu_metrics = {}
        for result in run_results:
            metrics_file = os.path.join("output", f"{result['session']}_metrics.json")
            if os.path.exists(metrics_file):
                try:
                    with open(metrics_file, 'r') as f:
                        metrics = json.load(f)
                        cpu_metrics[result['run']] = metrics.get('total_cpu_time_seconds')
                except Exception as e:
                    print(f"  ⚠️  Could not load CPU metrics from run {result['run']}: {e}")
        
        for device_id in sorted(combined_df['device_id'].unique()):
            device_data = combined_df[combined_df['device_id'] == device_id]
            
            # Calculate per-run statistics
            run_stats = []
            cpu_per_reading_list = []
            
            for run_num in range(1, len(run_results) + 1):
                run_data = device_data[device_data['run_number'] == run_num]
                if len(run_data) > 0:
                    # Count readings for this device in this run
                    run_readings = len(run_data[run_data['temperature'].notna()])
                    
                    run_stats.append({
                        'packets': len(run_data),
                        'readings': run_readings,
                        'duplicates': run_data['duplicate_flag'].sum(),
                        'gaps': run_data['gap_flag'].sum()
                    })
                    
                    # Calculate CPU time per reading for this device in this run
                    if run_num in cpu_metrics and cpu_metrics[run_num] is not None:
                        # Get total readings for this run
                        run_total_readings = len(combined_df[(combined_df['run_number'] == run_num) & 
                                                             (combined_df['temperature'].notna())])
                        if run_total_readings > 0 and run_readings > 0:
                            # Allocate CPU time proportionally
                            device_cpu_time = (cpu_metrics[run_num] * run_readings) / run_total_readings
                            cpu_ms_per_reading = (device_cpu_time * 1000) / run_readings
                            cpu_per_reading_list.append(cpu_ms_per_reading)
            
            if run_stats:
                packets_list = [s['packets'] for s in run_stats]
                readings_list = [s['readings'] for s in run_stats]
                duplicates_list = [s['duplicates'] for s in run_stats]
                gaps_list = [s['gaps'] for s in run_stats]
                
                output_lines.append(f"Device {device_id}:")
                output_lines.append(f"  Packets: min={min(packets_list)}, "
                                  f"median={np.median(packets_list):.0f}, "
                                  f"max={max(packets_list)}")
                output_lines.append(f"  Readings: min={min(readings_list)}, "
                                  f"median={np.median(readings_list):.0f}, "
                                  f"max={max(readings_list)}")
                output_lines.append(f"  Duplicates: min={min(duplicates_list)}, "
                                  f"median={np.median(duplicates_list):.0f}, "
                                  f"max={max(duplicates_list)}")
                output_lines.append(f"  Gaps: min={min(gaps_list)}, "
                                  f"median={np.median(gaps_list):.0f}, "
                                  f"max={max(gaps_list)}")
                
                # CPU time per reading statistics
                if cpu_per_reading_list:
                    output_lines.append(f"  CPU time per reading: min={min(cpu_per_reading_list):.3f} ms, "
                                      f"median={np.median(cpu_per_reading_list):.3f} ms, "
                                      f"max={max(cpu_per_reading_list):.3f} ms")
                else:
                    output_lines.append(f"  CPU time per reading: N/A (psutil not available or no CPU metrics)")
                
                output_lines.append("")
        
        # Sensor statistics with median and range
        sensor_data = combined_df[combined_df['temperature'].notna()]
        if len(sensor_data) > 0:
            output_lines.append("-" * 70)
            output_lines.append("SENSOR STATISTICS (Min/Median/Max)")
            output_lines.append("-" * 70)
            
            for sensor_name, column in [('Temperature', 'temperature'), 
                                       ('Humidity', 'humidity'), 
                                       ('Voltage', 'voltage')]:
                values = sensor_data[column].values
                min_val = np.min(values)
                median_val = np.median(values)
                max_val = np.max(values)
                range_val = max_val - min_val
                std_val = np.std(values)
                
                unit = '°C' if sensor_name == 'Temperature' else ('%' if sensor_name == 'Humidity' else 'V')
                
                output_lines.append(f"{sensor_name}:")
                output_lines.append(f"  Min:    {min_val:.2f}{unit}")
                output_lines.append(f"  Median: {median_val:.2f}{unit}")
                output_lines.append(f"  Max:    {max_val:.2f}{unit}")
                output_lines.append(f"  Range:  {range_val:.2f}{unit}")
                output_lines.append(f"  Std Dev: {std_val:.2f}{unit}")
                output_lines.append("")
            
            # Variance explanation
            output_lines.append("-" * 70)
            output_lines.append("VARIANCE EXPLANATION")
            output_lines.append("-" * 70)
            output_lines.append("Observed variance in sensor readings is due to:")
            output_lines.append("  1. Random sensor noise simulation (intentional)")
            output_lines.append("  2. Network conditions (packet loss, jitter)")
            output_lines.append("  3. System timing variations between runs")
            output_lines.append("  4. Different random seeds per run (for reproducibility)")
            output_lines.append("")
            output_lines.append("The median provides a robust central tendency measure")
            output_lines.append("that is less affected by outliers than the mean.")
            output_lines.append("")
        
        output_lines.append("=" * 70)
        
        # Write aggregated statistics to file
        stats_file = os.path.join('output', f'{self.session_name}_aggregated_stats.txt')
        with open(stats_file, 'w') as f:
            f.write('\n'.join(output_lines))
        
        # Also print to console
        print('\n'.join(output_lines))
        print(f"\n✓ Aggregated statistics saved to {stats_file}")
    
    def run_default_test_suite(self, duration=60, runs_per_scenario=5, seed=42):
        """Run default test suite with 7 different client configurations
        
        Args:
            duration: Duration for each client run in seconds
            runs_per_scenario: Number of times to repeat each scenario (default: 5)
            seed: Random seed for reproducibility (default: 42)
        """
        print(f"\n{'='*70}")
        print("RUNNING DEFAULT TEST SUITE")
        print(f"{'='*70}")
        print(f"Duration: {duration} seconds per test")
        print(f"Runs per scenario: {runs_per_scenario}")
        print(f"Random seed: {seed}")
        print(f"Session: {self.session_name}")
        print(f"{'='*70}\n")
        
        # Set random seed for reproducibility
        random.seed(seed)
        
        # Define test scenarios
        scenarios = [
            # (device_id, interval, batch_size, loss_rate, jitter_ms, description)
            (1001, 1, None, 0.0, 0, "Baseline 1s interval"),
            (1002, 5, None, 0.0, 0, "Baseline 5s interval"),
            (1003, 30, None, 0.0, 0, "Baseline 30s interval"),
            (1004, 30, 8, 0.0, 0, "Batched (8 readings) 30s interval"),
            (1005, 30, 16, 0.0, 0, "Batched (16 readings) 30s interval"),
            (1006, 1, None, 5.0, 0, "5% packet loss simulation"),
            (1007, 5, None, 0.0, 10, "10ms jitter simulation"),
        ]
        
        # Store results from all runs for aggregation
        all_run_results = []
        
        # Run each scenario multiple times
        for run_num in range(1, runs_per_scenario + 1):
            print(f"\n{'='*70}")
            print(f"RUN {run_num}/{runs_per_scenario}")
            print(f"{'='*70}")
            
            # Create unique session name for this run
            run_session_name = f"{self.session_name}_run{run_num}"
            
            # Write client metadata config for server
            self.write_client_metadata(scenarios, run_session_name)
            
            # Start server for this run
            self.start_server(session_name=run_session_name)
            
            print(f"\n{'='*70}")
            print("STARTING CLIENTS")
            print(f"{'='*70}")
            
            # Start all clients with same seed for reproducibility
            # Use run_num as seed offset to ensure different but reproducible results per run
            client_seed = seed + run_num * 1000
            
            for device_id, interval, batch_size, loss_rate, jitter_ms, description in scenarios:
                self.start_client(device_id, interval, duration, batch_size, loss_rate, jitter_ms, seed=client_seed)
                print(f"    {description}")
            
            print(f"{'='*70}")
            
            # Wait for clients to finish
            self.wait_for_clients()
            
            # Give server a moment to process final packets
            time.sleep(2)
            
            # Stop server (triggers analysis)
            self.stop_server()
            
            # Store run results path for aggregation
            all_run_results.append({
                'run': run_num,
                'csv': f"output/{run_session_name}.csv",
                'pcap': f"output/{run_session_name}.pcap",
                'session': run_session_name
            })
            
            print(f"✓ Run {run_num} complete")
            
            # Wait a bit before starting next run to ensure port is released
            if run_num < runs_per_scenario:
                time.sleep(1)
        
        # Aggregate results across all runs
        print(f"\n{'='*70}")
        print("AGGREGATING RESULTS ACROSS ALL RUNS")
        print(f"{'='*70}")
        self.aggregate_results(all_run_results, seed)
        
        print(f"\n{'='*70}")
        print("TEST SUITE COMPLETE")
        print(f"{'='*70}")
        print(f"Total runs: {runs_per_scenario}")
        print(f"Random seed: {seed}")
        print(f"\nOutput files per run:")
        for result in all_run_results:
            print(f"  Run {result['run']}:")
            print(f"    - {result['csv']}")
            print(f"    - {result['pcap']}")
            print(f"    - output/plots/{result['session']}/ (5 plots)")
        print(f"\nAggregated statistics:")
        print(f"  - output/{self.session_name}_aggregated_stats.txt")
        print(f"{'='*70}")


def main():
    parser = argparse.ArgumentParser(
        description='Simple Test Orchestrator for TinyTelemV1 Protocol',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Run default test suite (7 clients, 60 seconds)
  python test_runner.py
  
  # Custom session name
  python test_runner.py --session my_experiment
  
  # Shorter duration
  python test_runner.py --duration 30
  
  # Manual mode (you start clients yourself)
  python test_runner.py --manual
        """
    )
    
    parser.add_argument('--session', default='test_session',
                       help='Session name for output files')
    parser.add_argument('--duration', type=int, default=60,
                       help='Duration for each client (seconds)')
    parser.add_argument('--runs', type=int, default=5,
                       help='Number of runs per scenario (default: 5, minimum: 2)')
    parser.add_argument('--seed', type=int, default=42,
                       help='Random seed for reproducibility (default: 42)')
    parser.add_argument('--manual', action='store_true',
                       help='Just start server, you start clients manually')
    
    args = parser.parse_args()
    
    # Validate runs parameter
    if args.runs < 2:
        print("⚠️  Warning: --runs must be at least 2 (requirement: 2+ runs per scenario)")
        print(f"   Setting runs to 2 (was {args.runs})")
        args.runs = 2
    
    orchestrator = SimpleTestOrchestrator(args.session)
    
    try:
        if args.manual:
            # Manual mode - just start server
            print("\nMANUAL MODE: Starting server only")
            print("Start your own clients with:")
            print("  python client.py --device-id 1001 --interval 1 --duration 60")
            print("\nPress Ctrl+C to stop server and analyze data\n")
            
            orchestrator.start_server()
            orchestrator.server_process.wait()
        else:
            # Automated test suite
            orchestrator.run_default_test_suite(args.duration, args.runs, args.seed)
    
    except KeyboardInterrupt:
        print("\n\nTest interrupted by user")
        orchestrator.cleanup()
    except Exception as e:
        print(f"\nError: {e}")
        orchestrator.cleanup()
        sys.exit(1)


if __name__ == "__main__":
    main()
