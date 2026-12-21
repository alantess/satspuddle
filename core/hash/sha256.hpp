// SHA-256 hashing: the Hash256 type, the streaming Sha256 class and
// double_sha256.

#pragma once

#include <array>
#include <cstdint>
#include <memory>
#include <span>
#include <string>

struct SHA256state_st; // OpenSSL's SHA256_CTX

namespace satspuddle {

using Bytes = std::span<const std::uint8_t>;
using Hash256 = std::array<std::uint8_t, 32>; // raw bytes, in hashing order

// Hashes data given in pieces. Ready for new data after each finish.
class Sha256 {
public:
  Sha256();
  void update(Bytes data);
  Hash256 finish();
  Hash256 finish_double(); // sha256(sha256(data))

private:
  struct FreeContext {
    void operator()(SHA256state_st *ctx) const noexcept;
  };
  std::unique_ptr<SHA256state_st, FreeContext> ctx_;
};

Hash256 sha256(Bytes data);
Hash256 double_sha256(Bytes data);

// Lowercase hex in the order given; txids and block hashes are shown reversed.
std::string to_hex(Bytes data);

} // namespace satspuddle
