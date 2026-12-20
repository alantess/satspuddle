#include "index/block_index.hpp"
#include <algorithm>
#include <atomic>
#include <cerrno>
#include <chrono>
#include <condition_variable>
#include <cstring>
#include <exception>
#include <fcntl.h>
#include <format>
#include <fstream>
#include <mutex>
#include <optional>
#include <system_error>
#include <thread>
#include <unistd.h>
#include <unordered_map>
#include <utility>

namespace btc {
namespace {

namespace fs = std::filesystem;

constexpr std::array<std::uint8_t, 4> kMagic{0xf9, 0xbe, 0xb4, 0xd9}; // mainnet
constexpr std::size_t kPrefixSize = 8;    // magic, then the record's size
constexpr std::size_t kChecksumSize = 32; // after each undo record
constexpr std::size_t kMaxCountSize = 9;  // the longest CompactSize
constexpr std::uint32_t kMaxBlockSize = 4'000'000;
constexpr std::uint32_t kMinTxSize = 60;
constexpr std::size_t kSearchSize = 1 << 20;

std::string file_name(BlockFile::Kind kind, std::uint32_t num) {
  return std::format("{}{:05}.dat",
                     kind == BlockFile::Kind::block ? "blk" : "rev", num);
}

std::uint64_t find_magic(const BlockFile &file, std::uint64_t offset,
                         std::uint64_t end) {
  std::vector<std::uint8_t> buffer(kSearchSize);
  while (offset + kMagic.size() <= end) {
    const auto size = std::min<std::uint64_t>(buffer.size(), end - offset);
    const auto part = std::span(buffer).first(size);
    file.read(offset, part);
    const auto found = std::ranges::search(part, kMagic);
    if (!found.empty())
      return offset + static_cast<std::uint64_t>(found.begin() - part.begin());
    offset += size - (kMagic.size() - 1);
  }
  return end;
}

std::optional<std::uint32_t> read_tx_count(BlockFile::Kind kind, Bytes start,
                                           std::uint32_t size) {
  const bool block = kind == BlockFile::Kind::block;
  try {
    ByteReader reader(start);
    reader.take(block ? kHeaderSize : 0, "block header");
    const std::uint64_t count = reader.compact_size("transaction count");
    // An undo record leaves out the coinbase, so there 0 is fine.
    if (block ? count >= 1 && count <= size / kMinTxSize : count <= size)
      return static_cast<std::uint32_t>(count);
  } catch (const DataError &) {
  }
  return std::nullopt;
}

void parallel_for(std::size_t count, unsigned threads, const Poll &poll,
                  const std::function<void(std::size_t)> &body) {
  threads = std::max(threads, 1u);
  std::atomic<std::size_t> next = 0;
  std::mutex mutex; // guards running and error
  std::condition_variable finished;
  unsigned running = threads;
  std::exception_ptr error;

  const auto work = [&] {
    std::exception_ptr failure;
    try {
      for (std::size_t i = next++; i < count; i = next++)
        body(i);
    } catch (...) {
      failure = std::current_exception();
      next = count;
    }
    const std::scoped_lock lock(mutex);
    if (failure && !error)
      error = failure;
    --running;
    finished.notify_one();
  };

  std::vector<std::jthread> workers; // last, so they join before the rest goes
  try {
    for (unsigned i = 0; i < threads; ++i)
      workers.emplace_back(work);
    std::unique_lock lock(mutex);
    while (!finished.wait_for(lock, std::chrono::milliseconds(100),
                              [&] { return running == 0; })) {
      lock.unlock();
      if (poll)
        poll();
      lock.lock();
    }
  } catch (...) {
    next = count; // the workers stop after their current item
    throw;
  }
  if (error)
    std::rethrow_exception(error);
}

// Reading the folder
XorKey read_xor_key(const fs::path &blocks_dir) {
  XorKey key{};
  const fs::path path = blocks_dir / "xor.dat";
  if (!fs::exists(path))
    return key;
  std::ifstream file(path, std::ios::binary);
  if (!file.read(reinterpret_cast<char *>(key.data()), key.size()))
    throw DataError("Cannot read xor.dat");
  return key;
}

struct Found {
  Hash256 hash, prev_hash;
  double difficulty;
  Record record;
  std::uint32_t file;
};

std::vector<Found> scan_blocks(const fs::path &blocks_dir, const XorKey &key,
                               std::uint32_t num) {
  std::vector<Found> blocks;
  const BlockFile file(blocks_dir, BlockFile::Kind::block, num, key);
  file.scan([&](const Record &record, Bytes start) {
    const Bytes raw = start.first(kHeaderSize);
    const BlockHeader header = parse_header(raw.first<kHeaderSize>());
    const Hash256 hash = double_sha256(raw);
    if (!header.meet_target(hash))
      return false;
    blocks.push_back({.hash = hash,
                      .prev_hash = header.prev_hash,
                      .difficulty = header.difficulty(),
                      .record = record,
                      .file = num});
    return true;
  });
  return blocks;
}

std::vector<Record> scan_undo(const fs::path &blocks_dir, const XorKey &key,
                              std::uint32_t number) {
  std::vector<Record> records;
  // No rev file yet means the node has not validated any of these blocks.
  if (!fs::exists(blocks_dir / file_name(BlockFile::Kind::undo, number)))
    return records;
  const BlockFile file(blocks_dir, BlockFile::Kind::undo, number, key);
  file.scan([&](const Record &record, Bytes) {
    records.push_back(record);
    return true;
  });
  return records;
}

const int kUnknown = -1;
const int kOrphan = -2;
struct HashKey {
  std::size_t operator()(const Hash256 &hash) const noexcept {
    std::size_t key;
    std::memcpy(&key, hash.data(), sizeof key);
    return key;
  }
};

// Links blocks by prev_hash and returns the chain with the most work, one
// location per height.
std::vector<BlockLocation> build_chain(const std::vector<Found> &blocks,
                                       std::size_t file_count) {
  // If a block is stored twice, try_emplace keeps the first copy.
  std::unordered_map<Hash256, std::size_t, HashKey> by_hash;
  by_hash.reserve(blocks.size());
  for (std::size_t i = 0; i < blocks.size(); ++i)
    by_hash.try_emplace(blocks[i].hash, i);

  // Parents may be stored after their children, so for each block go up to an
  // ancestor with a known height, then come back down filling in the rest.
  std::vector<int> heights(blocks.size(), kUnknown);
  std::vector<double> work(blocks.size(), 0); // total, from genesis
  std::vector<std::size_t> path;
  std::optional<std::size_t> tip;
  for (std::size_t i = 0; i < blocks.size(); ++i) {
    int height = kOrphan;
    double total = 0;
    path.clear();
    for (std::size_t at = i;;) {
      if (heights[at] != kUnknown) {
        height = heights[at];
        total = work[at];
        break;
      }
      path.push_back(at);
      if (blocks[at].prev_hash == Hash256{}) {
        height = -1; // at is genesis: the step down below makes it 0
        break;
      }
      const auto parent = by_hash.find(blocks[at].prev_hash);
      if (parent == by_hash.end())
        break;
      at = parent->second;
    }
    for (; !path.empty(); path.pop_back()) {
      const std::size_t at = path.back();
      if (height != kOrphan) {
        ++height;
        total += blocks[at].difficulty;
      }
      heights[at] = height;
      work[at] = total;
    }
    if (heights[i] != kOrphan && (!tip || work[i] > work[*tip]))
      tip = i;
  }
  if (!tip)
    throw DataError("the block files do not contain the genesis block");

  // From the tip down to genesis.
  std::vector<BlockLocation> chain(static_cast<std::size_t>(heights[*tip]) + 1);
  for (std::size_t at = *tip;;) {
    const Found &block = blocks[at];
    chain[static_cast<std::size_t>(heights[at])] = {.hash = block.hash,
                                                    .record = block.record,
                                                    .file = block.file,
                                                    .undo_rank = 0,
                                                    .has_twin = false};
    if (heights[at] == 0)
      break;
    at = by_hash.at(block.prev_hash);
  }

  // Undo records are written as blocks are connected: in height order, except
  // that genesis has none.
  std::vector<std::uint32_t> ranks(file_count, 0);
  for (std::size_t height = 1; height < chain.size(); ++height)
    chain[height].undo_rank = ranks[chain[height].file]++;

  // Look for stale blocks whose undo data the main block could take for its
  // own.
  for (std::size_t i = 0; i < blocks.size(); ++i) {
    if (heights[i] < 1 || static_cast<std::size_t>(heights[i]) >= chain.size())
      continue;
    const auto height = static_cast<std::size_t>(heights[i]);
    BlockLocation &main = chain[height];
    if (blocks[i].hash != main.hash &&
        blocks[i].prev_hash == chain[height - 1].hash &&
        blocks[i].file == main.file &&
        blocks[i].record.tx_count == main.record.tx_count &&
        main.record.tx_count > 1)
      main.has_twin = true;
  }
  return chain;
}

} // namespace

// BlockFile

BlockFile::BlockFile(const fs::path &dir, Kind kind, std::uint32_t number,
                     XorKey key)
    : name_(file_name(kind, number)), kind_(kind), key_(key),
      size_(fs::file_size(dir / name_)) {
  fd_ = ::open((dir / name_).c_str(), O_RDONLY | O_CLOEXEC);
  if (fd_ < 0)
    throw std::system_error(errno, std::generic_category(), name_);
}

BlockFile::~BlockFile() { ::close(fd_); }

void BlockFile::read(std::uint64_t offset, std::span<std::uint8_t> out) const {
  std::size_t done = 0;
  while (done < out.size()) {
    const ssize_t count = ::pread(fd_, out.data() + done, out.size() - done,
                                  static_cast<off_t>(offset + done));
    if (count == 0)
      throw DataError(std::format("{} ends too early", name_));
    if (count > 0)
      done += static_cast<std::size_t>(count);
    else if (errno != EINTR) // interrupted by a signal: just try again
      throw std::system_error(errno, std::generic_category(), name_);
  }

  // Byte i of the file is XORed with key[i % 8]. Line the key up with the first
  // byte, then undo 8 bytes at a time.
  XorKey key;
  for (std::size_t i = 0; i < key.size(); ++i)
    key[i] = key_[(offset + i) % key.size()];
  std::uint64_t key_word;
  std::memcpy(&key_word, key.data(), sizeof key_word);

  std::size_t i = 0;
  for (; i + sizeof key_word <= out.size(); i += sizeof key_word) {
    std::uint64_t word;
    std::memcpy(&word, &out[i], sizeof word);
    word ^= key_word;
    std::memcpy(&out[i], &word, sizeof word);
  }
  for (; i < out.size(); ++i)
    out[i] ^= key[i % key.size()];
}

void BlockFile::scan(const Accept &accept) const {
  const bool block = kind_ == Kind::block;
  const std::size_t trailer = block ? 0 : kChecksumSize;
  std::array<std::uint8_t, kPrefixSize + kHeaderSize + kMaxCountSize> buffer;
  const std::size_t wanted =
      block ? buffer.size() : kPrefixSize + kMaxCountSize;

  std::uint64_t offset = 0;
  while (offset + kPrefixSize < size_) {
    const auto head = std::span(buffer).first(
        std::min<std::uint64_t>(wanted, size_ - offset));
    read(offset, head);

    ByteReader reader(head);
    const bool magic = std::ranges::equal(reader.take(4, "magic"), kMagic);
    const auto size = reader.read_le<std::uint32_t>("record size");
    const std::uint64_t end = offset + kPrefixSize + size + trailer;
    if (magic && size > 0 && end <= size_ && !(block && size > kMaxBlockSize)) {
      const Bytes start = Bytes(head).subspan(
          kPrefixSize, std::min<std::size_t>(size, head.size() - kPrefixSize));
      const auto tx_count = read_tx_count(kind_, start, size);
      if (tx_count &&
          accept({.offset = static_cast<std::uint32_t>(offset + kPrefixSize),
                  .size = size,
                  .tx_count = *tx_count},
                 start)) {
        offset = end;
        continue;
      }
    }
    offset = find_magic(*this, offset + 1, size_);
  }
}

// BlockIndex

BlockIndex::BlockIndex(fs::path blocks_dir, std::span<const int> heights,
                       int min_depth, unsigned threads, const Poll &poll)
    : blocks_dir_(std::move(blocks_dir)), key_(read_xor_key(blocks_dir_)) {
  std::uint32_t file_count = 0;
  while (
      fs::exists(blocks_dir_ / file_name(BlockFile::Kind::block, file_count)))
    ++file_count;
  if (file_count == 0)
    throw DataError(std::format("no blk00000.dat in {}: pruned nodes are not "
                                "supported",
                                blocks_dir_.string()));

  std::array<std::uint8_t, 4> magic;
  BlockFile(blocks_dir_, BlockFile::Kind::block, 0, key_).read(0, magic);
  if (magic != kMagic)
    throw DataError("not a mainnet blocks folder, or xor.dat does not match");

  // Each thread writes only to its own files' slots, so no lock is needed.
  std::vector<std::vector<Found>> found(file_count);
  parallel_for(file_count, threads, poll, [&](std::size_t i) {
    found[i] = scan_blocks(blocks_dir_, key_, static_cast<std::uint32_t>(i));
  });
  std::vector<Found> blocks;
  for (std::vector<Found> &part : found) {
    blocks.insert(blocks.end(), part.begin(), part.end());
    part = {}; // free its memory
  }
  chain_ = build_chain(blocks, file_count);

  // Near the tip the node may still switch to another branch.
  const int usable = best_height() - min_depth;
  for (const int height : heights) {
    if (height < 0 || height > usable)
      throw DataError(
          std::format("height {} is not usable: the block files "
                      "reach {}, so the highest usable height is {}",
                      height, best_height(), usable));
    undo_records_[at(height).file]; // adds an empty list for this file
  }

  std::vector<std::uint32_t> files;
  for (const auto &[file, records] : undo_records_)
    files.push_back(file);
  parallel_for(files.size(), threads, poll, [&](std::size_t i) {
    undo_records_.at(files[i]) = scan_undo(blocks_dir_, key_, files[i]);
  });
}

int BlockIndex::best_height() const noexcept {
  return static_cast<int>(chain_.size()) - 1;
}

const BlockLocation &BlockIndex::at(int height) const {
  if (height < 0 || height > best_height())
    throw DataError(std::format("no block at height {}", height));
  return chain_[static_cast<std::size_t>(height)];
}

// The node may be writing these files, so nothing from the index is trusted:
// the hash, the Merkle root and the undo checksum are all checked again here.
void BlockIndex::load(int height, Block &out,
                      std::vector<std::uint8_t> &buffer) const {
  const BlockLocation &block = at(height);
  try {
    if (block.has_twin)
      throw DataError("a stale block has the same parent and transaction "
                      "count, so the fees could be wrong");

    buffer.resize(block.record.size);
    BlockFile(blocks_dir_, BlockFile::Kind::block, block.file, key_)
        .read(block.record.offset, buffer);
    parse_block(buffer, out);
    if (out.hash != block.hash)
      throw DataError("the block changed on disk");
    if (out.transactions.size() == 1)
      return; // only a coinbase: no fees

    const auto found = undo_records_.find(block.file);
    if (found == undo_records_.end())
      throw DataError("this height was not given to the index");
    const std::vector<Record> &records = found->second;
    if (records.empty())
      throw DataError("no undo data: the node has not validated it yet");

    const BlockFile file(blocks_dir_, BlockFile::Kind::undo, block.file, key_);
    Sha256 hasher;
    // undo_rank is almost always right. If not, go on and wrap around.
    for (std::size_t i = 0; i < records.size(); ++i) {
      const Record &record = records[(block.undo_rank + i) % records.size()];
      if (record.tx_count + 1 != out.transactions.size())
        continue;
      buffer.resize(record.size + kChecksumSize);
      file.read(record.offset, buffer);
      const Bytes undo = Bytes(buffer).first(record.size);
      hasher.update(out.header.prev_hash);
      hasher.update(undo);
      if (std::ranges::equal(hasher.finish_double(),
                             Bytes(buffer).last(kChecksumSize))) {
        apply_undo(undo, out);
        return;
      }
    }
    throw DataError("no matching undo data: not validated yet, or damaged");
  } catch (const DataError &error) {
    throw DataError(std::format("height {} ({}, offset {}): {}", height,
                                file_name(BlockFile::Kind::block, block.file),
                                block.record.offset, error.what()));
  }
}

} // namespace btc
