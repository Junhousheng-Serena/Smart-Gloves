#pragma once

#include "pose.hpp"
#include <vector>

// 如需录制，传入容器接收本次实验实际生成的帧。
int run_sim_timer(std::vector<PoseFrame>* frames = nullptr);
