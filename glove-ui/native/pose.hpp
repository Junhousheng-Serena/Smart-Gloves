#pragma once

#include <array>
#include <cstddef>
#include <cstdint>

struct PoseFrame {
    std::uint64_t sequence;      // 模拟源节拍编号，从 1 开始
    std::int64_t monotonic_us;   // 读取定时器后取得的板端单调时间
    std::array<int, 5> fingers;  // 拇指到小指，弯曲程度 0～100%
};

inline PoseFrame simulate_pose(std::uint64_t tick, std::int64_t monotonic_us) {
    PoseFrame frame{tick, monotonic_us, {}};
    for (std::size_t finger = 0; finger < frame.fingers.size(); ++finger) {
        const int phase = static_cast<int>((tick % 200 + 20 * finger) % 200);
        frame.fingers[finger] = phase <= 100 ? phase : 200 - phase;
    }
    return frame;
}
