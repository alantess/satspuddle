cmake_minimum_required(VERSION 3.30)
project(satspuddle_core VERSION 0.1.0 LANGUAGES CXX)

# conan.profile sets the compiler and the C++ version.
set(CMAKE_CXX_SCAN_FOR_MODULES OFF)
set(CMAKE_POSITION_INDEPENDENT_CODE ON) # the libraries end up inside a Python module
set(CMAKE_EXPORT_COMPILE_COMMANDS ON) # for clangd

# Python only needs to see the module's init function. Hiding everything else also lets the
# compiler inline more, which makes loading about 5% faster.
set(CMAKE_CXX_VISIBILITY_PRESET hidden)
set(CMAKE_VISIBILITY_INLINES_HIDDEN ON)
set(CMAKE_SKIP_RPATH ON) # the module needs no library from outside the system's folders

# Must match the project's .python-version; `uv run` points this at the project's .venv.
find_package(Python 3.14 REQUIRED COMPONENTS Interpreter Development.Module)
find_package(Threads REQUIRED)
find_package(OpenSSL REQUIRED)
find_package(nanobind CONFIG REQUIRED)

# Shared by every target of ours: warnings, and includes written from core/.
add_library(core_options INTERFACE)
target_compile_options(core_options INTERFACE -Wall -Wextra -Wpedantic)
target_include_directories(core_options INTERFACE ${CMAKE_CURRENT_SOURCE_DIR})

add_subdirectory(hash)
add_subdirectory(block)
add_subdirectory(index)
add_subdirectory(arrow)
add_subdirectory(pipeline)
add_subdirectory(python)
add_subdirectory(tools)
