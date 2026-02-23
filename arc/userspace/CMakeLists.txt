cmake_minimum_required(VERSION 3.15)
project(arc_esp CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

# Include directories
include_directories(${CMAKE_CURRENT_SOURCE_DIR}/include)
include_directories(${CMAKE_CURRENT_SOURCE_DIR}/../common)

# arc_esp - main ESP server
add_executable(arc_esp src/arc_esp.cpp)
target_compile_options(arc_esp PRIVATE -Wall -Wextra -O2 -msse4.1 -mssse3)
target_link_libraries(arc_esp pthread)
