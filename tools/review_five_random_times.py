"""Direction and time null for new DayTrade evaluations. Frozen local tape only.

Each path samples 980 different minute slots without replacement. Sampling across
the entire window removes the engine's intraday timing and daily frequency.
The sorted slots receive independent fair signs before account routing. Paired
cases share draws, not account states. No dispatch or broker code is involved.
"""
import argparse
from bisect import bisect_left
import json
import math
from pathlib import Path
import random
import time

from review_inputs import contract, load
import review_five_readiness as audit

COUNT = 980
TIME_SEED = 73_910_000
SIDE_SEED = 89_510_000
CASES = ("standard", "standardDelay", "friction")
MINUTE = audit.MINUTE


def slots(days, symbols, timestamps, arrays):
    """Require a complete same-contract decision, entry and delayed-entry minute."""
    stream = audit.base.RP.S
    valid = []
    for i, day in enumerate(days):
        midnight = audit.base.RP.pd.Timestamp(day, tz="America/New_York").value
        start = midnight - 360 * MINUTE
        (h, m), _ = stream._cuts(day)
        cutoff = midnight + (60*h + m) * MINUTE
        flat = stream.flat_ns(day)
        end = bisect_left(timestamps, flat)
        if end == len(timestamps) or timestamps[end] != flat:
            raise ValueError(f"Missing cutoff minute on {day}")
        instrument = contract(symbols[end])
        if not instrument.startswith("NQ"):
            raise ValueError(f"Unexpected contract on {day}")
        first = bisect_left(timestamps, start)
        for k in range(first + 1, bisect_left(timestamps, cutoff) - 1):
            t = timestamps[k]
            if timestamps[k-1] != t-MINUTE or timestamps[k+1] != t+MINUTE:
                continue
            if any(contract(symbols[j]) != instrument for j in (k-1, k, k+1)):
                continue
            if any(not math.isfinite(a[j]) or a[j] <= 0 for a in arrays for j in (k-1, k, k+1)):
                continue
            valid.append((i, t, k, flat))
    return valid


def schedule(pool, days, delay, index, count=COUNT):
    rng = random.Random(TIME_SEED + index)
    signs = random.Random(SIDE_SEED + index)
    days_out = [[] for _ in range(days)]
    chosen = sorted(rng.sample(range(len(pool)), count))
    for ordinal, pos in enumerate(chosen):
        day, t, k, flat = pool[pos]
        side = 1 if signs.getrandbits(1) else -1
        days_out[day].append((t + delay*MINUTE, ordinal, k + delay, flat, side))
    return days_out


def run(name, sizes, runs, out):
    start = time.monotonic()
    case = audit.CASES[name]
    sim = audit.Simulation(case)
    if case.strict or len(sim.days) != 101 or sim.signal_count != COUNT:
        raise ValueError("Review assumptions or tape changed")
    _, _, bars, timestamps, arrays = load()
    pool = slots(sim.days, bars.symbol, timestamps, arrays)
    print(name, "eligible minutes", len(pool), "paths", runs, flush=True)
    for size in sizes:
        def paths():
            for i in range(runs):
                sim.sessions = schedule(pool, len(sim.days), case.delay, i)
                yield sim.run(size)
        summary = audit.aggregate(paths())
        path = out / f"randomTimes-{name}-{size}.json"
        path.write_text(json.dumps(summary, allow_nan=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(path.name, "net", summary["net"]["mean"], "p99", summary["peak"]["p99"],
              "elapsed", round(time.monotonic()-start, 1), flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("case", choices=CASES)
    cli.add_argument("--each", type=int, nargs="+", choices=(1, 4, 5), default=[5, 4, 1])
    cli.add_argument("--runs", type=int, default=5000)
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    if not 1 <= args.runs <= 1_000_000 or not args.out.is_dir():
        cli.error("Supply a positive run count up to one million and an existing output folder")
    run(args.case, args.each, args.runs, args.out)
