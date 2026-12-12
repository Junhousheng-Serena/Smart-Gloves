#pragma once

#include "pose.hpp"
#include <memory>
#include <stdexcept>
#include <sqlite3.h>

namespace frame_db {
using Database = std::unique_ptr<sqlite3, decltype(&sqlite3_close)>;
using Statement = std::unique_ptr<sqlite3_stmt, decltype(&sqlite3_finalize)>;

inline void check(sqlite3* db, int result, int expected = SQLITE_OK) {
    if (result != expected) {
        throw std::runtime_error(sqlite3_errmsg(db));
    }
}

inline Database open(const char* path, int flags) {
    sqlite3* handle = nullptr;
    const int result = sqlite3_open_v2(path, &handle, flags, nullptr);
    Database db(handle, sqlite3_close);
    check(db.get(), result);
    return db;
}

inline void execute(sqlite3* db, const char* sql) {
    check(db, sqlite3_exec(db, sql, nullptr, nullptr, nullptr));
}

inline Statement prepare(sqlite3* db, const char* sql) {
    sqlite3_stmt* statement = nullptr;
    check(db, sqlite3_prepare_v2(db, sql, -1, &statement, nullptr));
    return Statement(statement, sqlite3_finalize);
}

inline Statement prepare_frame_insert(sqlite3* db) {
    execute(db, R"(
        CREATE TABLE IF NOT EXISTS frames (
            id INTEGER PRIMARY KEY, source TEXT NOT NULL,
            seq INTEGER NOT NULL, mono_us INTEGER NOT NULL,
            thumb INTEGER NOT NULL, index_finger INTEGER NOT NULL,
            middle INTEGER NOT NULL, ring INTEGER NOT NULL, little INTEGER NOT NULL
        )
    )");
    return prepare(db, R"(
        INSERT INTO frames (source, seq, mono_us, thumb, index_finger, middle, ring, little)
        VALUES ('sim', ?, ?, ?, ?, ?, ?, ?)
    )");
}

inline void insert_frame(sqlite3_stmt* stmt, const PoseFrame& frame) {
    sqlite3* db = sqlite3_db_handle(stmt);
    check(db, sqlite3_bind_int64(stmt, 1, static_cast<sqlite3_int64>(frame.sequence)));
    check(db, sqlite3_bind_int64(stmt, 2, frame.monotonic_us));
    for (std::size_t i = 0; i < frame.fingers.size(); ++i) {
        check(db, sqlite3_bind_int(stmt, 3 + static_cast<int>(i), frame.fingers[i]));
    }
    check(db, sqlite3_step(stmt), SQLITE_DONE);
    check(db, sqlite3_reset(stmt));
}
}  // namespace frame_db
