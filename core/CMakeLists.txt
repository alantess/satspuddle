cmake_minimum_required(VERSION 3.30)
# Conan gets OpenSSL (see conanfile.py) when project() runs.
list(APPEND CMAKE_PROJECT_TOP_LEVEL_INCLUDES ${CMAKE_CURRENT_LIST_DIR}/cmake/conan_provider.cmake)
project(satspuddle_core VERSION 0.2.0 LANGUAGES CXX)

# Any compiler with C++23: GCC 14 or newer. Set CXX to pick one, e.g. CXX=g++-15.
set(CMAKE_CXX_STANDARD 23)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()
set(CMAKE_CXX_SCAN_FOR_MODULES OFF)
set(CMAKE_POSITION_INDEPENDENT_CODE ON) # the libraries end up inside a Python module
set(CMAKE_EXPORT_COMPILE_COMMANDS ON) # for clangd

# Python only needs to see the module's init function. Hiding everything else also lets the
# compiler inline more, which makes loading about 5% faster.
set(CMAKE_CXX_VISIBILITY_PRESET hidden)
set(CMAKE_VISIBILITY_INLINES_HIDDEN ON)
set(CMAKE_SKIP_RPATH ON) # the module needs no library from outside the system's folders

# pip and uv point this at the Python the package is built for.
find_package(Python 3.14 REQUIRED COMPONENTS Interpreter Development.Module)
find_package(Threads REQUIRED)
find_package(OpenSSL REQUIRED)
# nanobind comes from PyPI: a build requirement in pyproject.toml, and in uv's dev group.
execute_process(COMMAND ${Python_EXECUTABLE} -m nanobind --cmake_dir
                OUTPUT_VARIABLE nanobind_ROOT OUTPUT_STRIP_TRAILING_WHITESPACE)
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
