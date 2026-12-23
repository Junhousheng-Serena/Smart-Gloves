import binascii
import re
import unittest
from pathlib import Path

from rk3588_receiver import StreamDecoder, decode_frame


def packet(values=None):
    if values is None:
        values = [1, 1000, 7, 999, 998, 997,
                  -1, 2, -3, 4, 8388608,
                  131072, 147456, 114688,
                  0, 0, 8192, 656, -656, 0]
    body = ("S1," + ",".join(map(str, values))).encode("ascii")
    return b"$" + body + f"*{binascii.crc_hqx(body, 0xFFFF):04X}\r\n".encode("ascii")


class ReceiverTests(unittest.TestCase):
    def test_units_and_polarity(self):
        result = decode_frame(packet())
        self.assertEqual(result["strain"]["counts"], [-1, 2, -3, 4, 8388608])
        self.assertEqual(result["magnetic"]["uT"], [0, 100, -100])
        self.assertEqual(result["palm_imu"]["accel_mg"], [0, 0, 1000])
        self.assertEqual(result["palm_imu"]["gyro_dps"], [10, -10, 0])
        self.assertEqual(result["palm_imu"]["age_ms"], 3)

    def test_every_split_point(self):
        frame = packet()
        for split in range(len(frame) + 1):
            decoder = StreamDecoder()
            self.assertEqual(len(decoder.feed(frame[:split]) + decoder.feed(frame[split:])), 1)
            self.assertEqual(decoder.bad_frames, 0)

    def test_noise_partial_corruption_and_recovery(self):
        decoder = StreamDecoder()
        bad = packet().replace(b"S1,1,", b"S1,2,", 1)
        result = decoder.feed(b"boot noise\r\n$broken" + bad + packet() + packet())
        self.assertEqual(len(result), 2)
        self.assertEqual(decoder.bad_frames, 2)

    def test_bounded_buffer(self):
        decoder = StreamDecoder()
        decoder.feed(b"$" + b"x" * 10000)
        self.assertLessEqual(len(decoder.pending), 384)
        self.assertEqual(len(decoder.feed(packet())), 1)

    def test_invalid_sensor_data_is_null(self):
        result = decode_frame(packet([1, 1000, 0, 0, 0, 0] + [0] * 14))
        for key, value in (("strain", "counts"), ("magnetic", "uT"), ("palm_imu", "gyro_dps")):
            self.assertFalse(result[key]["valid"])
            self.assertIsNone(result[key][value])

    def test_timer_wrap(self):
        result = decode_frame(packet([0, 5, 7, 0xFFFFFFFE, 4, 5] + [0] * 14))
        self.assertEqual(result["strain"]["age_ms"], 7)

    def test_stale_or_out_of_range_rejected(self):
        for values in ([1, 1000, 7, 0, 0, 0] + [0] * 14,
                       [1, 1000, 8, 1000, 1000, 1000] + [0] * 14,
                       [1, 1000, 7, 1000, 1000, 1000] + [0] * 5 + [262144, 0, 0] + [0] * 6):
            with self.assertRaises(ValueError):
                decode_frame(packet(values))

    def test_firmware_format_and_worst_case_length(self):
        source = (Path(__file__).parent / "Core/Src/main.c").read_text()
        block = source[source.index('"$S1,'):source.index('(unsigned long)sequence++')]
        parts = re.findall(r'"([^"\n]*)"', block)
        template = "".join(parts).replace("%lu", "%d").replace("%ld", "%d").replace("%u", "%d")
        values = [0xFFFFFFFF, 0xFFFFFFFF, 7] + [0xFFFFFFFF] * 3
        values += [-8388607] * 5 + [262143] * 3 + [-32768] * 6
        body = (template % tuple(values)).encode("ascii")
        frame = body + f"*{binascii.crc_hqx(body[1:], 0xFFFF):04X}\r\n".encode("ascii")
        self.assertLess(len(frame), 384)
        self.assertEqual(decode_frame(frame)["valid_mask"], 7)
        self.assertNotIn("BMI160_CS4", source)
        self.assertNotIn("BMI160_CS5", source)

    def test_crc_known_vector_matches_firmware_algorithm(self):
        crc = 0xFFFF
        for byte in b"123456789":
            crc ^= byte << 8
            for _ in range(8):
                crc = ((crc << 1) ^ (0x1021 if crc & 0x8000 else 0)) & 0xFFFF
        self.assertEqual(crc, 0x29B1)
        self.assertEqual(crc, binascii.crc_hqx(b"123456789", 0xFFFF))


if __name__ == "__main__":
    unittest.main()
