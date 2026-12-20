// The Python module satspuddle_core; the only file that includes nanobind.

// Python needs its headers to come before all others.
#include <nanobind/nanobind.h>
#include <nanobind/stl/filesystem.h>
#include <nanobind/stl/optional.h>
#include <nanobind/stl/pair.h>
#include <nanobind/stl/string.h>
#include <nanobind/stl/vector.h>

#include "arrow/columns.hpp"
#include "block/block.hpp"
#include "hash/sha256.hpp"
#include "pipeline/pipeline.hpp"

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <exception>
#include <filesystem>
#include <optional>
#include <string>
#include <system_error>
#include <thread>
#include <utility>
#include <vector>

namespace nb = nanobind;

namespace {

constexpr unsigned kDefaultMaxThreads = 16;

btc::Bytes to_bytes(const nb::bytes &data) {
  return {static_cast<const std::uint8_t *>(data.data()), data.size()};
}

// Called while C++ waits, so that Ctrl+C works. Python notices a signal only
// when asked.
void check_signals() {
  const nb::gil_scoped_acquire gil;
  if (PyErr_CheckSignals() != 0)
    throw nb::python_error();
}

// Failed reads become OSError with its errno; DataError already becomes
// ValueError.
void translate_system_error(const std::exception_ptr &pointer, void *) {
  try {
    std::rethrow_exception(pointer);
  } catch (const std::system_error &error) {
    const nb::tuple args = nb::make_tuple(error.code().value(), error.what());
    PyErr_SetObject(PyExc_OSError, args.ptr());
  }
}

// Deletes an exported struct when Python drops its capsule. If nobody took the
// data, it must be released first.
template <typename Struct> void free_struct(void *pointer) noexcept {
  auto *exported = static_cast<Struct *>(pointer);
  if (exported->release != nullptr)
    exported->release(exported);
  delete exported;
}

// The Arrow PyCapsule interface: what pl.DataFrame(table) calls.
nb::tuple arrow_c_array(const btc::ArrowTable &table, const nb::object &) {
  auto *schema = new ArrowSchema{};
  const nb::capsule schema_capsule(schema, "arrow_schema",
                                   free_struct<ArrowSchema>);
  auto *array = new ArrowArray{};
  const nb::capsule array_capsule(array, "arrow_array",
                                  free_struct<ArrowArray>);
  table.export_to(*schema, *array);
  return nb::make_tuple(schema_capsule, array_capsule);
}

std::vector<std::pair<int, std::string>> refused(const btc::Batch &batch) {
  std::vector<std::pair<int, std::string>> result;
  for (const btc::RefusedHeight &refused : batch.refused)
    result.emplace_back(refused.height, refused.reason);
  return result;
}

// Builds the pipeline in the memory that nanobind set aside for it.
void init_pipeline(btc::BlockPipeline *self,
                   const std::filesystem::path &blocks_dir,
                   const std::vector<int> &heights,
                   std::optional<unsigned> threads, int min_depth) {
  const unsigned count = threads.value_or(
      std::clamp(std::thread::hardware_concurrency(), 1u, kDefaultMaxThreads));
  const nb::gil_scoped_release release; // other Python threads run meanwhile
  new (self)
      btc::BlockPipeline(blocks_dir, heights, count, min_depth, check_signals);
}

btc::Batch next_batch(btc::BlockPipeline &pipeline) {
  std::optional<btc::Batch> batch;
  {
    const nb::gil_scoped_release release;
    batch = pipeline.next(check_signals);
  }
  if (!batch)
    throw nb::stop_iteration();
  return *std::move(batch);
}

btc::Batch block_batch(const nb::bytes &raw, const nb::bytes &undo,
                       int height) {
  btc::Block block;
  btc::parse_block(to_bytes(raw), block);
  if (block.transactions.size() > 1)
    btc::apply_undo(to_bytes(undo), block);
  btc::BatchBuilder builder(block.transactions.size());
  builder.add(height, block);
  return std::move(builder).finish();
}

nb::bytes double_sha256(const nb::bytes &data) {
  const btc::Hash256 hash = btc::double_sha256(to_bytes(data));
  return nb::bytes(hash.data(), hash.size());
}

} // namespace

// The name here must match the start of the file name: satspuddle_core.*.so.
NB_MODULE(satspuddle_core, m) {
  m.doc() = "Reads Bitcoin Core's block files into Arrow tables.";
  nb::register_exception_translator(translate_system_error);

  nb::class_<btc::ArrowTable>(m, "ArrowTable")
      .def("__len__", &btc::ArrowTable::rows)
      .def("__arrow_c_array__", arrow_c_array,
           nb::arg("requested_schema") = nb::none());

  nb::class_<btc::Batch>(m, "Batch")
      .def_ro("blocks", &btc::Batch::blocks)
      .def_ro("tx_fees", &btc::Batch::tx_fees)
      .def_ro("block_fees", &btc::Batch::block_fees)
      .def_prop_ro("refused", refused);

  nb::class_<btc::BlockPipeline>(m, "BlockPipeline")
      .def("__init__", init_pipeline, nb::arg("blocks_dir"), nb::arg("heights"),
           nb::kw_only(), nb::arg("threads") = nb::none(),
           nb::arg("min_depth") = 6)
      .def("__iter__", [](nb::object self) { return self; })
      .def("__next__", next_batch)
      .def("close", &btc::BlockPipeline::close,
           nb::call_guard<nb::gil_scoped_release>())
      .def("__enter__", [](nb::object self) { return self; })
      .def("__exit__", [](btc::BlockPipeline &self, const nb::args &) {
        const nb::gil_scoped_release release;
        self.close();
      });

  // For tests.
  m.def("_block_batch", block_batch, nb::arg("block"), nb::arg("undo"),
        nb::arg("height"));
  m.def("_double_sha256", double_sha256, nb::arg("data"));
}
