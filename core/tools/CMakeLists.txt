# Built only when asked for by name: cmake --build build --target <name>

# Loads blocks without Python: for timings, sanitizer runs and damaged files.
add_executable(check EXCLUDE_FROM_ALL check.cpp)
target_link_libraries(check PRIVATE pipeline)

# Used by benchmarks/block_speed_chart.py.
add_executable(core_stages EXCLUDE_FROM_ALL ${PROJECT_SOURCE_DIR}/../benchmarks/core_stages.cpp)
target_link_libraries(core_stages PRIVATE arrow index)
