add_library(pipeline STATIC pipeline.cpp)
target_link_libraries(pipeline PUBLIC arrow block index Threads::Threads)
