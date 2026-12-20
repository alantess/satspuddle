add_library(hash STATIC sha256.cpp)
target_link_libraries(hash PUBLIC core_options PRIVATE OpenSSL::Crypto)
