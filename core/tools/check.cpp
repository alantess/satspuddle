// Loads blocks through the pipeline without Python and prints what it got and
// how fast: for timings, for runs under a sanitizer, and to see what damaged
// files give.
//   check BLOCKS_DIR FIRST_HEIGHT COUNT [THREADS] [MIN_DEPTH]
// Exits with 1 if a block was refused or the run failed.
//
// From the repository root (the first command only once):
//   uv run cmake -S core -B build/dev -G Ninja
//   uv run cmake --build build/dev --target check
//   build/dev/tools/check ~/.bitcoin/blocks 840000 1000
// With a sanitizer (address,undefined or thread), in a build folder of its own;
// the first command is one line:
//   uv run cmake -S core -B build/sanitizer -G Ninja
//     -DCMAKE_CXX_FLAGS="-g -fsanitize=address,undefined"
//   uv run cmake --build build/sanitizer --target check
#include "arrow/arrow.hpp"
#include "arrow/columns.hpp"
#include "pipeline/pipeline.hpp"

#include <algorithm>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <exception>
#include <filesystem>
#include <iterator>
#include <numeric>
#include <optional>
#include <print>
#include <ranges>
#include <stdexcept>
#include <string>
#include <string_view>
#include <thread>
#include <vector>

namespace {

constexpr unsigned kDefaultMaxThreads = 16; // as in the Python module
constexpr std::size_t kShownRefusals = 20;

using Clock = std::chrono::steady_clock;

double seconds_since(Clock::time_point start) {
  return std::chrono::duration<double>(Clock::now() - start).count();
}

// Adds up one Int64 column. It reads the table the way Polars does, through
// the exported Arrow structs, so that path runs here too.
std::int64_t sum_column(const satspuddle::ArrowTable &table,
                        std::string_view name) {
  ArrowSchema schema;
  ArrowArray array;
  table.export_to(schema, array);
  std::int64_t sum = 0;
  for (std::int64_t i = 0; i < schema.n_children; ++i) {
    if (name != schema.children[i]->name)
      continue;
    const ArrowArray &column = *array.children[i];
    const auto *values = static_cast<const std::int64_t *>(column.buffers[1]);
    sum = std::accumulate(values, values + column.length, std::int64_t{0});
  }
  array.release(&array);
  schema.release(&schema);
  return sum;
}

int usage() {
  std::println(stderr, "usage: check BLOCKS_DIR FIRST_HEIGHT COUNT [THREADS] "
                       "[MIN_DEPTH]");
  return 2;
}

} // namespace

int main(int argc, char **argv) try {
  if (argc < 4 || argc > 6)
    return usage();
  const std::filesystem::path dir = argv[1];
  int first = 0, count = 0, min_depth = 6;
  unsigned threads =
      std::clamp(std::thread::hardware_concurrency(), 1u, kDefaultMaxThreads);
  try {
    first = std::stoi(argv[2]);
    count = std::stoi(argv[3]);
    if (argc > 4)
      threads = static_cast<unsigned>(std::stoul(argv[4]));
    if (argc > 5)
      min_depth = std::stoi(argv[5]);
  } catch (const std::logic_error &) { // not a number
    return usage();
  }

  std::vector<int> heights(static_cast<std::size_t>(std::max(count, 0)));
  std::iota(heights.begin(), heights.end(), first);

  auto start = Clock::now();
  satspuddle::BlockPipeline pipeline(dir, heights, threads, min_depth, nullptr);
  const double index_seconds = seconds_since(start);

  start = Clock::now();
  std::int64_t blocks = 0, bytes = 0, fee_rows = 0, fees = 0, block_fees = 0;
  std::vector<satspuddle::RefusedHeight> refused;
  while (std::optional<satspuddle::Batch> batch = pipeline.next(nullptr)) {
    blocks += batch->blocks.rows();
    bytes += sum_column(batch->blocks, "size");
    fee_rows += batch->tx_fees.rows();
    fees += sum_column(batch->tx_fees, "fee");
    block_fees += sum_column(batch->block_fees, "total_fee");
    std::ranges::move(batch->refused, std::back_inserter(refused));
  }
  const double load_seconds = std::max(seconds_since(start), 1e-9);

  std::println("find blocks  {:.3f} s", index_seconds);
  std::println("load         {:.3f} s with {} threads: {:.0f} blocks/s, "
               "{:.0f} MB/s",
               load_seconds, threads,
               static_cast<double>(blocks) / load_seconds,
               static_cast<double>(bytes) / 1e6 / load_seconds);
  std::println("loaded       {} blocks, {} MB, {} fee rows, {} sat of fees",
               blocks, bytes / 1'000'000, fee_rows, fees);
  std::println("refused      {}", refused.size());
  for (const satspuddle::RefusedHeight &entry :
       refused | std::views::take(kShownRefusals))
    std::println("  {}", entry.reason);
  if (refused.size() > kShownRefusals)
    std::println("  ... and {} more", refused.size() - kShownRefusals);

  if (fees != block_fees) {
    std::println(stderr, "check: tx_fees adds up to {} sat, block_fees to {}",
                 fees, block_fees);
    return 1;
  }
  return refused.empty() ? 0 : 1;
} catch (const std::exception &error) {
  std::println(stderr, "check: {}", error.what());
  return 1;
}
