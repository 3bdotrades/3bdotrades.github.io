"""Frozen common Engine 4 session set, with no reliance on a running order bot."""
from __future__ import annotations
import csv
import hashlib
import os
import random
import sys
from bisect import bisect_left
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
WIP = Path(os.environ.get("REVIEW_WIP", ROOT.parent / "trade-alerts-wip"))
HISTORY = Path(os.environ.get("E4_HISTORY", "D:/Engine4Signals/history/signals_history.csv"))
sys.path.insert(0, str(WIP / "out/day_plan_replay"))
import replay as RP

FIRST, LAST = "2026-07-13", "2026-12-14"
# The upstream archive documents these dates as gaps, not zero activity.
GAPS = {"2026-10-13", "2026-10-14", "2026-10-15", "2026-12-11"}
AUDIT = {}


def contract(value):
    """Normalize the two vendor formats, e.g. NQU6 and NQ 09-26."""
    value = str(value).strip()
    if value.startswith("NQ ") and len(value) == 8:
        month, year = value[3:].split("-")
        return "NQ" + "FGHJKMNQUVXZ"[int(month)-1] + year[-1]
    return value


def block_indices(n, runs, seed=4242601, width=5):
    """Moving-block bootstrap. Consecutive sessions stay together within blocks."""
    if n < width or width < 1:
        raise ValueError("invalid block length")
    rng = random.Random(seed)
    for _ in range(runs):
        indices = []
        while len(indices) < n:
            start = rng.randrange(n - width + 1)
            indices.extend(range(start, start + width))
        yield indices[:n]


def unique(rows, counts):
    """Apply the relay duplicate policy, then abstain on contradictory directions."""
    minutes = defaultdict(dict)
    for g in rows:
        at = minutes[g["fill"]]
        if g["side"] in at:
            counts["duplicates"] += 1
        else:
            at[g["side"]] = g
    out = []
    for _, sides in sorted(minutes.items()):
        if len(sides) != 1:
            counts["conflicting"] += len(sides)
        else:
            out.extend(sides.values())
    return out


@lru_cache(maxsize=1)
def load():
    import json
    calendar = json.loads((WIP / "out/signals_day/signals_day.json").read_text(encoding="utf8"))
    if not calendar.get("status","").startswith("ok") or calendar.get("last","") < LAST:
        raise ValueError("Trading calendar unavailable or incomplete")
    days = sorted(d for d in calendar["per_day"] if FIRST <= d <= LAST and d not in GAPS)
    if not days or days[0] != FIRST or days[-1] != LAST:
        raise ValueError("Replay window changed")
    B = RP.S.load_bars(LAST)
    ts = np.asarray(B.ts, dtype=np.int64).tolist()
    if any(a >= b for a,b in zip(ts, ts[1:])):
        raise ValueError("duplicate or unsorted minute bars")
    gos = {d: [] for d in days}
    counts = Counter()
    with HISTORY.open(encoding="utf-8-sig", newline="") as src:
        for row in csv.DictReader(src):
            # Entry time (not the preceding decision bar) decides the trading date.
            if not "2026-07-12" <= row["ts_et"][:10] <= LAST:
                continue
            t = pd.Timestamp(row["ts_utc"])
            day = RP.S.trading_day(t)
            if not FIRST <= day <= LAST:
                continue
            counts["raw"] += 1
            if day not in gos:
                counts["offCalendar"] += 1
                continue
            if RP.S.entry_block(t):
                counts["cutoff"] += 1
                continue
            idx = bisect_left(ts, t.value)
            fl = RP.S.flat_ns(day)
            if idx >= len(ts) or ts[idx] != t.value or t.value >= fl:
                counts["noExactBar"] += 1
                continue
            if contract(row["contract"]) != contract(B.symbol[idx]):
                counts["contractMismatch"] += 1
                continue
            side = {"long":1,"short":-1}[row["side"]]
            gos[day].append(dict(id="E4:"+row["id"], e=idx, fill=ts[idx], fl=fl,
                                 bar=row["signal_bar_utc"], side=side, tgt=float(row["tgt_pts"])))
    for d in days:
        gos[d] = unique(gos[d], counts)
    counts["accepted"] = sum(map(len,gos.values()))
    if not counts["accepted"] or counts["raw"] * 2 != sum(counts.values()):
        raise ValueError("Signal accounting failed")
    arr = tuple(np.asarray(a, dtype=float).tolist() for a in (B.o, B.h, B.l, B.c))
    digest = hashlib.sha256()
    for d in days:
        digest.update((d+"\n").encode())
        for g in gos[d]:
            digest.update(f"{g['fill']},{g['side']}\n".encode())
    for ar in (B.ts, B.o, B.h, B.l, B.c):
        digest.update(np.ascontiguousarray(ar).tobytes())
    AUDIT.update(counts=dict(counts), first=days[0], last=days[-1], days=len(days),
                 activeDays=sum(bool(gos[d]) for d in days), inputHash=digest.hexdigest())
    return days, gos, B, ts, arr


if __name__ == "__main__":
    load()
    print(AUDIT)
