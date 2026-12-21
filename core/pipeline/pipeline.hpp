// Loads blocks on several threads and hands them over in batches, in height
// order.
#pragma once
#include "arrow/columns.hpp"
#include "block/block.hpp"
#include "index/block_index.hpp"
#include <atomic>
#include <condition_variable>
#include <cstddef>
#include <cstdint>
#include <exception>
#include <expected>
#include <filesystem>
#include <mutex>
#include <optional>
#include <span>
#include <thread>
#include <vector>

namespace satspuddle {

class BlockPipeline {
public:
  // Builds the index, then starts the threads. `heights` must be increasing,
  // and may have gaps.
  BlockPipeline(std::filesystem::path blocks_dir, std::span<const int> heights,
                unsigned threads, int min_depth, const Poll &poll);
  ~BlockPipeline();
  BlockPipeline(const BlockPipeline &) = delete;
  BlockPipeline &operator=(const BlockPipeline &) = delete;

  // Waits for the next batch; empty when there are no more, or after close.
  // Throws what a thread threw, such as a failed read, once the batches before
  // it are handed over.
  std::optional<Batch> next(const Poll &poll);

  // Stops the threads and waits for them. Calling it again does nothing.
  void close() noexcept;

private:
  // A batch, or the exception that building it ended with.
  using Outcome = std::expected<Batch, std::exception_ptr>;

  void work();
  Batch build(const std::vector<int> &heights, Block &block,
              std::vector<std::uint8_t> &buffer) const;

  const BlockIndex index_;
  std::vector<std::vector<int>> batches_; // the heights of each batch
  const std::size_t window_; // how many batches the threads may be ahead

  std::mutex mutex_;           // guards everything below
  std::size_t next_claim_ = 0; // the next batch for a thread to build
  std::size_t next_yield_ = 0; // the next batch to hand over
  std::vector<std::optional<Outcome>> finished_; // one slot per batch
  std::atomic<bool> stopped_ = false; // set under the mutex, read without it
  std::condition_variable can_claim_; // a thread may build another batch
  std::condition_variable ready_;     // a batch is finished
  std::vector<std::jthread> workers_;
};

} // namespace satspuddle
