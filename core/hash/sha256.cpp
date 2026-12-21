// SHA-256 implementation on top of OpenSSL, which uses the CPU's SHA
// instructions when it has them.

#include "hash/sha256.hpp"

// OpenSSL calls these functions deprecated and points to its EVP interface.
// That one costs more per call, and every transaction id and Merkle pair is two
// short hashes: with it, loading was about 6% slower.
#define OPENSSL_SUPPRESS_DEPRECATED
#include <openssl/sha.h>

#include <stdexcept>

namespace satspuddle {
namespace {

// OpenSSL returns 1 on success. Hashing only fails if OpenSSL itself is broken,
// never because of the data.
void check(int result) {
  if (result != 1)
    throw std::runtime_error("OpenSSL SHA-256 failed");
}

// One per thread: allocating a context costs more than a short hash.
Sha256 &thread_hasher() {
  thread_local Sha256 hasher;
  return hasher;
}

} // namespace

void Sha256::FreeContext::operator()(SHA256state_st *ctx) const noexcept {
  delete ctx;
}

Sha256::Sha256() : ctx_(new SHA256_CTX) { check(SHA256_Init(ctx_.get())); }

void Sha256::update(Bytes data) {
  check(SHA256_Update(ctx_.get(), data.data(), data.size()));
}

Hash256 Sha256::finish() {
  Hash256 hash;
  check(SHA256_Final(hash.data(), ctx_.get()));
  check(SHA256_Init(ctx_.get())); // start over
  return hash;
}

Hash256 Sha256::finish_double() {
  update(finish());
  return finish();
}

Hash256 sha256(Bytes data) {
  Sha256 &hasher = thread_hasher();
  hasher.update(data);
  return hasher.finish();
}

Hash256 double_sha256(Bytes data) {
  Sha256 &hasher = thread_hasher();
  hasher.update(data);
  return hasher.finish_double();
}

std::string to_hex(Bytes data) {
  constexpr char digits[] = "0123456789abcdef";
  std::string hex;
  hex.reserve(data.size() * 2);
  for (std::uint8_t byte : data) {
    hex += digits[byte >> 4];
    hex += digits[byte & 0x0f];
  }
  return hex;
}

} // namespace satspuddle
