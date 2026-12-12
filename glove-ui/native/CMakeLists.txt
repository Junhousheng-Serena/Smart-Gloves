cmake_minimum_required(VERSION 3.16)
project(glove_timer LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED YES)
set(CMAKE_CXX_EXTENSIONS NO)

add_executable(glove_timer timer_demo.cpp sim_timer.cpp)

find_package(SQLite3)
if(SQLite3_FOUND)
    add_executable(glove_frame frame_demo.cpp)
    target_link_libraries(glove_frame PRIVATE SQLite::SQLite3)
    add_executable(glove_record record_demo.cpp sim_timer.cpp)
    target_link_libraries(glove_record PRIVATE SQLite::SQLite3)
endif()
