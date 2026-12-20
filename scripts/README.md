# Scripts

Run these from the project's root folder, with [the node set up](../README.md#install-and-set-up).

## `check_core.py`

**When to use it:** you changed or rebuilt [the C++ core](../core/README.md) and want to know its tables still match Python's, on your node's real blocks.

```bash
scripts/check_core.py                                              # 200 blocks, spread over the whole chain
scripts/check_core.py --count 1000 --blocks-dir /mnt/node/blocks
```

It ends with `200 of 200 blocks match` and exit code 0, or lists the blocks that differ. It needs the node's block files on this machine.

## `mempool_live.py`

**When to use it:** you want to watch the mempool in the terminal: its size, fee rates and health, the node's fee estimates, and the latest blocks.

```bash
scripts/mempool_live.py                  # redraws every second, Ctrl+C to stop
scripts/mempool_live.py --interval 5
```
