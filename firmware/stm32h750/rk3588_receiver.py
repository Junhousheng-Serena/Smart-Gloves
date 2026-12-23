"""Receive STM32 S1 snapshots over an RS485 serial adapter; output JSON Lines."""

import argparse
import binascii
import json
import sys
import time


MAX_FRAME = 384
UINT32_MAX = 0xFFFFFFFF


def decode_frame(frame):
    if len(frame) > MAX_FRAME or not frame.startswith(b"$") or not frame.endswith(b"\r\n"):
        raise ValueError("invalid frame envelope")
    try:
        payload, checksum = frame[1:-2].rsplit(b"*", 1)
        if len(checksum) != 4 or any(c not in b"0123456789abcdefABCDEF" for c in checksum):
            raise ValueError("invalid checksum field")
        if binascii.crc_hqx(payload, 0xFFFF) != int(checksum, 16):
            raise ValueError("CRC mismatch")
        fields = payload.split(b",")
        if len(fields) != 21 or fields[0] != b"S1":
            raise ValueError("unsupported version or field count")
        values = []
        for field in fields[1:]:
            digits = field[1:] if field.startswith(b"-") else field
            if not digits or any(c not in b"0123456789" for c in digits):
                raise ValueError("invalid integer")
            values.append(int(field))
        seq, tick, valid, adc_ms, mag_ms, imu_ms = values[:6]
        if any(not 0 <= x <= UINT32_MAX for x in (seq, tick, adc_ms, mag_ms, imu_ms)):
            raise ValueError("invalid sequence or timestamp")
        if not 0 <= valid <= 7:
            raise ValueError("invalid validity mask")
        adc = values[6:11]
        mag = values[11:14]
        imu = values[14:20]
        # ADC polarity is inverted in firmware; -(-8388608) is valid here.
        if any(not -8388607 <= x <= 8388608 for x in adc):
            raise ValueError("invalid ADC count")
        if any(not 0 <= x <= 262143 for x in mag):
            raise ValueError("invalid magnetic count")
        if any(not -32768 <= x <= 32767 for x in imu):
            raise ValueError("invalid IMU count")
        ages = [(tick - stamp) & UINT32_MAX for stamp in (adc_ms, mag_ms, imu_ms)]
        if any(valid & (1 << i) and age > 100 for i, age in enumerate(ages)):
            raise ValueError("valid sample exceeds freshness limit")
    except (ValueError, OverflowError) as error:
        raise ValueError(str(error)) from error

    return {
        "version": "S1", "sequence": seq, "frame_ms": tick, "valid_mask": valid,
        "strain": {
            "valid": bool(valid & 1), "sample_ms": adc_ms, "age_ms": ages[0] if valid & 1 else None,
            "channels": ["AIN1", "AIN2", "AIN3", "AIN6", "AIN7"],
            "counts": adc if valid & 1 else None,
        },
        "magnetic": {
            "valid": bool(valid & 2), "sample_ms": mag_ms, "age_ms": ages[1] if valid & 2 else None,
            "raw": mag if valid & 2 else None,
            "uT": [(x - 131072) * 100 / 16384 for x in mag] if valid & 2 else None,
        },
        "palm_imu": {
            "cs": "CS0", "valid": bool(valid & 4), "sample_ms": imu_ms,
            "age_ms": ages[2] if valid & 4 else None,
            "raw": imu if valid & 4 else None,
            "accel_mg": [x * 1000 / 8192 for x in imu[:3]] if valid & 4 else None,
            "gyro_dps": [x / 65.6 for x in imu[3:]] if valid & 4 else None,
        },
    }


class StreamDecoder:
    """Bounded parser supporting partial frames, noise and in-stream resync."""

    def __init__(self):
        self.pending = bytearray()
        self.bad_frames = 0

    def feed(self, data):
        results = []
        for byte in data:
            if byte == ord("$"):
                if self.pending:
                    self.bad_frames += 1
                self.pending = bytearray(b"$")
            elif self.pending:
                self.pending.append(byte)
                if len(self.pending) > MAX_FRAME:
                    self.pending.clear()
                    self.bad_frames += 1
                elif byte == 10:
                    try:
                        results.append(decode_frame(bytes(self.pending)))
                    except ValueError:
                        self.bad_frames += 1
                    self.pending.clear()
        return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True, help="RS485 adapter, e.g. /dev/ttyUSB0")
    parser.add_argument("--baud", type=int, default=1000000)
    parser.add_argument("--limit", type=int, default=0, help="stop after N valid frames; 0=continuous")
    args = parser.parse_args()
    if args.baud <= 0 or args.limit < 0:
        parser.error("baud must be positive; limit must be nonnegative")
    try:
        import serial
    except ImportError:
        parser.exit(1, "Install dependency: python3 -m pip install pyserial\n")

    decoder = StreamDecoder()
    count = 0
    previous = None
    last_received = last_notice = time.monotonic()
    last_bad = 0
    try:
        with serial.Serial(args.port, args.baud, timeout=0.2, bytesize=8,
                           parity="N", stopbits=1, xonxoff=False, rtscts=False, dsrdtr=False) as port:
            print(f"Receiving {args.port} at {args.baud} 8N1", file=sys.stderr)
            while not args.limit or count < args.limit:
                for snapshot in decoder.feed(port.read(4096)):
                    last_received = time.monotonic()
                    gap = None
                    if previous is not None:
                        delta = (snapshot["sequence"] - previous) & UINT32_MAX
                        # Backward jumps / resets are a resync, not billions of lost frames.
                        if 0 < delta < 0x80000000:
                            gap = delta - 1
                    snapshot["sequence_gap"] = gap
                    previous = snapshot["sequence"]
                    print(json.dumps(snapshot, ensure_ascii=False), flush=True)
                    count += 1
                    if args.limit and count >= args.limit:
                        break
                now = time.monotonic()
                if now - last_notice >= 5:
                    if now - last_received >= 5:
                        print("No valid S1 frame for 5 seconds", file=sys.stderr)
                    if decoder.bad_frames != last_bad:
                        print(f"Rejected frames: {decoder.bad_frames}", file=sys.stderr)
                        last_bad = decoder.bad_frames
                    last_notice = now
    except KeyboardInterrupt:
        pass
    except (serial.SerialException, OSError) as error:
        parser.exit(1, f"Serial error: {error}\n")


if __name__ == "__main__":
    main()
