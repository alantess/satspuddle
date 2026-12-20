add_library(index STATIC block_index.cpp)
target_link_libraries(index PUBLIC block hash Threads::Threads)
