// Parses raw blocks, checks their Merkle root, and works out fees from the undo
// data.
#include "block/block.hpp"

#include <algorithm>
#include <cmath>
#include <format>
#include <limits>
#include <optional>
#include <ranges>
#include <utility>

namespace satspuddle {
namespace {

constexpr std::int64_t kCoin = 100'000'000;
constexpr std::int64_t kMaxMoney = 21'000'000 * kCoin;
constexpr std::int64_t kInitialSubsidy = 50 * kCoin;
constexpr int kHalvingInterval = 210'000;

constexpr std::size_t kMaxBlockSize = 4'000'000;
constexpr std::size_t kMinTxSize = 60;
constexpr std::uint32_t kWitnessScale = 4; // weight per non-witness byte

// Fractions of the total weight: 10th, 25th, 50th, 75th and 90th percentile.
constexpr std::array<std::pair<int, int>, 5> kPercentiles{
    {{1, 10}, {1, 4}, {1, 2}, {3, 4}, {9, 10}}};

Hash256 read_hash(ByteReader &reader, const char *what) {
  Hash256 hash;
  std::ranges::copy(reader.take(hash.size(), what), hash.begin());
  return hash;
}

// Adds value to total, keeping the sum within 0..21M BTC so it can't overflow.
// A negative value arrives here as a huge one and is rejected too.
void add_money(std::int64_t &total, std::uint64_t value, const char *what) {
  if (value > static_cast<std::uint64_t>(kMaxMoney - total))
    throw DataError(std::format("{} out of range", what));
  total += static_cast<std::int64_t>(value);
}

// A decoded `bits` field: target = mantissa * 256^(exponent - 3).
struct Target {
  std::uint32_t mantissa;
  int exponent; // at least 3
};

// Empty if bits encode a zero, negative or overflowing target (Core's
// SetCompact).
std::optional<Target> decode_bits(std::uint32_t bits) {
  Target target{.mantissa = bits & 0x007fffff,
                .exponent = static_cast<int>(bits >> 24)};
  if (target.exponent < 3) {
    target.mantissa >>= 8 * (3 - target.exponent);
    target.exponent = 3;
  }
  const bool negative = (bits & 0x00800000) != 0;
  const bool overflow = target.exponent > 34 ||
                        (target.mantissa > 0xff && target.exponent > 33) ||
                        (target.mantissa > 0xffff && target.exponent > 32);
  if (target.mantissa == 0 || negative || overflow)
    return std::nullopt;
  return target;
}

// Reads one input and returns whether it is a coinbase input (spends nothing).
bool skip_input(ByteReader &reader) {
  const Bytes txid = reader.take(32, "outpoint txid");
  const auto index = reader.read_le<std::uint32_t>("outpoint index");
  reader.take(reader.compact_size("input script size"), "input script");
  reader.take(4, "sequence");
  return index == std::numeric_limits<std::uint32_t>::max() &&
         std::ranges::all_of(txid, [](std::uint8_t byte) { return byte == 0; });
}

// Returns whether any input has a witness.
bool skip_witnesses(ByteReader &reader, std::uint32_t input_count) {
  bool found = false;
  for (std::uint32_t i = 0; i < input_count; ++i) {
    const std::uint64_t items = reader.compact_size("witness item count");
    found |= items > 0;
    for (std::uint64_t item = 0; item < items; ++item)
      reader.take(reader.compact_size("witness item size"), "witness item");
  }
  return found;
}

// Reads the transaction at the reader's position in `raw` into `tx`, and
// returns its size without witness data. Fills every field, since `tx` may hold
// an earlier block's values.
std::uint32_t parse_transaction(Bytes raw, ByteReader &reader, bool coinbase,
                                Sha256 &hasher, Transaction &tx) {
  const std::size_t start = reader.position();
  const Bytes version = reader.take(4, "version");

  // No transaction has 0 inputs, so a 0 here marks the SegWit format: a flag
  // byte and the real input count follow.
  std::size_t body_start = reader.position();
  std::uint64_t input_count = reader.compact_size("input count");
  const bool segwit = input_count == 0;
  if (segwit) {
    if (reader.read_le<std::uint8_t>("SegWit flag") != 1)
      throw DataError("unknown SegWit flag");
    body_start = reader.position();
    input_count = reader.compact_size("input count");
  }

  for (std::uint64_t i = 0; i < input_count; ++i)
    if (skip_input(reader) != coinbase)
      throw DataError(coinbase ? "first transaction is not a coinbase"
                               : "coinbase input outside the coinbase");
  if (coinbase && input_count != 1)
    throw DataError("the coinbase must have exactly one input");
  tx.input_count = static_cast<std::uint32_t>(input_count); // all were read

  tx.output_value = 0;
  const std::uint64_t output_count = reader.compact_size("output count");
  for (std::uint64_t i = 0; i < output_count; ++i) {
    add_money(tx.output_value, reader.read_le<std::uint64_t>("output value"),
              "output value");
    reader.take(reader.compact_size("output script size"), "output script");
  }
  const Bytes body = raw.subspan(body_start, reader.position() - body_start);

  if (segwit && !skip_witnesses(reader, tx.input_count))
    throw DataError("SegWit transaction without a witness");
  const Bytes locktime = reader.take(4, "locktime");

  // The txid leaves out the SegWit marker, flag and witnesses.
  hasher.update(version);
  hasher.update(body);
  hasher.update(locktime);
  tx.txid = hasher.finish_double();

  const auto size = static_cast<std::uint32_t>(reader.position() - start);
  const auto base_size = static_cast<std::uint32_t>(
      version.size() + body.size() + locktime.size());
  tx.weight = base_size * (kWitnessScale - 1) + size;
  tx.fee = 0; // known after apply_undo
  return base_size;
}

// Hashes pairs level by level until one hash is left; an odd last one pairs
// with itself.
Hash256 merkle_root(const std::vector<Transaction> &transactions,
                    Sha256 &hasher) {
  std::vector<Hash256> level;
  level.reserve(transactions.size());
  for (const Transaction &tx : transactions)
    level.push_back(tx.txid);

  while (level.size() > 1) {
    std::size_t parents = 0;
    for (std::size_t i = 0; i < level.size(); i += 2) {
      const bool paired = i + 1 < level.size();
      // Repeated hashes can give two different lists the same root
      // (CVE-2012-2459).
      if (paired && level[i] == level[i + 1])
        throw DataError("duplicate hashes in the Merkle tree");
      hasher.update(level[i]);
      hasher.update(level[paired ? i + 1 : i]);
      level[parents++] = hasher.finish_double();
    }
    level.resize(parents);
  }
  return level.front();
}

// Reads one spent output from undo data and returns its value.
std::uint64_t read_spent_value(ByteReader &reader) {
  const std::uint64_t height = reader.varint("spent height") >> 1;
  if (height > 0)
    reader.varint("spent version"); // unused, kept by Core for old files
  const std::uint64_t value = decompress_amount(reader.varint("spent amount"));

  // Types 0-5 are standard scripts stored as just their hash or public key;
  // above that, the number is the script's size + 6.
  const std::uint64_t type = reader.varint("spent script type");
  reader.take(type < 2 ? 20 : type < 6 ? 32 : type - 6, "spent script");
  return value;
}

std::int64_t block_subsidy(int height) {
  if (height < 0)
    throw DataError(std::format("negative height {}", height));
  const int halvings = height / kHalvingInterval;
  return halvings < 64 ? kInitialSubsidy >> halvings : 0;
}

} // namespace

// ByteReader

ByteReader::ByteReader(Bytes data) noexcept : data_(data) {}

// The only place that advances, so the only bounds check needed.
Bytes ByteReader::take(std::uint64_t size, const char *what) {
  if (size > data_.size() - position_)
    throw DataError(std::format("{} truncated", what));
  const Bytes taken = data_.subspan(position_, size);
  position_ += size;
  return taken;
}

std::uint64_t ByteReader::compact_size(const char *what) {
  const auto prefix = read_le<std::uint8_t>(what);
  std::uint64_t value = prefix;
  std::uint64_t minimum = 0; // smaller values have a shorter encoding
  if (prefix == 0xfd) {
    value = read_le<std::uint16_t>(what);
    minimum = 0xfd;
  } else if (prefix == 0xfe) {
    value = read_le<std::uint32_t>(what);
    minimum = 0x1'0000;
  } else if (prefix == 0xff) {
    value = read_le<std::uint64_t>(what);
    minimum = 0x1'0000'0000;
  }
  if (value < minimum)
    throw DataError(std::format("{} is not canonical", what));
  return value;
}

// 7 bits per byte, high bits first; the top bit means another byte follows.
// Each continuation adds 1, so every number has exactly one encoding.
std::uint64_t ByteReader::varint(const char *what) {
  constexpr auto max = std::numeric_limits<std::uint64_t>::max();
  std::uint64_t value = 0;
  while (true) {
    const auto byte = read_le<std::uint8_t>(what);
    if (value > max >> 7)
      throw DataError(std::format("{} overflows 64 bits", what));
    value = value << 7 | (byte & 0x7f);
    if ((byte & 0x80) == 0)
      return value;
    if (value == max)
      throw DataError(std::format("{} overflows 64 bits", what));
    ++value;
  }
}

std::size_t ByteReader::position() const noexcept { return position_; }

bool ByteReader::empty() const noexcept { return position_ == data_.size(); }

// BlockHeader

// How many times harder than difficulty 1, whose target is 65535 * 256^26.
double BlockHeader::difficulty() const {
  const std::optional<Target> target = decode_bits(bits);
  if (!target)
    throw DataError(std::format("bits {:#010x} are not a valid target", bits));
  return std::ldexp(65535.0 / target->mantissa, 8 * (29 - target->exponent));
}

bool BlockHeader::meet_target(const Hash256 &hash) const {
  const std::optional<Target> target = decode_bits(bits);
  if (!target)
    return false;

  // The target as a 256-bit little-endian number, like the hash.
  Hash256 limit{};
  for (int i = 0; i < 3; ++i) {
    const auto byte = static_cast<std::uint8_t>(target->mantissa >> (8 * i));
    if (byte != 0) // decode_bits made sure these fit in 32 bytes
      limit[static_cast<std::size_t>(target->exponent - 3 + i)] = byte;
  }
  // Compare from the most significant byte down: hash <= limit.
  return !std::ranges::lexicographical_compare(limit | std::views::reverse,
                                               hash | std::views::reverse);
}

// Parsing

BlockHeader
parse_header(std::span<const std::uint8_t, kHeaderSize> raw) noexcept {
  ByteReader reader(raw); // always 80 bytes, so no read can fail
  return {.version = reader.read_le<std::int32_t>("version"),
          .prev_hash = read_hash(reader, "previous hash"),
          .merkle_root = read_hash(reader, "Merkle root"),
          .time = reader.read_le<std::uint32_t>("time"),
          .bits = reader.read_le<std::uint32_t>("bits"),
          .nonce = reader.read_le<std::uint32_t>("nonce")};
}

// `out` may hold an earlier block: its memory is reused, its values replaced.
// After a DataError its contents are meaningless.
void parse_block(Bytes raw, Block &out) {
  if (raw.size() > kMaxBlockSize)
    throw DataError(std::format("block of {} bytes is too big", raw.size()));

  ByteReader reader(raw);
  const Bytes header = reader.take(kHeaderSize, "block header");
  out.header = parse_header(header.first<kHeaderSize>());
  out.hash = double_sha256(header);

  // Checked before resize, so a bad count can't ask for a huge allocation.
  const std::uint64_t tx_count = reader.compact_size("transaction count");
  if (tx_count == 0 || tx_count > raw.size() / kMinTxSize)
    throw DataError(std::format("bad transaction count {}", tx_count));
  out.transactions.resize(tx_count);

  Sha256 hasher;
  out.size = static_cast<std::uint32_t>(raw.size());
  out.base_size = static_cast<std::uint32_t>(reader.position());
  bool coinbase = true; // only the first
  for (Transaction &tx : out.transactions) {
    out.base_size += parse_transaction(raw, reader, coinbase, hasher, tx);
    coinbase = false;
  }
  if (!reader.empty())
    throw DataError("extra bytes after the block");
  if (merkle_root(out.transactions, hasher) != out.header.merkle_root)
    throw DataError("transactions do not match the Merkle root");
}

// Fees

// `undo` is the record without its checksum, which the caller verifies. It
// lists what each input spent, for every transaction but the coinbase.
void apply_undo(Bytes undo, Block &out) {
  ByteReader reader(undo);
  if (reader.compact_size("undo transaction count") + 1 !=
      out.transactions.size())
    throw DataError("undo data is for another number of transactions");

  std::int64_t total_fee = 0;
  for (Transaction &tx : out.transactions | std::views::drop(1)) {
    if (reader.compact_size("undo input count") != tx.input_count)
      throw DataError("undo data is for another number of inputs");
    std::int64_t input_value = 0;
    for (std::uint32_t i = 0; i < tx.input_count; ++i)
      add_money(input_value, read_spent_value(reader), "spent value");
    if (input_value < tx.output_value)
      throw DataError("transaction pays out more than it spends");
    tx.fee = input_value - tx.output_value;
    add_money(total_fee, static_cast<std::uint64_t>(tx.fee), "total fee");
  }
  if (!reader.empty())
    throw DataError("extra bytes after the undo data");
}

// Core drops an amount's trailing zeros and stores how many there were.
std::uint64_t decompress_amount(std::uint64_t compressed) noexcept {
  if (compressed == 0)
    return 0;
  --compressed;
  std::uint64_t zeros = compressed % 10;
  compressed /= 10;

  std::uint64_t amount = 0;
  if (zeros < 9) {
    const std::uint64_t last_digit = compressed % 9 + 1; // never 0
    amount = compressed / 9 * 10 + last_digit;
  } else {
    amount = compressed + 1;
  }
  for (; zeros > 0; --zeros)
    amount *= 10;
  return amount;
}

// Like Core's getblockstats: whole sat/vB, and the coinbase is left out.
// Everything but the subsidy is 0 if there is no other transaction.
BlockFeeStats block_fee_stats(int height, const Block &block) {
  BlockFeeStats stats{};
  stats.subsidy = block_subsidy(height);

  std::vector<std::pair<std::int64_t, std::int64_t>> rates; // feerate, weight
  rates.reserve(block.transactions.size());
  for (const Transaction &tx : block.transactions | std::views::drop(1)) {
    rates.emplace_back(tx.fee * kWitnessScale / tx.weight, tx.weight);
    stats.total_fee += tx.fee;
    stats.total_weight += tx.weight;
  }
  if (rates.empty())
    return stats;

  std::ranges::sort(rates);
  stats.min_feerate = rates.front().first;
  stats.max_feerate = rates.back().first;
  stats.avg_feerate = stats.total_fee * kWitnessScale / stats.total_weight;

  // Percentile n/d is the first rate where the weight so far reaches n/d of the
  // total.
  std::size_t next = 0;
  std::int64_t weight_so_far = 0;
  for (const auto &[rate, weight] : rates) {
    weight_so_far += weight;
    while (next < kPercentiles.size() &&
           weight_so_far * kPercentiles[next].second >=
               stats.total_weight * kPercentiles[next].first)
      stats.feerate_percentiles[next++] = rate;
  }
  return stats;
}

} // namespace satspuddle
