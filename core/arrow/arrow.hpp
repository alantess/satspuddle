// Hands tables to Polars without copying them, through Arrow's C interface:
// https://arrow.apache.org/docs/format/CDataInterface.html
#pragma once
#include <cstdint>
#include <memory>
#include <string>
#include <vector>

// Both structs are copied from the Arrow specification, so the names, types and
// order must not change. The #ifndef avoids a second definition if another
// Arrow header is included too.
#ifndef ARROW_C_DATA_INTERFACE
#define ARROW_C_DATA_INTERFACE

#define ARROW_FLAG_DICTIONARY_ORDERED 1
#define ARROW_FLAG_NULLABLE 2
#define ARROW_FLAG_MAP_KEYS_SORTED 4

extern "C" {

// Describes a column: its name and type.
struct ArrowSchema {
  const char *format;
  const char *name;
  const char *metadata;
  std::int64_t flags;
  std::int64_t n_children;
  ArrowSchema **children;
  ArrowSchema *dictionary;
  void (*release)(ArrowSchema *);
  void *private_data;
};

// Points to a column's values.
struct ArrowArray {
  std::int64_t length;
  std::int64_t null_count;
  std::int64_t offset;
  std::int64_t n_buffers;
  std::int64_t n_children;
  const void **buffers;
  ArrowArray **children;
  ArrowArray *dictionary;
  void (*release)(ArrowArray *);
  void *private_data;
};

} // extern "C"

#endif // ARROW_C_DATA_INTERFACE

namespace satspuddle {

// One column: pointers to values that the table's owner keeps alive.
struct ArrowColumn {
  std::string name;
  // Arrow's type code: "l" int64, "g" double, "U" string, "+L" list.
  const char *format;
  std::int64_t length;
  // The first one would mark nulls. We have none, so it is always nullptr.
  std::vector<const void *> buffers;
  std::vector<ArrowColumn> children; // a list column's values
};

// A finished, read-only table. Copies share the same values.
class ArrowTable {
public:
  // `owner` holds the memory that the columns point to.
  ArrowTable(std::shared_ptr<const void> owner, std::int64_t rows,
             std::vector<ArrowColumn> columns);

  std::int64_t rows() const noexcept;

  // Fills both structs. The receiver calls their release functions when done;
  // until then the values stay alive, even if this table is gone.
  void export_to(ArrowSchema &schema, ArrowArray &array) const;

private:
  std::shared_ptr<const void> owner_;
  ArrowColumn root_; // the table itself: its children are the columns
};

} // namespace satspuddle
