// SHA-256 implementation on top of OpenSSL, which uses the CPU's SHA
// instructions when it has them.

#include "hash/sha256.hpp"

#include <openssl/evp.h>

#include <stdexcept>

namespace btc {
namespace {

// OpenSSL returns 1 on success. Hashing only fails if OpenSSL itself is broken
// or out of memory, never because of the data.
void check(int result) {
  if (result != 1)
    throw std::runtime_error("OpenSSL SHA-256 failed");
}

// One per thread: creating an OpenSSL context costs more than a short hash.
Sha256 &thread_hasher() {
  thread_local Sha256 hasher;
  return hasher;
}

} // namespace

void Sha256::FreeContext::operator()(evp_md_ctx_st *ctx) const noexcept {
  EVP_MD_CTX_free(ctx);
}

Sha256::Sha256() : ctx_(EVP_MD_CTX_new()) {
  check(ctx_ != nullptr);
  check(EVP_DigestInit_ex(ctx_.get(), EVP_sha256(), nullptr));
}

void Sha256::update(Bytes data) {
  check(EVP_DigestUpdate(ctx_.get(), data.data(), data.size()));
}

Hash256 Sha256::finish() {
  Hash256 hash;
  check(EVP_DigestFinal_ex(ctx_.get(), hash.data(), nullptr));
  check(EVP_DigestInit_ex(ctx_.get(), nullptr, nullptr)); // start over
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

} // namespace btc
