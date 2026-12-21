# The Python module, satspuddle.satspuddle_core. Its file name ends with the Python it was built
# for (satspuddle_core.cpython-314-x86_64-linux-gnu.so), so no other Python loads it.
nanobind_add_module(satspuddle_core bindings.cpp)
target_link_libraries(satspuddle_core PRIVATE arrow block hash pipeline)

# Keep OpenSSL's symbols private, so they can't mix with the OpenSSL inside Python.
target_link_options(satspuddle_core PRIVATE -Wl,--exclude-libs,ALL)

# pip and uv (through scikit-build-core) put it next to the package's Python files.
install(TARGETS satspuddle_core LIBRARY DESTINATION satspuddle)
