// Appends blocks to the table columns and turns them into Arrow tables.
#include "arrow/columns.hpp"

#include <memory>
#include <ranges>
#include <utility>

namespace satspuddle {
namespace {

ArrowColumn column(const char *name, const Int64Column &values) {
  return {.name = name,
          .format = "l",
          .length = static_cast<std::int64_t>(values.size()),
          .buffers = {nullptr, values.data()},
          .children = {}};
}

ArrowColumn column(const char *name, const std::vector<double> &values) {
  return {.name = name,
          .format = "g",
          .length = static_cast<std::int64_t>(values.size()),
          .buffers = {nullptr, values.data()},
          .children = {}};
}

ArrowColumn column(const char *name, const HexColumn &values) {
  return {.name = name,
          .format = "U",
          .length = static_cast<std::int64_t>(values.offsets.size()) - 1,
          .buffers = {nullptr, values.offsets.data(), values.chars.data()},
          .children = {}};
}

ArrowColumn list_column(const char *name, const Int64Column &offsets,
                        const Int64Column &values) {
  return {.name = name,
          .format = "+L",
          .length = static_cast<std::int64_t>(offsets.size()) - 1,
          .buffers = {nullptr, offsets.data()},
          .children = {column("item", values)}};
}

// Each table moves its columns to the heap first, so that their addresses stay
// the same for as long as anyone uses the table.

ArrowTable to_table(BlockColumns &&columns) {
  const auto c = std::make_shared<const BlockColumns>(std::move(columns));
  return {c,
          static_cast<std::int64_t>(c->height.size()),
          {column("height", c->height), column("hash", c->hash),
           column("prev_hash", c->prev_hash),
           column("merkle_root", c->merkle_root), column("version", c->version),
           column("time", c->time), column("bits", c->bits),
           column("nonce", c->nonce), column("difficulty", c->difficulty),
           column("tx_count", c->tx_count), column("size", c->size),
           column("base_size", c->base_size), column("weight", c->weight)}};
}

ArrowTable to_table(TxFeeColumns &&columns) {
  const auto c = std::make_shared<const TxFeeColumns>(std::move(columns));
  return {c,
          static_cast<std::int64_t>(c->height.size()),
          {column("height", c->height), column("txid", c->txid),
           column("fee", c->fee), column("weight", c->weight)}};
}

ArrowTable to_table(BlockFeeColumns &&columns) {
  const auto c = std::make_shared<const BlockFeeColumns>(std::move(columns));
  return {c,
          static_cast<std::int64_t>(c->height.size()),
          {column("height", c->height), column("tx_count", c->tx_count),
           column("subsidy", c->subsidy), column("total_fee", c->total_fee),
           column("total_weight", c->total_weight),
           column("min_feerate", c->min_feerate),
           column("max_feerate", c->max_feerate),
           column("avg_feerate", c->avg_feerate),
           list_column("feerate_percentiles", c->percentile_offsets,
                       c->feerate_percentiles)}};
}

} // namespace

void HexColumn::push(const Hash256 &hash) {
  constexpr char digits[] = "0123456789abcdef";
  // Makes room for all 64 characters at once and writes them in place. Adding
  // them one at a time checks the string's capacity for each.
  const std::size_t start = chars.size();
  chars.resize(start + 2 * hash.size());
  char *out = chars.data() + start;
  for (const std::uint8_t byte : hash | std::views::reverse) {
    *out++ = digits[byte >> 4];
    *out++ = digits[byte & 0x0f];
  }
  offsets.push_back(static_cast<std::int64_t>(chars.size()));
}

BatchBuilder::BatchBuilder(std::size_t tx_rows) {
  tx_fees_.height.reserve(tx_rows);
  tx_fees_.txid.chars.reserve(tx_rows * 64);
  tx_fees_.txid.offsets.reserve(tx_rows + 1);
  tx_fees_.fee.reserve(tx_rows);
  tx_fees_.weight.reserve(tx_rows);
}

void BatchBuilder::add(int height, const Block &block) {
  const BlockFeeStats stats = block_fee_stats(height, block);
  const double difficulty = block.header.difficulty();
  const auto tx_count = static_cast<std::int64_t>(block.transactions.size());

  blocks_.height.push_back(height);
  blocks_.hash.push(block.hash);
  blocks_.prev_hash.push(block.header.prev_hash);
  blocks_.merkle_root.push(block.header.merkle_root);
  blocks_.version.push_back(block.header.version);
  blocks_.time.push_back(block.header.time);
  blocks_.bits.push_back(block.header.bits);
  blocks_.nonce.push_back(block.header.nonce);
  blocks_.difficulty.push_back(difficulty);
  blocks_.tx_count.push_back(tx_count);
  blocks_.size.push_back(block.size);
  blocks_.base_size.push_back(block.base_size);
  blocks_.weight.push_back(std::int64_t{block.base_size} * 3 + block.size);

  for (const Transaction &tx : block.transactions | std::views::drop(1)) {
    tx_fees_.height.push_back(height);
    tx_fees_.txid.push(tx.txid);
    tx_fees_.fee.push_back(tx.fee);
    tx_fees_.weight.push_back(tx.weight);
  }

  block_fees_.height.push_back(height);
  block_fees_.tx_count.push_back(tx_count);
  block_fees_.subsidy.push_back(stats.subsidy);
  block_fees_.total_fee.push_back(stats.total_fee);
  block_fees_.total_weight.push_back(stats.total_weight);
  block_fees_.min_feerate.push_back(stats.min_feerate);
  block_fees_.max_feerate.push_back(stats.max_feerate);
  block_fees_.avg_feerate.push_back(stats.avg_feerate);
  for (const std::int64_t rate : stats.feerate_percentiles)
    block_fees_.feerate_percentiles.push_back(rate);
  block_fees_.percentile_offsets.push_back(
      static_cast<std::int64_t>(block_fees_.feerate_percentiles.size()));
}

void BatchBuilder::refuse(int height, std::string reason) {
  refused_.push_back({.height = height, .reason = std::move(reason)});
}

Batch BatchBuilder::finish() && {
  return {.blocks = to_table(std::move(blocks_)),
          .tx_fees = to_table(std::move(tx_fees_)),
          .block_fees = to_table(std::move(block_fees_)),
          .refused = std::move(refused_)};
}

} // namespace satspuddle
