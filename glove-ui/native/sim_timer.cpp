#include "sim_timer.hpp"

#include <algorithm>
#include <cerrno>
#include <cstdio>
#include <iomanip>
#include <iostream>
#include <sys/timerfd.h>
#include <time.h>
#include <unistd.h>

namespace {
constexpr std::uint64_t ticks_per_second = 100;
constexpr long period_ns = 1'000'000'000L / ticks_per_second;
constexpr std::uint64_t duration_seconds = 10;

struct TimerStats {
    std::uint64_t reads = 0;
    std::uint64_t expirations = 0;
    std::uint64_t max_batch = 0;
};

std::int64_t to_us(const timespec& ts) {
    return static_cast<std::int64_t>(ts.tv_sec) * 1'000'000 + ts.tv_nsec / 1'000;
}

void print_summary(double elapsed_s, const TimerStats& stats, const PoseFrame& frame) {
    std::cout << std::fixed << std::setprecision(6)
              << "source=sim elapsed_s=" << elapsed_s
              << " reads=" << stats.reads << " expirations=" << stats.expirations
              << " max_batch=" << stats.max_batch << " seq=" << frame.sequence
              << " mono_us=" << frame.monotonic_us << " fingers=[";
    for (std::size_t i = 0; i < frame.fingers.size(); ++i) {
        std::cout << (i == 0 ? "" : ",") << frame.fingers[i];
    }
    std::cout << ']' << std::endl;
}

int run_timer(int fd, std::vector<PoseFrame>* frames) {
    timespec start{};
    if (clock_gettime(CLOCK_MONOTONIC, &start) == -1) {
        std::perror("clock_gettime");
        return 1;
    }

    itimerspec timer{};
    timer.it_interval.tv_nsec = period_ns;
    timer.it_value = timer.it_interval;
    if (timerfd_settime(fd, 0, &timer, nullptr) == -1) {
        std::perror("timerfd_settime");
        return 1;
    }

    TimerStats stats;
    std::uint64_t reported_seconds = 0;
    while (stats.expirations < ticks_per_second * duration_seconds) {
        std::uint64_t batch = 0;
        const ssize_t bytes = read(fd, &batch, sizeof(batch));
        if (bytes == -1 && errno == EINTR) {
            continue;
        }
        if (bytes == -1) {
            std::perror("read(timerfd)");
            return 1;
        }
        if (bytes != sizeof(batch)) {
            std::cerr << "Incomplete timerfd count\n";
            return 1;
        }

        timespec now{};
        if (clock_gettime(CLOCK_MONOTONIC, &now) == -1) {
            std::perror("clock_gettime");
            return 1;
        }
        ++stats.reads;
        stats.expirations += batch;
        stats.max_batch = std::max(stats.max_batch, batch);
        // 晚醒时只生成最新节拍的姿态，序号的跳变保留了中间的空缺。
        const PoseFrame frame = simulate_pose(stats.expirations, to_us(now));
        if (frames) {
            frames->push_back(frame);
        }

        const auto whole_seconds = stats.expirations / ticks_per_second;
        if (whole_seconds > reported_seconds) {
            print_summary((frame.monotonic_us - to_us(start)) / 1'000'000.0, stats, frame);
            reported_seconds = whole_seconds;
        }
    }
    return 0;
}
}  // namespace

int run_sim_timer(std::vector<PoseFrame>* frames) {
    if (frames) {
        frames->clear();
        frames->reserve(ticks_per_second * duration_seconds);
    }
    const int fd = timerfd_create(CLOCK_MONOTONIC, TFD_CLOEXEC);
    if (fd == -1) {
        std::perror("timerfd_create");
        return 1;
    }
    const int result = run_timer(fd, frames);
    close(fd);
    return result;
}
