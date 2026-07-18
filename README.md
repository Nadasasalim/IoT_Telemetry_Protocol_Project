# TinyTelemV1 Protocol - Complete Documentation

## 📋 Table of Contents

1. [Overview](#overview)
2. [System Architecture](#system-architecture)
3. [Protocol Specification](#protocol-specification)
4. [Components](#components)
5. [Metrics & Statistics](#metrics--statistics)
6. [Constants & Configuration](#constants--configuration)
7. [Usage Guide](#usage-guide)
8. [Output Structure](#output-structure)
9. [Requirements Compliance](#requirements-compliance)
10. [Technical Details](#technical-details)

---

## 🎯 Overview

**TinyTelemV1** is a custom IoT telemetry protocol designed for efficient sensor data transmission over UDP. The system consists of:

- **Protocol Layer**: Binary packet encoding/decoding
- **Client Layer**: IoT sensor simulators with network condition simulation
- **Server Layer**: Data collection, analysis, and visualization
- **Test Framework**: Automated test orchestration with reproducibility

### Key Features

- ✅ **UDP-based** custom protocol (TinyTelemV1)
- ✅ **Cross-platform** (Linux, Windows, Mac)
- ✅ **Network simulation** (loss, jitter) - application-level and kernel-level (netem)
- ✅ **Reproducible experiments** with deterministic seeds
- ✅ **Comprehensive logging** (CSV, PCAP traces)
- ✅ **Automated analysis** (statistics, plots)
- ✅ **Multiple runs** with aggregated statistics

---

## 🏗️ System Architecture

### High-Level Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    test_runner.py                           │
│              (Test Orchestrator)                            │
│  • Manages multiple test runs                               │
│  • Starts server and clients                                │
│  • Aggregates results                                       │
└─────────────────────────────────────────────────────────────┘
                          │
        ┌─────────────────┴─────────────────┐
        │                                   │
        ▼                                   ▼
┌──────────────┐                    ┌──────────────┐
│  server.py   │                    │  client.py   │
│              │                    │              │
│  (1 instance)│                    │  (N instances)│
│              │                    │              │
│  • Receives  │◄───────────────────┤  • Generates │
│  • Logs CSV  │    UDP Packets     │  • Simulates │
│  • Captures  │                    │  • Sends     │
│  • Analyzes  │                    │              │
│  • Plots     │                    │              │
└──────────────┘                    └──────────────┘
        │                                   │
        └─────────────────┬─────────────────┘
                          │
                          ▼
                ┌─────────────────┐
                │  protocol.py     │
                │  (Shared Logic)  │
                │  • Encoding      │
                │  • Decoding      │
                │  • Validation    │
                └─────────────────┘
```

### Data Flow

```
1. test_runner.py
   ├─ Sets random seed (reproducibility)
   ├─ Writes client metadata JSON
   └─ Starts server + N clients

2. Each client.py
   ├─ Generates sensor readings
   ├─ Applies network simulation (loss/jitter)
   ├─ Encodes packet (protocol.py)
   └─ Sends UDP packet → server

3. server.py receives
   ├─ Parses packet (protocol.py)
   ├─ Detects duplicates/gaps
   ├─ Logs to CSV (one row per reading)
   └─ Buffers for reordering

4. On shutdown (Ctrl+C or SIGTERM)
   ├─ Stops PCAP capture
   ├─ Analyzes data (pandas)
   ├─ Generates statistics
   └─ Creates 5 plots

5. test_runner.py aggregates
   ├─ Combines all runs
   ├─ Calculates min/median/max
   └─ Generates aggregated report
```

---

## 📡 Protocol Specification

### Protocol: TinyTelemV1

**Version:** 0x01  
**Transport:** UDP  
**Endianness:** Big-endian

### Packet Structure

```
┌─────────────────────────────────────────────────────────────┐
│                    PACKET FORMAT                            │
├─────────────────────────────────────────────────────────────┤
│ HEADER (12 bytes)                                           │
│  ├─ device_id      (2 bytes, uint16)                       │
│  ├─ version        (1 byte, uint8)  = 0x01                 │
│  ├─ sequence       (2 bytes, uint16)                       │
│  ├─ timestamp      (4 bytes, uint32, Unix time)           │
│  ├─ msg_type       (1 byte, uint8)                        │
│  │   ├─ 0x00 = MSG_DATA                                    │
│  │   └─ 0x01 = MSG_HEARTBEAT                              │
│  ├─ payload_size   (1 byte, uint8)  = readings count      │
│  └─ checksum_flag  (1 byte, uint8)  = 0x01 if enabled     │
├─────────────────────────────────────────────────────────────┤
│ CHECKSUM (2 bytes, uint16)                                 │
│  └─ 16-bit checksum of (header + payload)                 │
│  └─ 0x0000 if checksum disabled                            │
├─────────────────────────────────────────────────────────────┤
│ PAYLOAD (variable, 12 bytes per reading)                    │
│  └─ readings_count × 12 bytes                              │
│     Each reading:                                           │
│       ├─ temperature (4 bytes, float32, big-endian)       │
│       ├─ humidity    (4 bytes, float32, big-endian)       │
│       └─ voltage     (4 bytes, float32, big-endian)       │
└─────────────────────────────────────────────────────────────┘

Total Size: 14 bytes (header + checksum) + (readings × 12 bytes)
```

### Message Types

| Type | Value | Description |
|------|-------|-------------|
| `MSG_DATA` | 0x00 | Contains sensor readings |
| `MSG_HEARTBEAT` | 0x01 | Keepalive (empty payload) |

### Checksum Algorithm

```python
def calculate_checksum(data: bytes) -> int:
    """16-bit simple addition checksum"""
    if len(data) % 2 != 0:
        data += b'\x00'  # Pad odd-length data
    
    checksum = 0
    for i in range(0, len(data), 2):
        checksum += (data[i] << 8) + data[i + 1]
    
    return checksum & 0xFFFF  # 16-bit mask
```

### Packet Example

**Device 1001, Sequence 5, 1 Reading:**

```
Header (12 bytes):
  0x03E9  │ 0x01 │ 0x0005 │ 0x65A3B2C1 │ 0x00 │ 0x01 │ 0x01
  device  │ ver  │ seq    │ timestamp  │ type │ size │ csum
  1001    │ 1    │ 5      │ 1702345678 │ DATA │ 1    │ ON

Checksum (2 bytes):
  0x4A2F

Payload (12 bytes):
  0x41A0 0000 │ 0x4248 0000 │ 0x4053 3333
  20.0°C     │ 50.0%       │ 3.3V

Total: 26 bytes
```

---

## 🔧 Components

### 1. `protocol.py` - Protocol Implementation

**Purpose:** Binary packet encoding/decoding

**Key Classes:**

#### `SensorReading` (dataclass)
```python
@dataclass
class SensorReading:
    temperature: float  # Celsius
    humidity: float     # Percentage
    voltage: float    # Volts
```

#### `TelemetryPacket` (dataclass)
```python
@dataclass
class TelemetryPacket:
    device_id: int
    sequence: int
    timestamp: int
    msg_type: int
    payload_size: int
    checksum_flag: bool
    checksum: int
    readings: List[SensorReading]
    checksum_valid: bool
```

#### `TinyTelemV1Encoder` (static methods)

**Methods:**
- `calculate_checksum(data: bytes) -> int` - 16-bit checksum
- `encode_reading(reading: SensorReading) -> bytes` - 12 bytes
- `decode_reading(data: bytes) -> SensorReading` - Reverse encoding
- `create_packet(...) -> bytes` - Build complete packet
- `parse_packet(data: bytes) -> TelemetryPacket` - Parse received packet

---

### 2. `client.py` - IoT Sensor Client

**Purpose:** Simulates IoT devices sending telemetry data

**Class:** `IoTSensorClient`

#### Initialization
```python
IoTSensorClient(
    device_id: int,
    server_host: str,
    server_port: int,
    loss_rate: float = 0.0,      # Packet loss % (0-100)
    jitter_ms: int = 0,          # Network jitter (milliseconds)
    use_netem: bool = False      # Use kernel-level simulation (Linux)
)
```

#### Key Methods

**`generate_sensor_data() -> SensorReading`**
- Generates random sensor values:
  - Temperature: 20.0 ± 5°C
  - Humidity: 50.0 ± 20%
  - Voltage: 3.3 ± 0.5V

**`send_data(readings: List[SensorReading])`**
- Creates packet using protocol encoder
- Applies network simulation (loss/jitter)
- Sends via UDP socket
- Updates statistics

**`run(interval, duration, use_batching, batch_size)`**
- Main client loop with precise timing
- Uses `next_send_time` to prevent drift
- Generates readings at scheduled intervals
- Supports batching (multiple readings per packet)

#### Network Simulation

**Application-Level (Default):**
- Works on all platforms
- No special privileges
- Per-client control
- Loss: Randomly skip `socket.sendto()`
- Jitter: Random `time.sleep()` before sending

**Kernel-Level (netem, Linux only):**
- Requires sudo
- Uses `tc qdisc` command
- More realistic (affects entire interface)
- Bi-directional effects

---

### 3. `server.py` - Telemetry Collector

**Purpose:** Receives, stores, analyzes, and visualizes telemetry data

**Class:** `TelemetryCollector`

#### Initialization
```python
TelemetryCollector(
    host: str = "localhost",
    port: int = 8888,
    session_name: str = "telemetry_session"
)
```

#### Key Methods

**`log_packet(packet, arrival_time, duplicate, gap)`**
- Logs to CSV (one row per reading)
- Tracks: timestamp, device_id, sequence, sensor values
- Flags duplicates and gaps

**`update_device_state(device_id, sequence, timestamp)`**
- Tracks last sequence per device
- Detects duplicates (same sequence)
- Detects gaps (missing sequences)

**`analyze_and_visualize()`**
- Reads CSV into pandas DataFrame
- Calculates statistics
- Generates 5 plots

**`generate_plots(df)`**
- Creates visualization plots
- Saves to `output/plots/{session_name}/`

#### PCAP Capture

- Uses `tcpdump` (Linux/Mac only)
- Captures all UDP traffic on port
- Saves to `output/{session_name}.pcap`
- Requires sudo permissions

---

### 4. `test_runner.py` - Test Orchestrator

**Purpose:** Orchestrates multiple test runs

**Class:** `SimpleTestOrchestrator`

#### Key Methods

**`run_default_test_suite(duration, runs_per_scenario, seed)`**
- Runs 7 different client configurations
- Repeats each scenario N times (default: 5)
- Uses deterministic random seed
- Generates separate outputs per run

**`aggregate_results(run_results, seed)`**
- Combines data from all runs
- Calculates min/median/max statistics
- Generates aggregated report

#### Test Scenarios

| Device ID | Interval | Batch | Loss | Jitter | Description |
|-----------|----------|-------|------|--------|-------------|
| 1001 | 1s | None | 0% | 0ms | Baseline 1s |
| 1002 | 5s | None | 0% | 0ms | Baseline 5s |
| 1003 | 30s | None | 0% | 0ms | Baseline 30s |
| 1004 | 30s | 8 | 0% | 0ms | Batched 8 |
| 1005 | 30s | 16 | 0% | 0ms | Batched 16 |
| 1006 | 1s | None | 5% | 0ms | 5% Loss |
| 1007 | 5s | None | 0% | 10ms | 10ms Jitter |

---

## 📊 Metrics & Statistics

### Per-Run Statistics

**Overall Metrics:**
- Total packets received
- Unique devices
- Data packets vs heartbeat packets

**Per-Device Metrics:**
- Packet count
- Duplicate rate (%)
- Gap rate (%)

**Sensor Statistics:**
- **Min/Median/Max** values
- **Range** (max - min)
- **Standard deviation**
- Temperature (°C)
- Humidity (%)
- Voltage (V)

### Aggregated Statistics (Across Runs)

**Format:** Min / Median / Max

**Example:**
```
Temperature Statistics (5 runs):
  Min:    15.20°C
  Median: 20.15°C
  Max:    24.80°C
  Range:  9.60°C
  Std Dev: 3.25°C
```

### Quality Metrics

**Duplicate Detection Rate:**
- Percentage of packets with duplicate sequence numbers
- Indicates retransmission behavior

**Gap Detection Rate:**
- Percentage of packets with missing sequence numbers
- Indicates packet loss

**Delivery Rate:**
- `(total_packets / expected_packets) * 100`
- Expected packets = `duration / interval`

### Performance Metrics

**CPU Time per Report:**
- Measured using `psutil`
- Total CPU time (user + system) / total readings
- Excludes idle time

**Processing Delay:**
- `(arrival_time - packet_timestamp) * 1000` (milliseconds)
- Network + processing latency

**Bytes per Report:**
- Average packet size / number of readings
- Efficiency metric (lower = more efficient)

---

## 🔢 Constants & Configuration

### Protocol Constants (`protocol.py`)

```python
TINYTELEM_VERSION = 0x01              # Protocol version
MSG_DATA = 0x00                       # Data message type
MSG_HEARTBEAT = 0x01                  # Heartbeat message type
MAX_PAYLOAD_SIZE = 200                # Maximum payload bytes
MAX_READINGS_PER_PACKET = 16          # Maximum readings per packet
HEADER_SIZE = 12                      # Fixed header size (bytes)
CHECKSUM_SIZE = 2                     # Checksum field size (bytes)
READING_SIZE = 12                     # Size per sensor reading (bytes)
```

### Packet Size Calculation

```
Minimum packet size: 14 bytes (header + checksum, no readings)
Maximum packet size: 14 + (16 × 12) = 206 bytes
Typical packet (1 reading): 26 bytes
Typical packet (8 readings): 110 bytes
```

### Server Configuration

**Default Values:**
- Host: `localhost`
- Port: `8888`
- Session name: `telemetry_session`
- CSV file: `output/{session_name}.csv`
- PCAP file: `output/{session_name}.pcap`
- Plot directory: `output/plots/{session_name}/`

### Client Configuration

**Default Values:**
- Device ID: `1001`
- Server: `localhost:8888`
- Interval: `1` second
- Duration: `0` (forever, until Ctrl+C)
- Batch size: `8` readings per packet
- Loss rate: `0.0%`
- Jitter: `0` ms
- Random seed: `None` (non-deterministic)

### Test Runner Configuration

**Default Values:**
- Runs per scenario: `5`
- Random seed: `42`
- Duration per test: `60` seconds
- Session name: `test_session`

### Sensor Value Ranges

**Temperature:**
- Base: `20.0°C`
- Range: `±5°C`
- Actual: `15.0°C` to `25.0°C`

**Humidity:**
- Base: `50.0%`
- Range: `±20%`
- Actual: `30.0%` to `70.0%`

**Voltage:**
- Base: `3.3V`
- Range: `±0.5V`
- Actual: `2.8V` to `3.8V`

---

## 📖 Usage Guide

### Basic Usage

#### Run Default Test Suite
```bash
python3 test_runner.py
```
- Runs 7 scenarios, 5 times each
- Generates plots and PCAP files per run
- Creates aggregated statistics

#### Custom Configuration
```bash
python3 test_runner.py --runs 10 --seed 12345 --duration 120
```

#### Manual Server + Client
```bash
# Terminal 1: Start server
python server.py --session my_test

# Terminal 2: Start client
python client.py --device-id 2001 --interval 5 --duration 60 --loss-rate 10.0
```

### Command-Line Arguments

#### `test_runner.py` - Test Orchestrator

**Purpose:** Orchestrates multiple test runs with different client configurations

| Argument | Type | Default | Required | Description |
|----------|------|---------|----------|-------------|
| `--session` | str | `test_session` | No | Session name for output files (used in CSV, PCAP, plot directory names) |
| `--duration` | int | `60` | No | Duration for each client run in seconds |
| `--runs` | int | `5` | No | Number of times to repeat each scenario (minimum: 2) |
| `--seed` | int | `42` | No | Random seed for reproducible experiments |
| `--manual` | flag | - | No | Manual mode: start server only, you start clients manually |

**Example:**
```bash
# Default: 5 runs, 60 seconds, seed=42
python3 test_runner.py

# Custom configuration
python3 test_runner.py --session my_test --runs 10 --duration 120 --seed 12345

# Manual mode (you control clients)
python3 test_runner.py --manual
```

**Output Files (per run):**
- `output/{session}_run{N}.csv` - Telemetry data
- `output/{session}_run{N}.pcap` - Packet capture (Linux/Mac)
- `output/{session}_run{N}_config.json` - Client metadata
- `output/plots/{session}_run{N}/` - 5 plots per run

**Aggregated Output:**
- `output/{session}_aggregated_stats.txt` - Statistics across all runs

---

#### `server.py` - Telemetry Collector Server

**Purpose:** Receives, logs, analyzes, and visualizes telemetry data

| Argument | Type | Default | Required | Description |
|----------|------|---------|----------|-------------|
| `--host` | str | `localhost` | No | Server hostname or IP address to bind to |
| `--port` | int | `8888` | No | UDP port to listen on |
| `--session` | str | `telemetry_session` | No | Session name for output files |

**Example:**
```bash
# Default: localhost:8888, session=telemetry_session
python server.py

# Custom configuration
python server.py --host 0.0.0.0 --port 9999 --session my_experiment
```

**Output Files:**
- `output/{session}.csv` - All telemetry data (one row per reading)
- `output/{session}.pcap` - Packet capture (Linux/Mac only, requires sudo)
- `output/{session}_config.json` - Client metadata (if provided by test_runner)
- `output/plots/{session}/` - 5 visualization plots

**Behavior:**
- Runs until `Ctrl+C` or `SIGTERM`
- On shutdown: analyzes data and generates plots automatically
- Logs all packets with timestamps and metadata
- Detects duplicates and gaps in sequence numbers

---

#### `client.py` - IoT Sensor Client

**Purpose:** Simulates IoT device sending telemetry data to server

| Argument | Type | Default | Required | Description |
|----------|------|---------|----------|-------------|
| `--device-id` | int | `1001` | No | Unique device identifier (1001-9999 recommended) |
| `--host` | str | `localhost` | No | Server hostname or IP address |
| `--port` | int | `8888` | No | Server UDP port |
| `--interval` | int | `1` | No | Reporting interval in seconds (time between packets) |
| `--duration` | int | `0` | No | Run duration in seconds (0 = run forever until Ctrl+C) |
| `--batch-size` | int | `8` | No | Number of sensor readings per packet (1-16) |
| `--no-batching` | flag | - | No | Disable batching (send 1 reading per packet) |
| `--loss-rate` | float | `0.0` | No | Simulated packet loss percentage (0.0-100.0) |
| `--jitter-ms` | int | `0` | No | Simulated network jitter in milliseconds (0-∞) |
| `--use-netem` | flag | - | No | Use kernel-level simulation via `tc netem` (Linux only, requires sudo) |
| `--disable-simulation` | flag | - | No | Disable all client-side simulation (use with external tools like Clumsy, WANem) |
| `--seed` | int | `None` | No | Random seed for reproducible sensor data and network simulation |

**Example:**
```bash
# Default: device 1001, 1s interval, 8 readings/packet, no simulation
python client.py

# High-frequency client (1 reading per packet)
python client.py --device-id 2001 --interval 1 --duration 60 --no-batching

# Batched client with loss simulation
python client.py --device-id 2002 --interval 30 --batch-size 16 --loss-rate 10.0

# Client with jitter
python client.py --device-id 2003 --interval 5 --duration 120 --jitter-ms 50

# Reproducible test
python client.py --device-id 2004 --interval 1 --duration 60 --seed 42

# Kernel-level simulation (Linux only)
python client.py --device-id 2005 --interval 1 --duration 60 --loss-rate 5.0 --use-netem

# With external tool (Clumsy on Windows) - disable client simulation
python client.py --device-id 2006 --interval 1 --duration 60 --disable-simulation
```

**Network Simulation Modes:**

1. **Application-Level (Default):**
   - Works on all platforms
   - No special privileges
   - Per-client control
   - Loss: Randomly skips `socket.sendto()`
   - Jitter: Random `time.sleep()` before sending

2. **Kernel-Level (netem, Linux only):**
   - Requires sudo
   - Uses `tc qdisc` command
   - More realistic (affects entire interface)
   - Bi-directional effects

3. **External Tools (Windows: Clumsy, etc.):**
   - Use `--disable-simulation` flag
   - Client sends all packets normally
   - External tool intercepts at network layer
   - More realistic network-level simulation
   - See `CLUMSY_WINDOWS_GUIDE.md` for details

**Sensor Data Generation:**
- Temperature: `20.0 ± 5.0°C` (15.0°C to 25.0°C)
- Humidity: `50.0 ± 20.0%` (30.0% to 70.0%)
- Voltage: `3.3 ± 0.5V` (2.8V to 3.8V)
- Values rounded to 2 decimal places

**Batching Behavior:**
- If `--batch-size N`: Generates N readings at once, sends in single packet
- If `--no-batching`: Generates 1 reading per interval, sends immediately
- More efficient: Larger batches = lower bytes per reading (amortizes header cost)

**Timing:**
- Uses precise scheduling to prevent drift
- Ensures exact interval spacing
- Respects duration limit strictly

### Parameter Summary Table

**Quick Reference - All Default Values:**

| Script | Parameter | Default Value | Notes |
|--------|-----------|---------------|-------|
| **test_runner.py** | `--session` | `test_session` | Output file prefix |
| | `--duration` | `60` | Seconds per test |
| | `--runs` | `5` | Runs per scenario (min: 2) |
| | `--seed` | `42` | Random seed |
| | `--manual` | (flag) | Manual mode |
| **server.py** | `--host` | `localhost` | Bind address |
| | `--port` | `8888` | UDP port |
| | `--session` | `telemetry_session` | Output file prefix |
| **client.py** | `--device-id` | `1001` | Device identifier |
| | `--host` | `localhost` | Server address |
| | `--port` | `8888` | Server port |
| | `--interval` | `1` | Seconds between packets |
| | `--duration` | `0` | 0 = forever |
| | `--batch-size` | `8` | Readings per packet |
| | `--no-batching` | (flag) | Disable batching |
| | `--loss-rate` | `0.0` | Packet loss % (0-100) |
| | `--jitter-ms` | `0` | Jitter milliseconds |
| | `--use-netem` | (flag) | Kernel-level sim (Linux) |
| | `--seed` | `None` | Random seed (None = non-deterministic) |

**Common Parameter Combinations:**

```bash
# Minimal test (defaults)
python3 test_runner.py

# Full custom test
python3 test_runner.py --session experiment1 --runs 10 --duration 120 --seed 12345

# Single client with network simulation
python client.py --device-id 2001 --interval 5 --duration 60 --loss-rate 10.0 --jitter-ms 20

# Server for manual testing
python server.py --session manual_test --port 8888
```

### Examples

#### High Loss Rate Test
```bash
python client.py --device-id 999 --interval 1 --duration 30 --loss-rate 30.0 --no-batching
```

#### Jitter Simulation
```bash
python client.py --device-id 998 --interval 1 --duration 30 --jitter-ms 100 --no-batching
```

#### Batched Transmission
```bash
python client.py --device-id 1005 --interval 30 --duration 60 --batch-size 16
```

#### Reproducible Test
```bash
python client.py --device-id 1001 --interval 1 --duration 60 --seed 42
```

---

## 📁 Output Structure

### After Running `test_runner.py --runs 5`

```
output/
├── test_session_run1.csv              # Run 1 data
├── test_session_run1.pcap              # Run 1 packet capture
├── test_session_run1_config.json       # Run 1 client metadata
├── test_session_run2.csv
├── test_session_run2.pcap
├── test_session_run2_config.json
├── ... (runs 3-5)
├── test_session_run5.csv
├── test_session_run5.pcap
├── test_session_run5_config.json
├── test_session_aggregated_stats.txt   # Aggregated statistics
└── plots/
    ├── test_session_run1/
    │   ├── packets_per_device.png
    │   ├── temperature_over_time.png
    │   ├── quality_metrics.png
    │   ├── bytes_per_report_vs_interval.png
    │   └── duplicate_rate_vs_loss.png
    ├── test_session_run2/
    │   └── ... (5 plots)
    └── ... (runs 3-5)
```

### CSV Format

**Columns:**
1. `timestamp` - Human-readable timestamp (YYYY-MM-DD HH:MM:SS)
2. `device_id` - Device identifier
3. `seq` - Packet sequence number
4. `packet_time` - Unix timestamp from packet
5. `arrival_time` - Unix timestamp when received
6. `duplicate_flag` - 1 if duplicate, 0 otherwise
7. `gap_flag` - 1 if gap detected, 0 otherwise
8. `msg_type` - 0=DATA, 1=HEARTBEAT
9. `readings_count` - Number of readings in packet
10. `checksum_flag` - 1 if checksum enabled
11. `checksum_value` - Checksum value
12. `checksum_valid` - 1 if valid, 0 if invalid
13. `packet_size_bytes` - Total packet size
14. `temperature` - Temperature reading (°C)
15. `humidity` - Humidity reading (%)
16. `voltage` - Voltage reading (V)
17. `processing_delay_ms` - Processing delay (milliseconds)

### Generated Plots

1. **`packets_per_device.png`**
   - Bar chart: Device ID vs Packet count
   - Shows data volume per device

2. **`temperature_over_time.png`**
   - Line graph: Reading number vs Temperature
   - One line per device
   - Shows sensor behavior over time

3. **`quality_metrics.png`**
   - Two bar charts: Duplicate rate and Gap rate per device
   - Shows protocol reliability

4. **`bytes_per_report_vs_interval.png`**
   - Line graph: Reporting interval vs Bytes per report
   - Shows efficiency of batching

5. **`duplicate_rate_vs_loss.png`**
   - Line graph: Packet loss % vs Duplicate rate
   - Shows how protocol handles loss

---

## ✅ Requirements Compliance

### High-Level Expectations & Constraints

| Requirement | Status | Implementation |
|------------|--------|----------------|
| **1. UDP Transport** | ✅ **COMPLIANT** | Uses `SOCK_DGRAM` (UDP) |
| **2. Cross-Platform** | ⚠️ **PARTIAL** | Works on Linux/Windows, PCAP Linux/Mac only |
| **3. Deterministic Seeds** | ✅ **COMPLIANT** | `--seed` parameter, `random.seed()` calls |
| **4. Log Packets + PCAP (2+ runs)** | ✅ **COMPLIANT** | CSV logging, PCAP capture, 2+ runs per scenario |
| **5. 5 Runs, Median/Range** | ✅ **COMPLIANT** | Min/median/max reporting, variance explanation |

### Compliance Details

**Requirement 1: UDP Transport**
- ✅ Primary transport is UDP
- ✅ No TCP usage

**Requirement 2: Cross-Platform**
- ✅ Python 3 code runs on Linux/Windows/Mac
- ⚠️ PCAP capture requires `tcpdump` (Linux/Mac only)
- ✅ Graceful fallback on Windows

**Requirement 3: Reproducible Scripts**
- ✅ `--seed` parameter for deterministic results
- ✅ `random.seed()` called before all randomization
- ✅ Seed documented in output files

**Requirement 4: Packet Logging**
- ✅ All packets logged to CSV with timestamps
- ✅ PCAP traces generated (Linux/Mac)
- ✅ Minimum 2 runs per scenario (configurable, default: 5)
- ✅ Separate PCAP files per run

**Requirement 5: Statistics Reporting**
- ✅ Each scenario runs 5 times (configurable)
- ✅ Reports **min/median/max** (not just mean)
- ✅ Calculates **range** and **standard deviation**
- ✅ Includes **variance explanation**

---

## 🔬 Technical Details

### Timing Precision

**Client Timing:**
- Uses `next_send_time` to prevent drift
- Sleeps until scheduled time
- Ensures exact interval spacing

**Example:**
```python
next_send_time = start_time  # Schedule first send immediately

while True:
    current_time = time.time()
    sleep_time = next_send_time - current_time
    if sleep_time > 0:
        time.sleep(sleep_time)
    
    # Send packet
    send_data(...)
    
    # Schedule next send AFTER sending (prevents drift)
    next_send_time += interval
```

### Network Simulation

**Application-Level:**
```python
# Loss simulation
if loss_rate > 0 and random.uniform(0, 100) < loss_rate:
    return  # Skip sending

# Jitter simulation
if jitter_ms > 0:
    time.sleep(random.uniform(0, jitter_ms / 1000.0))
```

**Kernel-Level (netem):**
```bash
sudo tc qdisc add dev lo root netem loss 5.0% delay 10ms
```

### Duplicate Detection

**Algorithm:**
```python
if device_id not in device_states:
    device_states[device_id] = {'last_sequence': sequence}
else:
    if sequence == device_states[device_id]['last_sequence']:
        duplicate = True
    elif sequence > device_states[device_id]['last_sequence'] + 1:
        gap = True
```

### Gap Detection

**Handles Sequence Wrap-Around:**
```python
# Normal gap
if sequence > last_sequence + 1:
    gap = True

# Wrap-around case (65536 → 0)
elif last_sequence > 65000 and sequence < 1000:
    # This is wrap-around, not a gap
    gap = False
```

### Checksum Validation

**Process:**
1. Extract checksum from packet
2. Calculate checksum of (header + payload)
3. Compare values
4. Set `checksum_valid = False` if mismatch
5. Log warning but don't drop packet

### Data Aggregation

**Process:**
1. Load CSV files from all runs
2. Tag each row with `run_number`
3. Group by device and metric
4. Calculate min/median/max across runs
5. Generate aggregated report

---

## 📈 Performance Characteristics

### Packet Sizes

| Readings | Header | Payload | Total | Efficiency |
|----------|--------|---------|-------|------------|
| 1 | 14 | 12 | 26 | 46% (12/26) |
| 8 | 14 | 96 | 110 | 87% (96/110) |
| 16 | 14 | 192 | 206 | 93% (192/206) |

**Efficiency = (payload bytes) / (total bytes)**

### Throughput

**Single Client (1s interval):**
- Packets per second: 1
- Bytes per second: ~26 (1 reading) to ~110 (8 readings)
- Readings per second: 1 to 8

**7 Clients (parallel):**
- Total packets per second: ~7
- Total bytes per second: ~182 to ~770
- Total readings per second: 7 to 56

### Memory Usage

**Server:**
- Device states: ~7 devices × 16 bytes = ~112 bytes
- Packet buffer: ~10 packets × 200 bytes = ~2 KB
- CSV buffer: Minimal (writes immediately)

**Client:**
- Batch buffer: 8 readings × 12 bytes = 96 bytes
- Socket buffer: OS-dependent (~64 KB default)

---

## 🛠️ Installation & Dependencies

### Required Packages

```bash
pip install pandas matplotlib psutil
```

### Optional (for PCAP on Linux)

```bash
sudo apt install tcpdump  # Ubuntu/Debian
```

### System Requirements

- **Python:** 3.7+
- **OS:** Linux, Windows, Mac
- **Permissions:** 
  - Normal user (application-level simulation)
  - Sudo (kernel-level netem, PCAP capture)

---

## 📚 Additional Documentation

- **`PROJECT_ARCHITECTURE.md`** - Detailed architecture documentation
- **`REQUIREMENTS_COMPLIANCE.md`** - Requirements compliance analysis
- **`REQUIREMENTS_FIXES_SUMMARY.md`** - Implementation fixes summary

---

## 🎓 Presentation Slides Outline

### Slide 1: Title
- TinyTelemV1 Protocol
- IoT Telemetry System
- Architecture & Implementation

### Slide 2: Overview
- Custom UDP protocol
- Client-server architecture
- Network simulation capabilities
- Automated testing framework

### Slide 3: System Architecture
- Component diagram
- Data flow
- Protocol stack

### Slide 4: Protocol Specification
- Packet format
- Message types
- Checksum algorithm
- Example packet

### Slide 5: Components
- protocol.py: Encoding/decoding
- client.py: Sensor simulation
- server.py: Data collection & analysis
- test_runner.py: Test orchestration

### Slide 6: Metrics & Statistics
- Per-run statistics
- Aggregated statistics (min/median/max)
- Quality metrics
- Performance metrics

### Slide 7: Network Simulation
- Application-level (cross-platform)
- Kernel-level (netem, Linux)
- Loss and jitter simulation

### Slide 8: Output & Results
- CSV data files
- PCAP traces
- Visualization plots
- Aggregated reports

### Slide 9: Requirements Compliance
- All 5 requirements met
- Reproducible experiments
- Comprehensive logging
- Statistical analysis

### Slide 10: Conclusion
- Fully functional system
- Production-ready protocol
- Comprehensive testing
- Complete documentation

---

## 📝 License & Credits

**Project:** TinyTelemV1 Protocol Implementation  
**Language:** Python 3  
**Protocol Version:** 1.0  
**Last Updated:** December 2024

---

## 🔗 Quick Reference

### Run Tests
```bash
python3 test_runner.py --runs 5 --seed 42
```

### Start Server
```bash
python server.py --session my_test
```

### Start Client
```bash
python client.py --device-id 1001 --interval 1 --duration 60 --loss-rate 5.0
```

### View Results
```bash
# CSV data
cat output/test_session_run1.csv

# Aggregated statistics
cat output/test_session_aggregated_stats.txt

# Plots
ls output/plots/test_session_run1/

# PCAP (requires Wireshark)
wireshark output/test_session_run1.pcap
```

---

**End of Documentation**
