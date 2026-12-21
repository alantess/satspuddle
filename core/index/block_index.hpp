// Scans the block files, links headers into the main chain, and matches blocks
// to their undo data.
//
#pragma once
#include "block/block.hpp"
#include "hash/sha256.hpp"
#include <array>
#include <cstdint>
#include <filesystem>
#include <functional>
#include <map>
#include <span>
#include <string>
#include <vector>

namespace satspuddle {
using XorKey = std::array<std::uint8_t, 8>;
using Poll = std::function<void()>; // calls about every 100 ms while waiting

struct Record {
  std::uint32_t offset, size, tx_count;
};

struct BlockLocation {
  Hash256 hash;
  Record record;
  std::uint32_t file;      // Reference the *.dat
  std::uint32_t undo_rank; // where to start looking for its undo record
  bool has_twin;           // a stale block
};

// One place where a block is stored.
struct BlockCopy {
  std::uint32_t file;
  Record record;
};

// Handles the bytes -> Open , reads and step from record to record
class BlockFile {
public:
  enum class Kind { block, undo };
  using Accept = std::function<bool(const Record &record, Bytes start)>;

  BlockFile(const std::filesystem::path &dir, Kind kind, std::uint32_t num,
            XorKey key);
  ~BlockFile();
  BlockFile(const BlockFile &) = delete;
  BlockFile &operator=(const BlockFile &) = delete;

  void read(std::uint64_t offset, std::span<std::uint8_t> out) const;
  void scan(const Accept &accept) const;

private:
  std::string name_;
  Kind kind_;
  XorKey key_;
  int fd_ = -1;
  std::uint64_t size_ = 0;
};

class BlockIndex {
public:
  BlockIndex(std::filesystem::path blocks_dir, std::span<const int> heights,
             int min_depth, unsigned threads, const Poll &poll);
  int best_height() const noexcept;
  const BlockLocation &at(int height) const;
  // Reads, checks, and parses a block and fill in its fees
  void load(int height, Block &out, std::vector<std::uint8_t> &buffer) const;

private:
  std::filesystem::path blocks_dir_;
  XorKey key_{};
  std::vector<BlockLocation> chain_;
  // For the few blocks that are stored more than once: every copy, by height.
  std::map<int, std::vector<BlockCopy>> copies_;
  std::map<std::uint32_t, std::vector<Record>> undo_records_;
};

} // namespace satspuddle
