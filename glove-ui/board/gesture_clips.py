"""带标签的 100 Hz 模拟片段。标签只供选片，识别器逐帧读取实际五指值。"""

from gestures import GestureRecognizer


REST = (4, 5, 4, 5, 4)
THUMB = (36, 6, 4, 5, 4)
INDEX = (4, 37, 6, 5, 4)
LITTLE = (4, 5, 4, 8, 36)
LINKED = (4, 37, 15, 6, 4)
AMBIGUOUS = (4, 5, 4, 31, 35)

# 每段给出“帧数、目标姿态”。相邻姿态之间用六帧渐变。
CLIPS = {
    "index": ("食指轻弯", [(16, REST), (22, INDEX), (18, REST)]),
    "thumb": ("大拇指轻弯", [(16, REST), (22, THUMB), (18, REST)]),
    "hold": ("大拇指持续保持", [(16, REST), (130, THUMB), (18, REST)]),
    "repeat": ("食指松开后再弯", [(16, REST), (22, INDEX), (22, REST), (22, INDEX), (18, REST)]),
    "release": ("从弯曲姿态松开", [(24, THUMB), (24, REST)]),
    "linked": ("食指带动中指轻微弯曲", [(16, REST), (32, LINKED), (18, REST)]),
    "little": ("小指轻弯", [(16, REST), (22, LITTLE), (18, REST)]),
    "ambiguous": ("小指与无名指明显联动", [(16, REST), (28, AMBIGUOUS), (22, LITTLE), (18, REST)]),
    "idle": ("静止时的小幅波动", [(24, REST), (20, (5, 7, 4, 6, 5)), (24, REST)]),
}


def make_frames(segments):
    previous = segments[0][1]
    frames = []
    for length, target in segments:
        for step in range(1, length + 1):
            weight = min(step, 6)
            fingers = [round((a * (6 - weight) + b * weight) / 6) for a, b in zip(previous, target)]
            seq = len(frames) + 1
            mono_us = (seq - 1) * 10_000
            frames.append({"seq": seq, "mono_us": mono_us, "fingers": fingers})
        previous = target
    return frames


def replay_clip(clip_id):
    label, segments = CLIPS[clip_id]
    frames = make_frames(segments)
    recognizer = GestureRecognizer()
    for frame in frames:
        action = recognizer.feed(frame["seq"], frame["mono_us"], frame["fingers"])
        if action:
            frame["action"] = action
    return {"label": label, "frames": frames}
