add_library(arrow STATIC arrow.cpp columns.cpp)
target_link_libraries(arrow PUBLIC block hash)
