// Exports tables through Arrow's C interface.
#include "arrow/arrow.hpp"

#include <utility>

namespace satspuddle {
namespace {

// What an exported struct points to. Its release function deletes this.
struct SchemaData {
  std::string name;
  std::vector<ArrowSchema> children;
  std::vector<ArrowSchema *> pointers;
};
struct ArrayData {
  std::shared_ptr<const void> owner; // keeps the values alive
  std::vector<const void *> buffers;
  std::vector<ArrowArray> children;
  std::vector<ArrowArray *> pointers;
};

// Works for both structs. The receiver may have taken a child for itself, which
// it shows by clearing the child's release.
template <typename Data, typename Struct> void release(Struct *exported) {
  auto *data = static_cast<Data *>(exported->private_data);
  for (Struct &child : data->children)
    if (child.release != nullptr)
      child.release(&child);
  delete data;
  exported->release = nullptr; // means "released"
}

void export_schema(const ArrowColumn &column, ArrowSchema &out) {
  auto data = std::make_unique<SchemaData>();
  data->name = column.name;
  data->children.resize(column.children.size());
  for (ArrowSchema &child : data->children)
    data->pointers.push_back(&child);
  out = {.format = column.format,
         .name = data->name.c_str(),
         .metadata = nullptr,
         .flags = 0,
         .n_children = static_cast<std::int64_t>(data->children.size()),
         .children = data->pointers.data(),
         .dictionary = nullptr,
         .release = release<SchemaData, ArrowSchema>,
         .private_data = data.get()};
  SchemaData &kept = *data.release(); // from here on, release() deletes it
  for (std::size_t i = 0; i < column.children.size(); ++i)
    export_schema(column.children[i], kept.children[i]);
}

void export_array(const ArrowColumn &column,
                  const std::shared_ptr<const void> &owner, ArrowArray &out) {
  auto data = std::make_unique<ArrayData>();
  data->owner = owner;
  data->buffers = column.buffers;
  data->children.resize(column.children.size());
  for (ArrowArray &child : data->children)
    data->pointers.push_back(&child);
  out = {.length = column.length,
         .null_count = 0,
         .offset = 0,
         .n_buffers = static_cast<std::int64_t>(data->buffers.size()),
         .n_children = static_cast<std::int64_t>(data->children.size()),
         .buffers = data->buffers.data(),
         .children = data->pointers.data(),
         .dictionary = nullptr,
         .release = release<ArrayData, ArrowArray>,
         .private_data = data.get()};
  ArrayData &kept = *data.release(); // from here on, release() deletes it
  for (std::size_t i = 0; i < column.children.size(); ++i)
    export_array(column.children[i], owner, kept.children[i]);
}

} // namespace

ArrowTable::ArrowTable(std::shared_ptr<const void> owner, std::int64_t rows,
                       std::vector<ArrowColumn> columns)
    : owner_(std::move(owner)), root_{.name = "",
                                      .format = "+s", // a struct of columns
                                      .length = rows,
                                      .buffers = {nullptr},
                                      .children = std::move(columns)} {}

std::int64_t ArrowTable::rows() const noexcept { return root_.length; }

void ArrowTable::export_to(ArrowSchema &schema, ArrowArray &array) const {
  export_schema(root_, schema);
  try {
    export_array(root_, owner_, array);
  } catch (...) {
    schema.release(&schema);
    throw;
  }
}

} // namespace satspuddle
