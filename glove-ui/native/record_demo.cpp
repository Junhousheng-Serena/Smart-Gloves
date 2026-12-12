#include "frame_db.hpp"
#include "sim_timer.hpp"

#include <iostream>

namespace {
sqlite3_int64 row_count(sqlite3* db) {
    auto count = frame_db::prepare(db, "SELECT COUNT(*) FROM frames");
    frame_db::check(db, sqlite3_step(count.get()), SQLITE_ROW);
    return sqlite3_column_int64(count.get(), 0);
}
}  // namespace

int main(int argc, char* argv[]) {
    if (argc != 2) {
        std::cerr << "Usage: glove_record DATABASE\n";
        return 1;
    }
    try {
        auto db = frame_db::open(argv[1], SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE);
        auto insert = frame_db::prepare_frame_insert(db.get());

        std::vector<PoseFrame> frames;
        if (run_sim_timer(&frames) != 0 || frames.empty()) {
            return 1;
        }

        // 这 10 秒最多生成 1000 帧。采集结束后再写盘，避免写盘影响定时。
        // 事务期间只有一个写入者，因此两次行数之差只计入本轮录制。
        frame_db::execute(db.get(), "BEGIN IMMEDIATE");
        const auto previous_rows = row_count(db.get());
        for (const auto& frame : frames) {
            frame_db::insert_frame(insert.get(), frame);
        }
        const auto stored = row_count(db.get()) - previous_rows;
        if (stored != static_cast<sqlite3_int64>(frames.size())) {
            throw std::runtime_error("row count does not match the number of generated frames");
        }
        frame_db::execute(db.get(), "COMMIT");
        std::cout << "recorded source=sim generated=" << frames.size()
                  << " stored=" << stored
                  << " skipped_ticks=" << frames.back().sequence - frames.size() << '\n';
    } catch (const std::exception& error) {
        // 按作用域关闭数据库时，SQLite 会回滚尚未提交的这一轮写入。
        std::cerr << argv[1] << ": " << error.what() << '\n';
        return 1;
    }
    return 0;
}
