import struct
import time
import logging
from typing import List, Optional
from dataclasses import dataclass

# Protocol Constants
TINYTELEM_VERSION = 0x01
MSG_DATA = 0x00
MSG_HEARTBEAT = 0x01
MAX_PAYLOAD_SIZE = 200
MAX_READINGS_PER_PACKET = 16
HEADER_SIZE = 12
CHECKSUM_SIZE = 2
READING_SIZE = 12



@dataclass
class SensorReading:
    temperature: float
    humidity: float
    voltage: float

# Code Reformat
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
    checksum_valid: bool = True  # New field for checksum validation result


class TinyTelemV1Encoder:
    """Encoder and Decoder for TinyTelemV1 protocol"""

    @staticmethod
    def calculate_checksum(data: bytes) -> int:
        """Calculate simple 16-bit checksum"""
        if len(data) % 2 != 0:
            data += b'\x00'
        checksum = 0
        for i in range(0, len(data), 2):
            checksum += (data[i] << 8) + data[i + 1]
        return checksum & 0xFFFF

    @staticmethod
    def encode_reading(reading: SensorReading) -> bytes:
        """Encode a single sensor reading (12 bytes)"""
        return struct.pack('>fff', reading.temperature, reading.humidity, reading.voltage)

    @staticmethod
    def decode_reading(data: bytes) -> SensorReading:
        """Decode a single sensor reading"""
        temp, hum, volt = struct.unpack('>fff', data)
        return SensorReading(temp, hum, volt)

    @staticmethod
    def create_packet(device_id: int, sequence: int, msg_type: int,
                      readings: List[SensorReading], use_checksum: bool = True) -> bytes:
        """Create a TinyTelemV1 packet"""

        # Encode payload
        payload = b''
        for reading in readings:
            payload += TinyTelemV1Encoder.encode_reading(reading)

        # Create header (first 12 bytes)
        timestamp = int(time.time())
        #change var name to num_readings
        payload_size = len(readings)
        checksum_flag = 0x01 if use_checksum else 0x00

        header = struct.pack('>H B H I B B B',
                             device_id,
                             TINYTELEM_VERSION,
                             sequence,  # Now 2 bytes
                             timestamp,
                             msg_type,
                             payload_size,
                             checksum_flag)

        packet = header

        # Add checksum if enabled
        if use_checksum:
            checksum_data = header + payload
            checksum = TinyTelemV1Encoder.calculate_checksum(checksum_data)
            packet += struct.pack('>H', checksum)
        else:
            packet += b'\x00\x00'  # Empty checksum field

        packet += payload

        return packet

    @staticmethod
    def parse_packet(data: bytes) -> Optional[TelemetryPacket]:
        """Parse a TinyTelemV1 packet"""
        #could remove i think
        if len(data) < HEADER_SIZE + CHECKSUM_SIZE:
            logging.error(f"Packet too small: {len(data)} bytes")
            return None

        try:
            # Parse header - FIXED format
            header = data[:HEADER_SIZE]
            (device_id, version, sequence, timestamp,
             msg_type, payload_size, checksum_flag) = struct.unpack('>H B H I B B B', header)

            # Verify version
            if version != TINYTELEM_VERSION:
                logging.error(f"Invalid version: {version}")
                return None

            # Extract checksum and payload
            checksum = struct.unpack('>H', data[HEADER_SIZE:HEADER_SIZE + CHECKSUM_SIZE])[0]
            payload_start = HEADER_SIZE + CHECKSUM_SIZE
            payload = data[payload_start:]

            # Verify checksum if enabled
            checksum_valid = True
            if checksum_flag & 0x01:
                calculated_checksum = TinyTelemV1Encoder.calculate_checksum(header + payload)
                if calculated_checksum != checksum and checksum != 0:
                    checksum_valid = False
                    logging.warning(f"Checksum mismatch: {calculated_checksum} != {checksum}")

            # Parse readings
            readings = []
            expected_payload_size = payload_size * READING_SIZE

            if len(payload) >= expected_payload_size:
                for i in range(payload_size):
                    reading_start = i * READING_SIZE
                    reading_end = reading_start + READING_SIZE
                    if reading_end <= len(payload):
                        reading_data = payload[reading_start:reading_end]
                        readings.append(TinyTelemV1Encoder.decode_reading(reading_data))

            return TelemetryPacket(
                device_id=device_id,
                sequence=sequence,
                timestamp=timestamp,
                msg_type=msg_type,
                payload_size=payload_size,
                checksum_flag=bool(checksum_flag & 0x01),
                checksum=checksum,
                readings=readings,
                checksum_valid=checksum_valid  # Include checksum validation result
            )

        except Exception as e:
            logging.error(f"Error parsing packet: {e}")
            return None