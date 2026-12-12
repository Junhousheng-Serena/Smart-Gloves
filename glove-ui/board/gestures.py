"""用五指弯曲百分比和采样端单调时间识别沟通板的两种输入。"""


class GestureRecognizer:
    # 阶段 2 的模拟样本参数。时间单位为微秒。
    ACTIVATE = 28
    OTHER_MAX = 18
    MIN_LEAD = 16
    RELEASE = 10
    HOLD_US = 70_000
    RELEASE_US = 80_000
    MAX_GAP_US = 50_000
    ACTIONS = {0: "select", 1: "next"}  # 拇、食、中、无名、小

    def __init__(self):
        self.last_seq = None
        self.last_us = None
        self.disarm()

    def disarm(self):
        self.armed = False
        self.neutral_since = None
        self.candidate = None
        self.candidate_since = None

    def feed(self, seq, mono_us, fingers):
        """每帧返回一个输入或 None。开始和采样中断后都要先观察到完整复位。"""
        if self.last_seq is not None and (
            seq != self.last_seq + 1 or not 0 < mono_us - self.last_us <= self.MAX_GAP_US
        ):
            self.disarm()
        self.last_seq = seq
        self.last_us = mono_us
        if len(fingers) != 5 or not all(0 <= value <= 100 for value in fingers):
            self.disarm()
            return None

        peak = max(fingers)
        if peak <= self.RELEASE:
            self.candidate = None
            if self.neutral_since is None:
                self.neutral_since = mono_us
            if mono_us - self.neutral_since >= self.RELEASE_US:
                self.armed = True
            return None

        self.neutral_since = None
        if not self.armed or peak < self.ACTIVATE:
            self.candidate = None
            return None
        finger = fingers.index(peak)
        other = max(value for i, value in enumerate(fingers) if i != finger)
        action = self.ACTIONS.get(finger)
        if action is None or other > self.OTHER_MAX or peak - other < self.MIN_LEAD:
            # 联动过强时丢弃整次动作，避免在两根手指先后松开时误触。
            self.disarm()
            return None
        if self.candidate != action:
            self.candidate = action
            self.candidate_since = mono_us
        if mono_us - self.candidate_since < self.HOLD_US:
            return None
        self.disarm()
        return action
