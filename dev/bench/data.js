window.BENCHMARK_DATA = {
  "lastUpdate": 1797298630597,
  "repoUrl": "https://github.com/alantess/btcv2_impl",
  "entries": {
    "btcv2_impl benchmarks": [
      {
        "commit": {
          "author": {
            "email": "alantessier97@gmail.com",
            "name": "Alan Tessier",
            "username": "alantess"
          },
          "committer": {
            "email": "alantessier97@gmail.com",
            "name": "Alan Tessier",
            "username": "alantess"
          },
          "distinct": true,
          "id": "1a06250f84107c33b3ba631e06178122b51f2295",
          "message": "updated ci",
          "timestamp": "2026-12-14T20:36:38-05:00",
          "tree_id": "8ff2a59dea8b45f3d030955ae093a21b218d4a73",
          "url": "https://github.com/alantess/btcv2_impl/commit/1a06250f84107c33b3ba631e06178122b51f2295"
        },
        "date": 1797298629738,
        "tool": "pytest",
        "benches": [
          {
            "name": "benchmarks/test_fetch_bench.py::test_input_values_106_inputs",
            "value": 6.398585967701342,
            "unit": "iter/sec",
            "range": "stddev: 0.0010871124308601883",
            "extra": "mean: 156.28452990204096 msec\nrounds: 10"
          },
          {
            "name": "benchmarks/test_fetch_bench.py::test_input_values_106_inputs_cached",
            "value": 706.3158632714648,
            "unit": "iter/sec",
            "range": "stddev: 0.0008623086870930596",
            "extra": "mean: 1.4157971695103513 msec\nrounds: 392"
          }
        ]
      }
    ]
  }
}