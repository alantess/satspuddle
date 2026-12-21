"""Benchmark the backfill over workers and jobs, with and without the GIL, and chart it.

Runs ``examples/store_blocks.py backfill`` on the same blocks into a fresh folder each time
(so nothing is skipped), after one warm-up pass that loads the blocks into the node's page
cache. Processes scale on any build; threads only run our code in parallel on a
free-threaded Python. Results go to docs/backfill.json, the chart to docs/backfill.png.

Typical usage example:

    uv run python benchmarks/backfill_chart.py --gil /path/to/python3.14 --nogil /path/to/python3.14t
    uv run python benchmarks/backfill_chart.py --plot  # redraw from docs/backfill.json
"""

import argparse
import json
import os
import platform
import re
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

import anyio
import matplotlib.pyplot as plt
import psutil

from satspuddle.utils.rpc import AsyncBitcoinRPC, RPCConfig

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "examples" / "store_blocks.py"
RESULTS = REPO / "docs" / "backfill.json"
CHART = REPO / "docs" / "backfill.png"
RATE = re.compile(r"\(([\d.]+) blocks/s")

MODES = {  # results key -> (interpreter, flag); the order fixes each mode's color
    "processes (GIL)": ("gil", "--procs"),
    "threads (GIL)": ("gil", "--threads"),
    "threads (free-threaded)": ("nogil", "--threads"),
}
JOB_MODES = ("processes (GIL)", "threads (free-threaded)")  # GIL threads: flat, and slow to run
WORKERS = (1, 2, 4, 8, 16)
JOBS = (1, 2, 4, 8, 16)
BASE_JOBS, BASE_WORKERS = 4, 8

# Dark theme; series colors are the dataviz reference palette's dark steps, validated on
# the surface (CVD and normal-vision separation, contrast).
SURFACE, TEXT, TEXT_2, GRID = "#191919", "#efefef", "#9c9c9c", "#2e2e2e"
COLORS = ("#338ced", "#e76624", "#00a888")


def backfill(python: str, flag: str, workers: int, jobs: int, start: int, end: int) -> float:
    """One backfill into an empty folder; returns blocks per second."""
    with tempfile.TemporaryDirectory() as root:
        args = [python, SCRIPT, "backfill", start, end, root, flag, workers, "--jobs", jobs]
        cmd = list(map(str, args))
        done = subprocess.run(cmd, check=False, capture_output=True, text=True, cwd=REPO)
    if done.returncode != 0:
        raise RuntimeError(f"backfill failed: {' '.join(cmd)}\n{done.stderr[-3000:]}")
    out = done.stdout
    if (match := RATE.search(out)) is None:
        raise RuntimeError(f"no rate in the backfill output:\n{out}")
    return float(match.group(1))


def python_version(python: str) -> str:
    code = "import sys; print(sys.version.split()[0] + ('' if sys._is_gil_enabled() else 't'))"
    out = subprocess.run([python, "-c", code], capture_output=True, text=True, check=True)
    return out.stdout.strip()


def machine(pythons: dict[str, str], start: int, end: int) -> dict[str, str]:
    cpu = next(
        (line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
         if line.startswith("model name")),
        platform.processor(),
    )  # fmt: skip

    cfg = RPCConfig.from_env()
    where = "same machine" if cfg.host in ("127.0.0.1", "localhost", "::1") else "over the LAN"

    async def node_version() -> str:
        async with AsyncBitcoinRPC(cfg) as rpc:
            return (await rpc.call("getnetworkinfo"))["subversion"].strip("/").replace(":", " ")

    return {
        "cpu": f"{cpu} ({psutil.cpu_count(logical=False)} cores / {os.cpu_count()} threads)",
        "ram": f"{psutil.virtual_memory().total / 2**30:.0f} GiB RAM",
        "node": f"Bitcoin Core {anyio.run(node_version).split()[-1]}, {where}",
        "gil_python": python_version(pythons["gil"]),
        "nogil_python": python_version(pythons["nogil"]),
        "blocks": f"blocks {start:,}–{end:,}",
        "date": time.strftime("%Y-%m-%d"),
    }


def run_all(pythons: dict[str, str], start: int, end: int, repeat: int) -> dict:
    """Run every configuration repeat times; returns medians with the machine description."""
    print("warm-up (loads the blocks into the node's page cache)")
    backfill(pythons["gil"], "--procs", 16, BASE_JOBS, start, end)
    configs = [(mode, workers, BASE_JOBS) for mode in MODES for workers in WORKERS]
    configs += [(m, BASE_WORKERS, j) for m in JOB_MODES for j in JOBS if j != BASE_JOBS]
    runs = []
    for mode, workers, jobs in configs:
        interpreter, flag = MODES[mode]
        rates = [
            backfill(pythons[interpreter], flag, workers, jobs, start, end) for _ in range(repeat)
        ]
        rate = statistics.median(rates)
        spread = f"{min(rates):.1f}–{max(rates):.1f}"
        print(f"{mode:<24} workers {workers:>2}  jobs {jobs:>2}  {rate:6.1f} blocks/s ({spread})")
        runs.append({"mode": mode, "workers": workers, "jobs": jobs, "blocks_per_s": rate,
                     "rates": rates})  # fmt: skip
    return {"machine": machine(pythons, start, end), "repeat": repeat, "runs": runs}


def plot(results: dict, path: Path) -> None:
    """Throughput vs workers (left) and vs blocks in flight per worker (right)."""
    plt.rcParams.update({
        "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE,
        "text.color": TEXT, "axes.labelcolor": TEXT_2, "xtick.color": TEXT_2,
        "ytick.color": TEXT_2, "axes.edgecolor": GRID, "font.size": 11,
    })  # fmt: skip
    fig, axes = plt.subplots(1, 2, figsize=(13, 5.6), sharey=True)
    panels = (
        (axes[0], "workers", {"jobs": BASE_JOBS}, MODES, f"Workers ({BASE_JOBS} blocks in flight each)"),
        (axes[1], "jobs", {"workers": BASE_WORKERS}, JOB_MODES, f"Blocks in flight per worker ({BASE_WORKERS} workers)"),
    )  # fmt: skip
    m = results["machine"]
    pythons = {
        "gil": f"Python {m['gil_python']}, with GIL",
        "nogil": f"Python {m['nogil_python']}, no GIL",
    }
    for ax, x_key, fixed, modes, xlabel in panels:
        for mode in modes:
            points = sorted(
                (run[x_key], run["blocks_per_s"])
                for run in results["runs"]
                if run["mode"] == mode and all(run[k] == v for k, v in fixed.items())
            )
            xs, ys = zip(*points, strict=True)
            color = COLORS[list(MODES).index(mode)]  # color follows the mode in both panels
            interpreter, flag = MODES[mode]
            label = f"{flag[2:]:<8} {pythons[interpreter]}"  # e.g. "procs  Python 3.14, with GIL"
            ax.plot(xs, ys, color=color, lw=2, marker="o", ms=8, mec=SURFACE, mew=2, label=label)
            ax.annotate(f"{ys[-1]:.0f}", (xs[-1], ys[-1]), xytext=(9, 0),
                        textcoords="offset points", va="center", color=TEXT)  # fmt: skip
        ax.set_xscale("log", base=2)
        ticks = WORKERS if x_key == "workers" else JOBS
        ax.set_xticks(ticks, labels=[str(tick) for tick in ticks])
        ax.set_xlim(0.8, 22)
        ax.set_xlabel(xlabel)
        ax.grid(color=GRID, lw=1)
        ax.set_axisbelow(True)
        ax.tick_params(length=0)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
    axes[0].set_ylabel("blocks / s")
    axes[0].set_ylim(bottom=0)
    axes[0].legend(loc="upper left", labelcolor=TEXT, prop={"family": "monospace"},
                   facecolor=SURFACE, edgecolor=SURFACE, framealpha=1)  # fmt: skip
    fig.suptitle(f"Backfill throughput, {m['blocks']}", x=0.06, y=0.975, ha="left", fontsize=15)
    fig.text(0.06, 0.905, f"--procs scales on any Python; --threads scales only without the GIL"
             f" (Python {m['nogil_python']}). With the GIL, more threads is slower.",
             color=TEXT_2, fontsize=10.5)  # fmt: skip
    versions = f"Python {m['gil_python']} (with GIL) / {m['nogil_python']} (free-threaded)"
    caption = " · ".join((m["cpu"], m["ram"], m["node"], versions, m["date"]))
    note = f"REST fetch, median of {results['repeat']} runs per point, higher is better."
    fig.text(0.06, 0.015, f"{caption}\n{note}", color=TEXT_2, fontsize=9)
    fig.tight_layout(rect=(0.03, 0.07, 1, 0.93))
    path.parent.mkdir(exist_ok=True)
    fig.savefig(path, dpi=150)
    print(f"chart: {path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark the backfill and chart it.")
    parser.add_argument("--gil", help="a Python with the GIL, with this project installed")
    parser.add_argument("--nogil", help="a free-threaded Python, with this project installed")
    parser.add_argument("--start", type=int, default=840_000)
    parser.add_argument("--count", type=int, default=1_000)
    parser.add_argument("--repeat", type=int, default=3, help="runs per point (median)")
    parser.add_argument("--plot", action="store_true", help=f"only redraw from {RESULTS.name}")
    args = parser.parse_args()
    if not args.plot:
        if not (args.gil and args.nogil):
            parser.error("--gil and --nogil are required unless --plot")
        pythons = {"gil": args.gil, "nogil": args.nogil}
        results = run_all(pythons, args.start, args.start + args.count - 1, args.repeat)
        RESULTS.parent.mkdir(exist_ok=True)
        RESULTS.write_text(json.dumps(results, indent=1))
    plot(json.loads(RESULTS.read_text()), CHART)


if __name__ == "__main__":
    main()
