#include "frame_db.hpp"

#include <chrono>
#include <iostream>
#include <string_view>

namespace {
void write_frame(sqlite3* db) {
    auto insert = frame_db::prepare_frame_insert(db);
    const auto now = std::chrono::steady_clock::now().time_since_epoch();
    const auto frame = simulate_pose(1, std::chrono::duration_cast<std::chrono::microseconds>(now).count());
    frame_db::insert_frame(insert.get(), frame);
    std::cout << "saved id=" << sqlite3_last_insert_rowid(db) << '\n';
}

void read_latest(sqlite3* db) {
    auto query = frame_db::prepare(db, R"(
        SELECT id, source, seq, mono_us, thumb, index_finger, middle, ring, little
        FROM frames ORDER BY id DESC LIMIT 1
    )");
    const int result = sqlite3_step(query.get());
    if (result == SQLITE_DONE) {
        throw std::runtime_error("no recorded frames");
    }
    frame_db::check(db, result, SQLITE_ROW);
    std::cout << "read id=" << sqlite3_column_int64(query.get(), 0)
              << " source=" << sqlite3_column_text(query.get(), 1)
              << " seq=" << sqlite3_column_int64(query.get(), 2)
              << " mono_us=" << sqlite3_column_int64(query.get(), 3)
              << " fingers=[";
    for (int column = 4; column < 9; ++column) {
        std::cout << (column == 4 ? "" : ",") << sqlite3_column_int(query.get(), column);
    }
    std::cout << "]\n";
}
}  // namespace

int main(int argc, char* argv[]) {
    if (argc != 3 || (std::string_view(argv[1]) != "write" && std::string_view(argv[1]) != "read")) {
        std::cerr << "Usage: glove_frame write|read DATABASE\n";
        return 1;
    }
    const bool writing = std::string_view(argv[1]) == "write";
    const int flags = writing ? SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE : SQLITE_OPEN_READONLY;
    try {
        auto db = frame_db::open(argv[2], flags);
        if (writing) {
            write_frame(db.get());
        } else {
            read_latest(db.get());
        }
    } catch (const std::exception& error) {
        std::cerr << argv[2] << ": " << error.what() << '\n';
        return 1;
    }
    return 0;
}
