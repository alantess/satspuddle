// Collects blocks into the three tables that get stored: blocks, tx_fees and
// block_fees.
#pragma once
#include "arrow/arrow.hpp"
#include "block/block.hpp"
#include "hash/sha256.hpp"
#include <cstddef>
#include <cstdint>
#include <string>
#include <vector>

namespace satspuddle {

using Int64Column = std::vector<std::int64_t>;

// Text in Arrow's layout: all characters in one string, and row i is
// chars[offsets[i]] up to chars[offsets[i + 1]].
struct HexColumn {
  std::string chars;
  Int64Column offsets{0};

  void push(const Hash256 &hash); // as displayed: reversed
};

// The members below are the stored columns, in the stored order.

// One row per block.
struct BlockColumns {
  Int64Column height;
  HexColumn hash, prev_hash, merkle_root;
  Int64Column version, time, bits, nonce;
  std::vector<double> difficulty;
  Int64Column tx_count, size, base_size, weight;
};

// One row per transaction, without the coinbase.
struct TxFeeColumns {
  Int64Column height;
  HexColumn txid;
  Int64Column fee, weight;
};

// One row per block.
struct BlockFeeColumns {
  Int64Column height, tx_count, subsidy, total_fee, total_weight;
  Int64Column min_feerate, max_feerate, avg_feerate;
  Int64Column feerate_percentiles; // 5 per block, one block after another
  Int64Column percentile_offsets{0};
};

// A block that could not be loaded, and why.
struct RefusedHeight {
  int height;
  std::string reason;
};

// What one batch of heights gives: three tables, and the heights left out.
struct Batch {
  ArrowTable blocks, tx_fees, block_fees;
  std::vector<RefusedHeight> refused;
};

// Adds blocks one at a time, then turns them into a Batch.
class BatchBuilder {
public:
  // `tx_rows` only reserves memory for tx_fees; adding more rows is fine.
  explicit BatchBuilder(std::size_t tx_rows);

  void add(int height, const Block &block);
  void refuse(int height, std::string reason);

  // Moves the columns out, so the builder can't be used afterwards. Call it as
  // std::move(builder).finish().
  Batch finish() &&;

private:
  BlockColumns blocks_;
  TxFeeColumns tx_fees_;
  BlockFeeColumns block_fees_;
  std::vector<RefusedHeight> refused_;
};

} // namespace satspuddle
