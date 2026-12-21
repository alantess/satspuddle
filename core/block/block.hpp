// Block types and parsing: ByteReader, BlockHeader, Transaction, Block and the
// fee statistics.
#pragma once
#include "hash/sha256.hpp"
#include <array>
#include <bit>
#include <concepts>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <span>
#include <stdexcept>
#include <vector>

namespace satspuddle {
constexpr auto kHeaderSize = 80;
struct DataError : std::invalid_argument {
  using std::invalid_argument::invalid_argument;
};

class ByteReader {
public:
  explicit ByteReader(Bytes data) noexcept;
  Bytes take(std::uint64_t size, const char *what);
  template <std::integral T> T read_le(const char *what);
  std::uint64_t compact_size(const char *what);
  std::uint64_t varint(const char *what);
  std::size_t position() const noexcept;
  bool empty() const noexcept;

private:
  Bytes data_;
  std::size_t position_ = 0;
};

// Templates must be defined in the header: each file that uses one compiles it.
template <std::integral T> T ByteReader::read_le(const char *what) {
  static_assert(std::endian::native == std::endian::little);
  T value;
  std::memcpy(&value, take(sizeof value, what).data(), sizeof value);
  return value;
}

// Data Types
struct BlockHeader {
  std::int32_t version;
  Hash256 prev_hash, merkle_root;
  std::uint32_t time, bits, nonce;
  double difficulty() const;
  bool meet_target(const Hash256 &hash) const;
};

struct Transaction {
  Hash256 txid;
  std::int64_t output_value, fee;
  std::uint32_t weight, input_count;
};

struct Block {
  BlockHeader header;
  Hash256 hash;
  std::uint32_t size, base_size;
  std::vector<Transaction> transactions;
};

struct BlockFeeStats {
  std::int64_t subsidy, total_fee, total_weight;
  std::int64_t min_feerate, max_feerate, avg_feerate;
  std::array<std::int64_t, 5> feerate_percentiles;
};

BlockHeader
parse_header(std::span<const std::uint8_t, kHeaderSize> RAW) noexcept;
void parse_block(Bytes raw, Block &out);
void apply_undo(Bytes undo, Block &out);
std::uint64_t decompress_amount(std::uint64_t compressed) noexcept;
BlockFeeStats block_fee_stats(int height, const Block &block);

} // namespace satspuddle
