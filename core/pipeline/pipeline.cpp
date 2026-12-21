// Runs the worker threads, keeps batches in order, and limits how far the
// threads get ahead of the reader.
#include "pipeline/pipeline.hpp"

#include <algorithm>
#include <chrono>
#include <functional>
#include <utility>

namespace satspuddle {
namespace {

constexpr unsigned kMaxThreads = 64;
constexpr std::size_t kWindowPerThread = 2;

// A batch is full at 32 MB of blocks. Early blocks are tiny, so their number is
// limited too.
constexpr std::size_t kBatchBytes = 32 << 20;
constexpr std::size_t kBatchBlocks = 2'000;

// Returns `heights`, so it can run before the index is built.
std::span<const int> check_arguments(std::span<const int> heights,
                                     unsigned threads, int min_depth) {
  if (threads < 1 || threads > kMaxThreads)
    throw DataError("threads must be 1 to 64");
  if (min_depth < 0)
    throw DataError("min_depth must be 0 or more");
  if (std::ranges::adjacent_find(heights, std::ranges::greater_equal{}) !=
      heights.end())
    throw DataError("heights must be increasing, without repeats");
  return heights;
}

std::vector<std::vector<int>> split(const BlockIndex &index,
                                    std::span<const int> heights) {
  std::vector<std::vector<int>> batches;
  std::size_t bytes = kBatchBytes; // full, so the first height starts a batch
  for (const int height : heights) {
    if (bytes >= kBatchBytes || batches.back().size() == kBatchBlocks) {
      batches.emplace_back();
      bytes = 0;
    }
    batches.back().push_back(height);
    bytes += index.at(height).record.size;
  }
  return batches;
}

} // namespace

BlockPipeline::BlockPipeline(std::filesystem::path blocks_dir,
                             std::span<const int> heights, unsigned threads,
                             int min_depth, const Poll &poll)
    : index_(std::move(blocks_dir),
             check_arguments(heights, threads, min_depth), min_depth, threads,
             poll),
      batches_(split(index_, heights)), window_(threads * kWindowPerThread),
      finished_(batches_.size()) {
  try {
    for (unsigned i = 0; i < threads; ++i)
      workers_.emplace_back([this] { work(); });
  } catch (...) {
    close(); // a thread failed to start: stop the others
    throw;
  }
}

BlockPipeline::~BlockPipeline() { close(); }

std::optional<Batch> BlockPipeline::next(const Poll &poll) {
  std::optional<Outcome> outcome;
  {
    std::unique_lock lock(mutex_);
    const auto done = [&] {
      return stopped_ || next_yield_ == batches_.size() ||
             finished_[next_yield_].has_value();
    };
    while (!ready_.wait_for(lock, std::chrono::milliseconds(100), done)) {
      // Never call poll with the mutex held: it waits for Python's lock, and
      // whoever has that may be waiting for this mutex.
      lock.unlock();
      if (poll)
        poll();
      lock.lock();
    }
    if (stopped_ || next_yield_ == batches_.size())
      return std::nullopt;
    outcome = std::exchange(finished_[next_yield_], std::nullopt);
    ++next_yield_;
  }
  can_claim_.notify_all();

  if (!outcome->has_value()) {
    close();
    std::rethrow_exception(outcome->error());
  }
  return std::move(**outcome);
}

void BlockPipeline::close() noexcept {
  std::vector<std::jthread> workers;
  {
    const std::scoped_lock lock(mutex_);
    stopped_ = true;
    finished_.clear();
    workers.swap(workers_);
  }
  can_claim_.notify_all();
  ready_.notify_all();
  // Destroying `workers` waits for the threads, now without the mutex: they
  // need it to finish.
}

// What each thread runs: claim a batch, build it, store it, repeat.
void BlockPipeline::work() {
  Block block;                      // both reused for every block, which saves
  std::vector<std::uint8_t> buffer; // allocating them again
  while (true) {
    std::size_t batch = 0;
    {
      std::unique_lock lock(mutex_);
      can_claim_.wait(lock, [&] {
        return stopped_ || next_claim_ == batches_.size() ||
               next_claim_ < next_yield_ + window_;
      });
      if (stopped_ || next_claim_ == batches_.size())
        return;
      batch = next_claim_++;
    }

    // An exception must not leave a thread, so next() throws it instead.
    Outcome outcome = [&]() -> Outcome {
      try {
        return build(batches_[batch], block, buffer);
      } catch (...) {
        return std::unexpected(std::current_exception());
      }
    }();

    {
      const std::scoped_lock lock(mutex_);
      if (stopped_)
        return; // finished_ is gone
      finished_[batch] = std::move(outcome);
    }
    ready_.notify_all();
  }
}

Batch BlockPipeline::build(const std::vector<int> &heights, Block &block,
                           std::vector<std::uint8_t> &buffer) const {
  std::size_t rows = 0;
  for (const int height : heights)
    rows += index_.at(height).record.tx_count - 1; // without the coinbase

  BatchBuilder builder(rows);
  for (const int height : heights) {
    if (stopped_)
      break; // nobody will read this batch
    try {
      index_.load(height, block, buffer);
      builder.add(height, block);
    } catch (const DataError &error) {
      builder.refuse(height, error.what()); // one bad block, so go on
    }
  }
  return std::move(builder).finish();
}

} // namespace satspuddle
