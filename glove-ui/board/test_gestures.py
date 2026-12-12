import unittest

from gesture_clips import CLIPS, INDEX, REST, THUMB, replay_clip
from gestures import GestureRecognizer


class GestureTests(unittest.TestCase):
    def test_labeled_clips(self):
        expected = {
            "index": ["next"], "thumb": ["select"], "hold": ["select"],
            "repeat": ["next", "next"], "linked": ["next"],
            "release": [], "little": [], "ambiguous": [], "idle": [],
        }
        self.assertEqual(set(CLIPS), set(expected))
        for key, actions in expected.items():
            with self.subTest(clip=key):
                frames = replay_clip(key)["frames"]
                self.assertEqual([f["action"] for f in frames if "action" in f], actions)
                for i, frame in enumerate(frames):
                    self.assertEqual((frame["seq"], frame["mono_us"]), (i + 1, i * 10_000))
                    self.assertEqual(len(frame["fingers"]), 5)

    def events(self, poses, timestamps=None, numbers=None):
        decoder = GestureRecognizer()
        times = timestamps if timestamps is not None else [i * 10_000 for i in range(len(poses))]
        seq = numbers if numbers is not None else range(1, len(poses) + 1)
        return [(t, event) for n, t, pose in zip(seq, times, poses)
                if (event := decoder.feed(n, t, pose)) is not None]

    def test_short_release_does_not_rearm(self):
        poses = [REST] * 10 + [INDEX] * 20 + [REST] * 4 + [THUMB] * 20 + [REST] * 10 + [THUMB] * 20
        self.assertEqual([a for _, a in self.events(poses)], ["next", "select"])

    def test_short_twitch_does_not_select(self):
        self.assertEqual(self.events([REST] * 10 + [THUMB] * 6 + [REST] * 10), [])

    def test_hold_uses_elapsed_time(self):
        poses = [REST] * 3 + [INDEX] * 4
        times = [0, 40_000, 80_000, 91_000, 109_000, 137_000, 161_000]
        self.assertEqual(self.events(poses, times), [(161_000, "next")])

    def test_discontinuity_requires_fresh_release(self):
        poses = [REST] * 10 + [THUMB] * 20 + [REST] * 10 + [INDEX] * 20
        for fault in ("lost-frame", "time-gap", "clock-reset"):
            with self.subTest(fault=fault):
                numbers = list(range(1, len(poses) + 1))
                times = [i * 10_000 for i in range(len(poses))]
                for i in range(14, len(poses)):
                    if fault == "lost-frame":
                        numbers[i] += 1
                    elif fault == "time-gap":
                        times[i] += 120_000
                    else:
                        times[i] -= 140_000
                self.assertEqual([a for _, a in self.events(poses, times, numbers)], ["next"])


if __name__ == "__main__":
    unittest.main()
