// Times the C++ core's reading and table building on their own: the pipeline
// does both at once, so they can't be timed from Python.
// block_speed_chart.py compiles and runs this:
//   core_stages BLOCKS_DIR FIRST_HEIGHT COUNT THREADS
// It prints "read SECONDS BYTES" and "write SECONDS ROWS".
#include "arrow/columns.hpp"
#include "index/block_index.hpp"

#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <cstdio>
#include <exception>
#include <filesystem>
#include <fstream>
#include <functional>
#include <numeric>
#include <optional>
#include <string>
#include <thread>
#include <utility>
#include <vector>

namespace {

constexpr int kBatchBlocks = 16; // about what the pipeline puts in a batch

// Runs work(0) to work(count - 1) on the threads; returns the seconds it took.
double timed(int count, int threads, const std::function<void(int)> &work) {
  std::atomic<int> next = 0;
  const auto start = std::chrono::steady_clock::now();
  {
    std::vector<std::jthread> workers;
    for (int i = 0; i < threads; ++i)
      workers.emplace_back([&] {
        for (int item = next++; item < count; item = next++)
          work(item);
      });
  }
  const std::chrono::duration<double> seconds =
      std::chrono::steady_clock::now() - start;
  return seconds.count();
}

} // namespace

int main(int argc, char **argv) try {
  if (argc != 5) {
    std::fputs("usage: core_stages BLOCKS_DIR FIRST_HEIGHT COUNT THREADS\n",
               stderr);
    return 2;
  }
  const std::filesystem::path dir = argv[1];
  const int first = std::stoi(argv[2]);
  const int count = std::stoi(argv[3]);
  const int threads = std::stoi(argv[4]);

  satspuddle::XorKey key{}; // stays zero if there is no xor.dat
  std::ifstream(dir / "xor.dat", std::ios::binary)
      .read(reinterpret_cast<char *>(key.data()), key.size());
  std::vector<int> heights(count);
  std::iota(heights.begin(), heights.end(), first);
  const int all_threads = std::max(1u, std::thread::hardware_concurrency());
  const satspuddle::BlockIndex index(dir, heights, 6, all_threads, nullptr);

  // Read: raw blocks from the files into memory, decrypted.
  std::atomic<std::uint64_t> bytes = 0;
  const double read_seconds = timed(count, threads, [&](int i) {
    thread_local std::vector<std::uint8_t> buffer;
    const satspuddle::BlockLocation &block = index.at(heights[i]);
    buffer.resize(block.record.size);
    satspuddle::BlockFile(dir, satspuddle::BlockFile::Kind::block, block.file,
                          key)
        .read(block.record.offset, buffer);
    bytes += buffer.size();
  });
  std::printf("read %.6f %llu\n", read_seconds,
              static_cast<unsigned long long>(bytes));

  // Write: parsed blocks into tables.
  std::vector<satspuddle::Block> blocks(count);
  timed(count, all_threads, [&](int i) {
    thread_local std::vector<std::uint8_t> buffer;
    index.load(heights[i], blocks[i], buffer);
  });
  std::vector<std::optional<satspuddle::Batch>> batches(
      (count + kBatchBlocks - 1) / kBatchBlocks);
  const double write_seconds =
      timed(static_cast<int>(batches.size()), threads, [&](int i) {
        const int begin = i * kBatchBlocks;
        const int end = std::min(begin + kBatchBlocks, count);
        std::size_t rows = 0;
        for (int b = begin; b < end; ++b)
          rows += blocks[b].transactions.size();
        satspuddle::BatchBuilder builder(rows);
        for (int b = begin; b < end; ++b)
          builder.add(heights[b], blocks[b]);
        batches[i] = std::move(builder).finish();
      });
  long long rows = 0;
  for (const std::optional<satspuddle::Batch> &batch : batches)
    rows += batch->tx_fees.rows();
  std::printf("write %.6f %lld\n", write_seconds, rows);
} catch (const std::exception &error) {
  std::fprintf(stderr, "core_stages: %s\n", error.what());
  return 1;
}
