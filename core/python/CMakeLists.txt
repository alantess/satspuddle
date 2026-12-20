# The Python module, written straight into the btc package. Its file name ends with the Python
# it was built for (satspuddle_core.cpython-314-x86_64-linux-gnu.so), so no other Python loads it.
nanobind_add_module(satspuddle_core bindings.cpp)
target_link_libraries(satspuddle_core PRIVATE arrow block hash pipeline)

# Keep OpenSSL's symbols private, so they can't mix with the OpenSSL inside Python.
target_link_options(satspuddle_core PRIVATE -Wl,--exclude-libs,ALL)

set_target_properties(satspuddle_core PROPERTIES
  LIBRARY_OUTPUT_DIRECTORY ${PROJECT_SOURCE_DIR}/../src/btc)
