"""Read-only reconstruction of the two complete NQ March 2027 sessions after review.

Run with -B. Uses local files only and emits a JSON report to stdout. Entry timing
and fills are hypothetical. There is no account, execution or connection interface.
"""
from collections import Counter
from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

import review_five as model

SOURCE = Path("D:/Engine4Signals/data")
NY = ZoneInfo("America/New_York")
DAYS = ("2026-12-15", "2026-12-16")
CONTRACT = "NQ 03-27"
MINUTE = timedelta(minutes=1)


def stamp(value):
    t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if not t.tzinfo:
        raise ValueError("Timezone missing")
    return t.astimezone(timezone.utc)


def ns(t):
    return int(t.timestamp()) * 1_000_000_000


def session(day):
    midnight = datetime.fromisoformat(day).replace(tzinfo=NY)
    return midnight - timedelta(hours=6), midnight + timedelta(hours=15, minutes=30)


def rows(path):
    with path.open("rb") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def read_bars(records, expected):
    bars, delayed = {}, []
    early = 0
    for r in records:
        t = stamp(r["bar"])
        if t not in expected:
            continue
        prices = tuple(float(r[k]) for k in "ohlc")
        o, h, l, c = prices
        if (r["instrument"] != CONTRACT or not all(math.isfinite(v) and v > 0 and v*4 == int(v*4)
                                                   for v in prices) or not l <= min(o, c) <= max(o, c) <= h):
            raise ValueError(f"Invalid NQ minute {t}")
        if t in bars:
            if prices != bars[t]:
                raise ValueError(f"Conflicting NQ minute {t}")
            continue
        bars[t] = prices
        age = (stamp(r["written_at"]) - t - MINUTE).total_seconds()
        if age < -1:
            early += 1
        if age > 20 or r.get("hist"):
            delayed.append({"bar": t.isoformat(), "writeLagSec": round(age, 3)})
    missing = sorted(expected - bars.keys())
    if missing:
        raise ValueError(f"Missing {len(missing)} NQ minutes starting {missing[0]}")
    return bars, delayed, early


def select(records, indices):
    selected, counts = {}, Counter()
    for r in records:
        if r.get("type") != "OPEN":
            continue
        t = stamp(r["ts_utc"])
        day = (t.astimezone(NY) + timedelta(hours=6)).date().isoformat()
        if day not in DAYS:
            continue
        counts["open"] += 1
        if r["contract"] != CONTRACT or t.second or t.microsecond:
            raise ValueError(f"Unexpected contract or entry time at {t}")
        start, flat = session(day)
        if t < start or t >= flat - timedelta(hours=1):
            counts["cutoff"] += 1
            continue
        side = {"long": 1, "short": -1}[r["side"]]
        lag = float(r["late_s"])
        if not math.isfinite(lag) or not -1 <= lag <= 20:
            counts["staleOrEarly"] += 1
            continue
        if t in selected:
            if selected[t]["side"] != side:
                raise ValueError(f"Conflicting directions at {t}")
            counts["duplicates"] += 1
            continue
        selected[t] = dict(day=day, e=indices[t], fill=ns(t), fl=ns(flat), side=side, lag=lag)
    gos = {day: [] for day in DAYS}
    for t in sorted(selected):
        gos[selected[t]["day"]].append(selected[t])
    if any(not values for values in gos.values()):
        raise ValueError("No eligible signals on a required day")
    counts["eligible"] = len(selected)
    counts.setdefault("staleOrEarly", 0)
    return gos, dict(counts)


def list_only(sizes, credits):
    if credits:
        raise ValueError("Unexpected credits")
    return sum(model.LIST[size] for size in sizes) * 100, 0


def replay(gos, bars, copies):
    times = sorted(bars)
    values = list(zip(*(bars[t] for t in times)))
    sizes = (25,) * copies + (50,) * copies
    # Two consecutive open weekdays. No gaps, funding or payouts can occur.
    sim = model.Replay(DAYS, gos, list(map(ns, times)), values, sizes=sizes, settlement_calendar=False)
    lookup = {g["e"]: g for group in gos.values() for g in group}
    outcomes = []
    next_seat = Counter()
    records = [model.FRESH] * len(sizes)
    walk = sim.walk

    def audit(entry, flat, side, stop, target):
        g = lookup[entry]
        day = g["day"]
        seat = next_seat[day]
        next_seat[day] += 1
        size = sizes[seat]
        qty, limit, goal, whole, contract = model.bracket("eval", size, records[seat])
        if (limit, goal) != (stop, target) or not whole:
            raise ValueError("Unexpected evaluation bracket")
        points, reason, exit_ns = walk(entry, flat, side, stop, target)
        if exit_ns is None:
            raise ValueError("Missing exit")
        # The review walker resolves tied OHLC touches stop-first. This check
        # deliberately withholds results if intraminute ordering is unknown.
        price = side * values[0][entry] + model.RP.TICK
        offset = (exit_ns - g["fill"]) // model.GAP_NS
        exit_time = times[entry + offset]
        _, high, low, _ = bars[exit_time]
        if min(side*low, side*high) <= price-stop and max(side*low, side*high) >= price+target:
            raise ValueError(f"Ambiguous two-sided touch at {exit_time}")
        status, record = model.transition("eval", size, records[seat], qty, points, whole and reason == "stop", contract)
        records[seat] = record
        outcomes.append(dict(day=day, seat=seat+1, size=size, qty=qty,
                             entry=times[entry].isoformat(), exitBar=exit_time.isoformat(),
                             side=side, signalLagSec=g["lag"], outcome=reason, status=status,
                             days=int(dict(record)["days"]) if status != "lost" else None))
        return points, reason, exit_ns

    sim.walk = audit
    with patch.object(model, "buy_batch", list_only), patch.object(model, "CREDIT", {25: 0, 50: 0}):
        result = sim.run(2)
    failures = sum(t["status"] == "lost" for t in outcomes)
    if result["passes"] or result["paid"] or result["trades"] != len(outcomes):
        raise ValueError("Unexpected two-session ledger")
    return dict(initial=len(sizes), replacements=result["evals"]-len(sizes), failed=failures,
                remaining=result["evals"]-failures, traded=len(outcomes), passes=result["passes"],
                opening=result["firstBuy"], fees=result["fees"], netCash=result["net"],
                entryMinuteExits=sum(t["entry"] == t["exitBar"] for t in outcomes),
                nextMinuteEntries=sum(stamp(t["entry"]) == stamp(prev["exitBar"]) + MINUTE
                                      for prev, t in zip(outcomes, outcomes[1:])),
                wins=result["evalWins"], losses=result["evalLosses"], trades=outcomes)


def build():
    health = json.loads((SOURCE / "health.json").read_bytes())
    folder = Path(health["bars_path"]) / "nt_bars_NQ_03-27"
    if not folder.is_relative_to(Path("C:/TradingEngine")) or ".." in folder.parts:
        raise ValueError("Unexpected archive path")
    if health["contract"] != CONTRACT or stamp(health["last_bar_utc"]) < session(DAYS[-1])[1]:
        raise ValueError("Wrong contract or stale bar coverage")
    expected = set()
    for day in DAYS:
        start, end = session(day)
        expected.update((start + k*MINUTE).astimezone(timezone.utc) for k in range((end-start)//MINUTE + 1))
    files = sorted({folder / t.strftime("NQ_1m_%Y%m%d.jsonl") for t in expected})
    bars, delayed, early = read_bars((r for f in files for r in rows(f)), expected)
    gos, counts = select(rows(SOURCE / "signals.jsonl"), {t: i for i, t in enumerate(sorted(bars))})
    cases = {"oneEach": replay(gos, bars, 1), "fourEach": replay(gos, bars, 4),
             "fiveEach": replay(gos, bars, 5)}
    from review_five_readiness import Simulation, CASES
    times=sorted(bars)
    dataset=(DAYS,gos,list(map(ns,times)),list(zip(*(bars[t] for t in times))))
    for key in ('reference','standard','strictDelay'):
        sim=Simulation(CASES[key],forward=dataset)
        for n,case in zip((1,4,5), cases.values(), strict=True):
            result=sim.run(n)
            if key=='reference':
                if result['trades']!=case['traded'] or result['fees']!=case['fees']:
                    raise ValueError('Forward baseline mismatch')
            else:
                case[key]=result
    for case in cases.values():
        case["delayedBarsInTrades"] = sum(any(t["entry"] <= b["bar"] <= t["exitBar"]
                                             for t in case["trades"]) for b in delayed)
    return dict(mode="Reconstructed paper only", days=DAYS, contract=CONTRACT, counts=counts,
                eligibleByDay={d: len(g) for d, g in gos.items()}, completeMinutes=len(bars),
                delayedOver20sOrBackfilled=delayed, writtenOver1sEarly=early, missingMinutes=0,
                assumptions="Historical review conventions. Entry minute open plus one adverse tick, signal delivery lag excluded from fills. Entry-minute exits and next-minute entries lack precise intrabar timing. List prices with no credits or discounts. Failed evaluations replaced next session. No actual fills or account activity.",
                **cases)


if __name__ == "__main__":
    try:
        print(json.dumps(build(), indent=2, allow_nan=False))
    except (OSError, KeyError, TypeError, ValueError) as error:
        print(json.dumps({"mode": "Reconstructed paper only", "blocked": str(error)}))
        raise SystemExit(1)
