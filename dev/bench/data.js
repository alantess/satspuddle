window.BENCHMARK_DATA = {
  "lastUpdate": 1797874935134,
  "repoUrl": "https://github.com/alantess/satspuddle",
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
      },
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
          "id": "64b7013ae5ecb70a0574002e22cf4018411f2e8c",
          "message": "Add script builders, ScriptNum, ZMQ subscriber; docstring and logging pass\n\nTransactions\n- wtxid/witness_hash, size, weight and vsize (checked against the node)\n- shared integer bounds in btc/utils/constants.py; cleanup and readable repr\n\nScript\n- ScriptNum: full operator set, decode fix, readable repr\n- Script: __post_init__ validation, push_opcode/push_data/push_int,\n  p2sh/p2pkh templates, ops() iterator, get_op/get_script_op, get_op_name,\n  sigop counting (P2SH-aware), has_valid_ops, is_unspendable, is_p2sh/is_p2pkh,\n  to_asm (matches the node's asm for 11,581 outputs)\n- script/README.md and TODO.md; tests for Script, ops() and ScriptNum\n\nZMQ\n- btc.utils.zmq_client: ZMQConfig.from_env (BTC_ZMQ_*), async ZMQSubscriber\n  with dropped-message detection, SequenceEvent decoding\n- benchmarks for decoding live sequence events and rawtx (pyzmq dependency)\n\nProject-wide\n- docstrings: module usage blocks, class Attributes, short function docs\n- logging: log_error helper; errors for bad input, debug for script failures\n- ROADMAP.md (scope: script, blocks, UTXO, consensus, ZMQ, mempool, wallet)\n- README: new env vars, script/ and utils files in the tree\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-15T23:14:00-05:00",
          "tree_id": "74cc2ac13b63987cd884694b6fdde6ed75595b8e",
          "url": "https://github.com/alantess/btcv2_impl/commit/64b7013ae5ecb70a0574002e22cf4018411f2e8c"
        },
        "date": 1797394496313,
        "tool": "pytest",
        "benches": [
          {
            "name": "benchmarks/test_fetch_bench.py::test_input_values_106_inputs",
            "value": 6.378145725541068,
            "unit": "iter/sec",
            "range": "stddev: 0.0011165717800514317",
            "extra": "mean: 156.78537980020337 msec\nrounds: 10"
          },
          {
            "name": "benchmarks/test_fetch_bench.py::test_input_values_106_inputs_cached",
            "value": 667.7967256029744,
            "unit": "iter/sec",
            "range": "stddev: 0.0009093898595571556",
            "extra": "mean: 1.49746167008691 msec\nrounds: 679"
          },
          {
            "name": "benchmarks/test_zmq_bench.py::test_decode_sequence_events",
            "value": 12475.753390232445,
            "unit": "iter/sec",
            "range": "stddev: 0.0000023492589826785756",
            "extra": "mean: 80.1554798913325 usec\nrounds: 10300"
          },
          {
            "name": "benchmarks/test_zmq_bench.py::test_parse_zmq_transactions",
            "value": 776.2221336126515,
            "unit": "iter/sec",
            "range": "stddev: 0.000014624415406069161",
            "extra": "mean: 1.288291014513917 msec\nrounds: 690"
          }
        ]
      },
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
          "id": "0c95fa903359cd38131c6d4c1a1c53e1a600ed66",
          "message": "updates scripts",
          "timestamp": "2026-12-16T16:35:28-05:00",
          "tree_id": "c8c9c2b1cd635e4e8ae86f501e595d19a90e6803",
          "url": "https://github.com/alantess/btcv2_impl/commit/0c95fa903359cd38131c6d4c1a1c53e1a600ed66"
        },
        "date": 1797456984319,
        "tool": "pytest",
        "benches": [
          {
            "name": "benchmarks/test_fetch_bench.py::test_input_values_106_inputs",
            "value": 6.026580563835917,
            "unit": "iter/sec",
            "range": "stddev: 0.000988720984708685",
            "extra": "mean: 165.93157419993076 msec\nrounds: 10"
          },
          {
            "name": "benchmarks/test_fetch_bench.py::test_input_values_106_inputs_cached",
            "value": 636.2811546611234,
            "unit": "iter/sec",
            "range": "stddev: 0.0008778153983618141",
            "extra": "mean: 1.5716322771379099 msec\nrounds: 664"
          },
          {
            "name": "benchmarks/test_zmq_bench.py::test_decode_sequence_events_zmq",
            "value": 11865.663608313453,
            "unit": "iter/sec",
            "range": "stddev: 0.000002684944426934058",
            "extra": "mean: 84.27678661810107 usec\nrounds: 10105"
          },
          {
            "name": "benchmarks/test_zmq_bench.py::test_parse_transactions_zmq",
            "value": 735.7250729668531,
            "unit": "iter/sec",
            "range": "stddev: 0.0003046588059313324",
            "extra": "mean: 1.359203371943603 msec\nrounds: 673"
          }
        ]
      },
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
          "id": "bc85fa5e59ecd7ea5fa8578206e9c5824d036b39",
          "message": "added block + removed  secp256k1 bloat",
          "timestamp": "2026-12-17T15:50:59-05:00",
          "tree_id": "24190921c30f15156b44f114e8baeccc6b9c336c",
          "url": "https://github.com/alantess/btcv2_impl/commit/bc85fa5e59ecd7ea5fa8578206e9c5824d036b39"
        },
        "date": 1797540724428,
        "tool": "pytest",
        "benches": [
          {
            "name": "benchmarks/test_fetch_bench.py::test_input_values_106_inputs",
            "value": 5.817266956379067,
            "unit": "iter/sec",
            "range": "stddev: 0.015607449664032396",
            "extra": "mean: 171.9020301970886 msec\nrounds: 10"
          },
          {
            "name": "benchmarks/test_fetch_bench.py::test_input_values_106_inputs_cached",
            "value": 633.9976087089638,
            "unit": "iter/sec",
            "range": "stddev: 0.0008985487700274093",
            "extra": "mean: 1.5772930154048097 msec\nrounds: 649"
          },
          {
            "name": "benchmarks/test_zmq_bench.py::test_decode_sequence_events_zmq",
            "value": 11894.004084325665,
            "unit": "iter/sec",
            "range": "stddev: 0.000002881934278428632",
            "extra": "mean: 84.0759758370888 usec\nrounds: 10062"
          },
          {
            "name": "benchmarks/test_zmq_bench.py::test_parse_transactions_zmq",
            "value": 652.7888723216167,
            "unit": "iter/sec",
            "range": "stddev: 0.000018559864070516807",
            "extra": "mean: 1.5318888577918632 msec\nrounds: 604"
          }
        ]
      },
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
          "id": "2b14e3ab5c7f11209d56e378ba5a3c90581208c6",
          "message": "add per block fee + data buffer + fast rest backfill",
          "timestamp": "2026-12-17T18:18:58-05:00",
          "tree_id": "d9742fc67a5bec5c80343eda5725ab67be3fcfbc",
          "url": "https://github.com/alantess/btcv2_impl/commit/2b14e3ab5c7f11209d56e378ba5a3c90581208c6"
        },
        "date": 1797549599059,
        "tool": "pytest",
        "benches": [
          {
            "name": "benchmarks/test_fetch_bench.py::test_input_values_106_inputs",
            "value": 6.038530131528073,
            "unit": "iter/sec",
            "range": "stddev: 0.0009666633085020938",
            "extra": "mean: 165.60321439465042 msec\nrounds: 10"
          },
          {
            "name": "benchmarks/test_fetch_bench.py::test_input_values_106_inputs_cached",
            "value": 636.033584170261,
            "unit": "iter/sec",
            "range": "stddev: 0.00092388808602611",
            "extra": "mean: 1.5722440212092765 msec\nrounds: 670"
          },
          {
            "name": "benchmarks/test_zmq_bench.py::test_decode_sequence_events_zmq",
            "value": 11702.86709627822,
            "unit": "iter/sec",
            "range": "stddev: 0.0000028818538677939506",
            "extra": "mean: 85.44914607447119 usec\nrounds: 8934"
          },
          {
            "name": "benchmarks/test_zmq_bench.py::test_parse_transactions_zmq",
            "value": 466.7611256375726,
            "unit": "iter/sec",
            "range": "stddev: 0.000845674938200514",
            "extra": "mean: 2.1424234904610993 msec\nrounds: 421"
          }
        ]
      },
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
          "id": "b43d875b1b4dc6b902b7714bd18fad8f9b1e89d5",
          "message": "added mempool tracker, storage api, backfill benchmark",
          "timestamp": "2026-12-18T14:10:42-05:00",
          "tree_id": "31c6d6afc9f93c5de640645aa91e8e7e6c46e1f0",
          "url": "https://github.com/alantess/satspuddle/commit/b43d875b1b4dc6b902b7714bd18fad8f9b1e89d5"
        },
        "date": 1797621112965,
        "tool": "pytest",
        "benches": [
          {
            "name": "benchmarks/test_fetch_bench.py::test_input_values_106_inputs",
            "value": 6.169682160005991,
            "unit": "iter/sec",
            "range": "stddev: 0.0032675959178484833",
            "extra": "mean: 162.0829037972726 msec\nrounds: 10"
          },
          {
            "name": "benchmarks/test_fetch_bench.py::test_input_values_106_inputs_cached",
            "value": 658.9403640182362,
            "unit": "iter/sec",
            "range": "stddev: 0.0010700610589559176",
            "extra": "mean: 1.5175880164662743 msec\nrounds: 683"
          },
          {
            "name": "benchmarks/test_zmq_bench.py::test_decode_sequence_events_zmq",
            "value": 12539.725642910742,
            "unit": "iter/sec",
            "range": "stddev: 0.0000022265704975367627",
            "extra": "mean: 79.74656132651067 usec\nrounds: 9547"
          },
          {
            "name": "benchmarks/test_zmq_bench.py::test_parse_transactions_zmq",
            "value": 706.3641209983017,
            "unit": "iter/sec",
            "range": "stddev: 0.0000735918342080667",
            "extra": "mean: 1.4157004443921979 msec\nrounds: 633"
          }
        ]
      },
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
          "id": "8e9c51a4959eeb88c602ca6634de4740648d8d6e",
          "message": "finish verification removal",
          "timestamp": "2026-12-18T19:06:47-05:00",
          "tree_id": "4f7df84f51f34a4601ade1e4d76260055f4d7f4d",
          "url": "https://github.com/alantess/satspuddle/commit/8e9c51a4959eeb88c602ca6634de4740648d8d6e"
        },
        "date": 1797638872425,
        "tool": "pytest",
        "benches": [
          {
            "name": "benchmarks/test_fetch_bench.py::test_input_values_106_inputs",
            "value": 6.242765933766996,
            "unit": "iter/sec",
            "range": "stddev: 0.004099975337503826",
            "extra": "mean: 160.18540669465438 msec\nrounds: 10"
          },
          {
            "name": "benchmarks/test_fetch_bench.py::test_input_values_106_inputs_cached",
            "value": 662.0230889742429,
            "unit": "iter/sec",
            "range": "stddev: 0.0009823240838745559",
            "extra": "mean: 1.5105213347610398 msec\nrounds: 694"
          },
          {
            "name": "benchmarks/test_zmq_bench.py::test_decode_sequence_events_zmq",
            "value": 12585.83840262626,
            "unit": "iter/sec",
            "range": "stddev: 0.000002009216539681191",
            "extra": "mean: 79.45438102807137 usec\nrounds: 10028"
          },
          {
            "name": "benchmarks/test_zmq_bench.py::test_parse_transactions_zmq",
            "value": 539.5079009452456,
            "unit": "iter/sec",
            "range": "stddev: 0.000019879376199640173",
            "extra": "mean: 1.8535409736316157 msec\nrounds: 491"
          }
        ]
      },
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
          "id": "9dd664e71fecf2bf3512693187d0120ece02df44",
          "message": "updated readme",
          "timestamp": "2026-12-18T19:12:12-05:00",
          "tree_id": "284a01575a0e8098a71e1aaf53924696102638cb",
          "url": "https://github.com/alantess/satspuddle/commit/9dd664e71fecf2bf3512693187d0120ece02df44"
        },
        "date": 1797639195845,
        "tool": "pytest",
        "benches": [
          {
            "name": "benchmarks/test_fetch_bench.py::test_input_values_106_inputs",
            "value": 6.122612750627651,
            "unit": "iter/sec",
            "range": "stddev: 0.005131371706675502",
            "extra": "mean: 163.32896440289915 msec\nrounds: 10"
          },
          {
            "name": "benchmarks/test_fetch_bench.py::test_input_values_106_inputs_cached",
            "value": 663.7451028550827,
            "unit": "iter/sec",
            "range": "stddev: 0.0009177440957876205",
            "extra": "mean: 1.5066024528068462 msec\nrounds: 660"
          },
          {
            "name": "benchmarks/test_zmq_bench.py::test_decode_sequence_events_zmq",
            "value": 12534.86415623559,
            "unit": "iter/sec",
            "range": "stddev: 0.0000026728457525842533",
            "extra": "mean: 79.77749000993684 usec\nrounds: 8460"
          },
          {
            "name": "benchmarks/test_zmq_bench.py::test_parse_transactions_zmq",
            "value": 633.598134889483,
            "unit": "iter/sec",
            "range": "stddev: 0.00000952760591393778",
            "extra": "mean: 1.5782874742433188 msec\nrounds: 561"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "name": "Alan Tessier",
            "username": "alantess",
            "email": "alantessier97@gmail.com"
          },
          "committer": {
            "name": "Alan Tessier",
            "username": "alantess",
            "email": "alantessier97@gmail.com"
          },
          "id": "9dd664e71fecf2bf3512693187d0120ece02df44",
          "message": "updated readme",
          "timestamp": "2026-12-19T00:12:12Z",
          "url": "https://github.com/alantess/satspuddle/commit/9dd664e71fecf2bf3512693187d0120ece02df44"
        },
        "date": 1797640563165,
        "tool": "pytest",
        "benches": [
          {
            "name": "benchmarks/test_fetch_bench.py::test_input_values_106_inputs",
            "value": 6.3039681056614025,
            "unit": "iter/sec",
            "range": "stddev: 0.0011652128724121034",
            "extra": "mean: 158.63024419522844 msec\nrounds: 10"
          },
          {
            "name": "benchmarks/test_fetch_bench.py::test_input_values_106_inputs_cached",
            "value": 644.3317155186049,
            "unit": "iter/sec",
            "range": "stddev: 0.0011690478403762277",
            "extra": "mean: 1.551995619515838 msec\nrounds: 683"
          },
          {
            "name": "benchmarks/test_zmq_bench.py::test_decode_sequence_events_zmq",
            "value": 12039.818345451415,
            "unit": "iter/sec",
            "range": "stddev: 0.000009491468285470277",
            "extra": "mean: 83.05773154607397 usec\nrounds: 9995"
          },
          {
            "name": "benchmarks/test_zmq_bench.py::test_parse_transactions_zmq",
            "value": 535.6557515897983,
            "unit": "iter/sec",
            "range": "stddev: 0.000164768051011174",
            "extra": "mean: 1.8668706478592867 msec\nrounds: 512"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "52587207+alantess@users.noreply.github.com",
            "name": "Alan",
            "username": "alantess"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "1e94bcae5140d8fb82d5dfe60da418679c964d00",
          "message": "Merge pull request #1 from alantess/core\n\nSatsPuddle Core Integraation",
          "timestamp": "2026-12-20T15:13:02-05:00",
          "tree_id": "32a8b52e7b81c12924ed19ee1bc27959589c6f93",
          "url": "https://github.com/alantess/satspuddle/commit/1e94bcae5140d8fb82d5dfe60da418679c964d00"
        },
        "date": 1797797659036,
        "tool": "pytest",
        "benches": [
          {
            "name": "benchmarks/test_fetch_bench.py::test_input_values_106_inputs",
            "value": 6.13533942541165,
            "unit": "iter/sec",
            "range": "stddev: 0.0061597401745089545",
            "extra": "mean: 162.9901673994027 msec\nrounds: 10"
          },
          {
            "name": "benchmarks/test_fetch_bench.py::test_input_values_106_inputs_cached",
            "value": 639.4579786019513,
            "unit": "iter/sec",
            "range": "stddev: 0.0012728631208499496",
            "extra": "mean: 1.5638244160879855 msec\nrounds: 658"
          },
          {
            "name": "benchmarks/test_zmq_bench.py::test_decode_sequence_events_zmq",
            "value": 12297.811985413802,
            "unit": "iter/sec",
            "range": "stddev: 0.000005640682244251001",
            "extra": "mean: 81.31527796864033 usec\nrounds: 9009"
          },
          {
            "name": "benchmarks/test_zmq_bench.py::test_parse_transactions_zmq",
            "value": 736.6520852263741,
            "unit": "iter/sec",
            "range": "stddev: 0.000014894293907454167",
            "extra": "mean: 1.357492933306092 msec\nrounds: 645"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "52587207+alantess@users.noreply.github.com",
            "name": "Alan",
            "username": "alantess"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "795ac5e296d7642ff2f8a81796d972f3095ec739",
          "message": "Merge pull request #2 from alantess/core\n\nupdated scripts",
          "timestamp": "2026-12-20T15:25:29-05:00",
          "tree_id": "abfe41c353a66f7ba071ab6eda9845dfea34e9be",
          "url": "https://github.com/alantess/satspuddle/commit/795ac5e296d7642ff2f8a81796d972f3095ec739"
        },
        "date": 1797798417326,
        "tool": "pytest",
        "benches": [
          {
            "name": "benchmarks/test_fetch_bench.py::test_input_values_106_inputs",
            "value": 5.941679827613637,
            "unit": "iter/sec",
            "range": "stddev: 0.007866303349293946",
            "extra": "mean: 168.30257250694558 msec\nrounds: 10"
          },
          {
            "name": "benchmarks/test_fetch_bench.py::test_input_values_106_inputs_cached",
            "value": 637.8519778859026,
            "unit": "iter/sec",
            "range": "stddev: 0.0012886257039880732",
            "extra": "mean: 1.5677618548968073 msec\nrounds: 679"
          },
          {
            "name": "benchmarks/test_zmq_bench.py::test_decode_sequence_events_zmq",
            "value": 12106.276644960797,
            "unit": "iter/sec",
            "range": "stddev: 0.0000023124688711644105",
            "extra": "mean: 82.60177999618463 usec\nrounds: 10000"
          },
          {
            "name": "benchmarks/test_zmq_bench.py::test_parse_transactions_zmq",
            "value": 527.6018270426017,
            "unit": "iter/sec",
            "range": "stddev: 0.00002271761326672732",
            "extra": "mean: 1.8953687207744525 msec\nrounds: 485"
          }
        ]
      },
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
          "id": "0ea143f48af497d4aed0c2ed8d417be635c87b36",
          "message": "Fixed namespace, added release worflow, ship core in the wheel w/ scikit-build-core + conan",
          "timestamp": "2026-12-21T10:20:23-05:00",
          "tree_id": "4f876ac1293c859ccbf9aaa8e592e8ba69e9a94f",
          "url": "https://github.com/alantess/satspuddle/commit/0ea143f48af497d4aed0c2ed8d417be635c87b36"
        },
        "date": 1797866500697,
        "tool": "pytest",
        "benches": [
          {
            "name": "benchmarks/test_fetch_bench.py::test_input_values_106_inputs",
            "value": 5.954842769759895,
            "unit": "iter/sec",
            "range": "stddev: 0.006885950539391553",
            "extra": "mean: 167.93054639128968 msec\nrounds: 10"
          },
          {
            "name": "benchmarks/test_fetch_bench.py::test_input_values_106_inputs_cached",
            "value": 639.6471638052585,
            "unit": "iter/sec",
            "range": "stddev: 0.0013141832968457153",
            "extra": "mean: 1.5633618916575882 msec\nrounds: 668"
          },
          {
            "name": "benchmarks/test_zmq_bench.py::test_decode_sequence_events_zmq",
            "value": 12329.134509075515,
            "unit": "iter/sec",
            "range": "stddev: 0.000002462312555187967",
            "extra": "mean: 81.10869414750053 usec\nrounds: 8805"
          },
          {
            "name": "benchmarks/test_zmq_bench.py::test_parse_transactions_zmq",
            "value": 641.9532756257044,
            "unit": "iter/sec",
            "range": "stddev: 0.00013827229654040163",
            "extra": "mean: 1.557745770555204 msec\nrounds: 591"
          }
        ]
      },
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
          "id": "920f49ebf3e2e7fb580468e47f040a9c2e095cd2",
          "message": "added overview doc",
          "timestamp": "2026-12-21T10:37:31-05:00",
          "tree_id": "28cfbe580b3067ae0897d86d27afe7ae7083c803",
          "url": "https://github.com/alantess/satspuddle/commit/920f49ebf3e2e7fb580468e47f040a9c2e095cd2"
        },
        "date": 1797867521847,
        "tool": "pytest",
        "benches": [
          {
            "name": "benchmarks/test_fetch_bench.py::test_input_values_106_inputs",
            "value": 5.729752500310561,
            "unit": "iter/sec",
            "range": "stddev: 0.0060869486615313705",
            "extra": "mean: 174.52760829473846 msec\nrounds: 10"
          },
          {
            "name": "benchmarks/test_fetch_bench.py::test_input_values_106_inputs_cached",
            "value": 615.1863203827289,
            "unit": "iter/sec",
            "range": "stddev: 0.0012389071149888054",
            "extra": "mean: 1.625523791520372 msec\nrounds: 629"
          },
          {
            "name": "benchmarks/test_zmq_bench.py::test_decode_sequence_events_zmq",
            "value": 11758.202611763436,
            "unit": "iter/sec",
            "range": "stddev: 0.0000031871711340103214",
            "extra": "mean: 85.04701211727334 usec\nrounds: 10102"
          },
          {
            "name": "benchmarks/test_zmq_bench.py::test_parse_transactions_zmq",
            "value": 282.69580982889295,
            "unit": "iter/sec",
            "range": "stddev: 0.0014133795855971745",
            "extra": "mean: 3.5373711432273054 msec\nrounds: 244"
          }
        ]
      },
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
          "id": "a6667bd0e59ff07e84debdbbfccc572dcc987fc9",
          "message": "updated core readme",
          "timestamp": "2026-12-21T12:22:37-05:00",
          "tree_id": "04b1840ac1004518714a17cf0843b3a7fab65331",
          "url": "https://github.com/alantess/satspuddle/commit/a6667bd0e59ff07e84debdbbfccc572dcc987fc9"
        },
        "date": 1797873831952,
        "tool": "pytest",
        "benches": [
          {
            "name": "benchmarks/test_fetch_bench.py::test_input_values_106_inputs",
            "value": 5.90823504545589,
            "unit": "iter/sec",
            "range": "stddev: 0.005999249712345133",
            "extra": "mean: 169.25528390565887 msec\nrounds: 10"
          },
          {
            "name": "benchmarks/test_fetch_bench.py::test_input_values_106_inputs_cached",
            "value": 636.9860730961867,
            "unit": "iter/sec",
            "range": "stddev: 0.0012678593809526974",
            "extra": "mean: 1.5698930357131955 msec\nrounds: 663"
          },
          {
            "name": "benchmarks/test_zmq_bench.py::test_decode_sequence_events_zmq",
            "value": 12255.490619038112,
            "unit": "iter/sec",
            "range": "stddev: 0.0000022022827725263957",
            "extra": "mean: 81.59608057196542 usec\nrounds: 10359"
          },
          {
            "name": "benchmarks/test_zmq_bench.py::test_parse_transactions_zmq",
            "value": 432.6436883223378,
            "unit": "iter/sec",
            "range": "stddev: 0.000016562195213816",
            "extra": "mean: 2.311370827753664 msec\nrounds: 368"
          }
        ]
      },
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
          "id": "1d3c25d13312410536122a65e291d3c8dcaff718",
          "message": "updated ci",
          "timestamp": "2026-12-21T12:41:09-05:00",
          "tree_id": "c3eaa01c1cd7c3fa886d79b079a82141cdeea739",
          "url": "https://github.com/alantess/satspuddle/commit/1d3c25d13312410536122a65e291d3c8dcaff718"
        },
        "date": 1797874934470,
        "tool": "pytest",
        "benches": [
          {
            "name": "benchmarks/test_fetch_bench.py::test_input_values_106_inputs",
            "value": 5.872509530226803,
            "unit": "iter/sec",
            "range": "stddev: 0.011196014419841908",
            "extra": "mean: 170.28495140839368 msec\nrounds: 10"
          },
          {
            "name": "benchmarks/test_fetch_bench.py::test_input_values_106_inputs_cached",
            "value": 640.2095208050857,
            "unit": "iter/sec",
            "range": "stddev: 0.0013333693831422467",
            "extra": "mean: 1.5619886420034261 msec\nrounds: 671"
          },
          {
            "name": "benchmarks/test_zmq_bench.py::test_decode_sequence_events_zmq",
            "value": 12169.264346456612,
            "unit": "iter/sec",
            "range": "stddev: 0.0000027044327803590676",
            "extra": "mean: 82.17423597106551 usec\nrounds: 9696"
          },
          {
            "name": "benchmarks/test_zmq_bench.py::test_parse_transactions_zmq",
            "value": 721.3453499130105,
            "unit": "iter/sec",
            "range": "stddev: 0.000007573057855999414",
            "extra": "mean: 1.3862985324859909 msec\nrounds: 646"
          }
        ]
      }
    ]
  }
}