"""Replay G1 and V2 entry books on historical bars and export aggregate outcomes.

The market replay measures bracket outcomes. Fleet cash also depends on the
accounts available for each entry, actual purchases, and payout decisions.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import date
from importlib import import_module
import json
from pathlib import Path
import sys

import pandas as pd


def read_jsonl(path):
    with path.open(encoding="utf-8-sig") as source:
        for line in source:
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue  # The live append-only file can end with a partial line.


def v2_rows(streams, project, first, last, historical_through):
    historical = streams.REPLAY / "v2_gos.jsonl"
    output = [
        row for row in read_jsonl(historical)
        if not row.get("backlog") and first <= row["day"] <= min(last, historical_through)
    ]
    if last <= historical_through:
        return output, dict(live=0, matched=0, unmatched=0)

    sys.path.insert(0, str(project))
    watcher = import_module("trade_alerts.v2")
    store = watcher.BarStore()
    latest = pd.Timestamp(f"{last} 17:00", tz=streams.NY).tz_convert("UTC")
    earliest = pd.Timestamp(f"{historical_through} 00:00", tz=streams.NY).tz_convert("UTC")
    hours = int((latest - earliest) / pd.Timedelta(hours=1)) + watcher.WINDOW_H
    bars = store.frame(latest, hours)
    intents = {}
    for row in read_jsonl(project / "out" / "intents_v2.jsonl"):
        day = streams.trading_day(row["bar"])
        if first <= day <= last and day > historical_through:
            intents.setdefault(row["id"], row)

    results = {}
    unmatched = 0
    for row in intents.values():
        bar = pd.Timestamp(row["bar"])
        first_cut = bar + pd.Timedelta(minutes=1)
        last_cut = min(first_cut + pd.Timedelta(minutes=2), pd.Timestamp(row["sent_at"]).floor("min"))
        day = streams.trading_day(bar)
        match = None
        for cutoff in pd.date_range(first_cut, max(first_cut, last_cut), freq="min"):
            if cutoff not in results:
                start = cutoff - pd.Timedelta(hours=watcher.WINDOW_H)
                closed = bars.loc[start:cutoff - pd.Timedelta(minutes=1)]
                results[cutoff] = watcher.signals(closed, day)
            exact = [
                signal for signal in results[cutoff]
                if pd.Timestamp(signal["bar"]) == bar and signal["side"] == row["side"]
                and signal["type"] == row["type"] and signal["stop_pt"] == row["stop_pts"]
            ]
            if exact and len({signal["book"] for signal in exact}) == 1:
                match = exact[0]
                break
        if match is None:
            unmatched += 1
        else:
            output.append({**match, "day": day})
    return output, dict(live=len(intents), matched=len(intents) - unmatched, unmatched=unmatched)


def g1_brackets(row, streams):
    stop = float(row.stop_pts)
    if row.lane == "EVAL_STD":
        yield "eval", stop, float(row.tgt_pts), None, None
        yield "evalTradeify", stop, streams.tick(1.21 * stop), None, None
        yield "fundedNextEval", 25, 49.75, 10, 6
        yield "ftmoProEval", 40, 74.75, 10, 5.76
        yield "mffRapidEval", 25, 44.75, 10, 5.76
    elif row.lane == "NF":
        yield "fundedFresh", stop, streams.tick(4 * stop), None, None
        yield "fundedRetry", stop, streams.tick(5 * stop), None, None
        yield "fundedTradeifyFresh", stop, streams.tick(5 * stop), None, None
        yield "fundedTradeifyRetry", stop, streams.tick(6 * stop), None, None
        yield "fundedTopstep6k", 24.5, 150, 20, None
    elif row.lane == "WD":
        yield "flip50WD", 15, 16, 5, 7.5
        yield "flip25WD", 15, 10.75, 5, 7.5
        yield "flipBenchmark200WD", 15, 10.5, 10, 5


def v2_brackets(row, streams):
    stop = float(row["stop_pt"])
    if row["book"] == "funded":
        yield "fundedFresh", stop, streams.tick(5 * stop), None, None
        yield "fundedRetry", stop, streams.tick(6 * stop), None, None
        yield "fundedStandardFresh", stop, streams.tick(4 * stop), None, None
        yield "fundedStandardRetry", stop, streams.tick(5 * stop), None, None
        yield "fundedTopstep6k", 24.5, 150, 20, None
        yield "evalFallback", stop, streams.tick(1.52 * stop), None, None
        yield "evalTradeifyFallback", stop, streams.tick(1.21 * stop), None, None
    elif row["book"] in {"eval", "eval-wide"}:
        yield "eval", stop, streams.tick(1.52 * stop), None, None
        yield "evalTradeify", stop, streams.tick(1.21 * stop), None, None
        yield "fundedNextEval", 25, 49.75, 10, 6
        yield "ftmoProEval", 40, 74.75, 10, 5.76
        yield "mffRapidEval", 25, 44.75, 10, 5.76


def market_outcomes(streams, bars, candidates, slip_ticks):
    settled = defaultdict(list)
    exclusions = Counter()
    seen = set()
    for day, bar, side, kind, stop, target, micros, fee in candidates:
        if day in streams.ROLL_DAYS:
            exclusions["roll_day"] += 1
            continue
        key = (pd.Timestamp(bar), side, kind, stop, target)
        if key in seen:
            continue
        seen.add(key)
        # Risk per normal 50K main-book shot is approximately $1,000.
        micros = micros or round(1000 / (2 * stop))
        trade, reason = streams.walk(bars, bar, side, stop, target, micros, slip_ticks)
        if trade is None:
            exclusions["entry_cutoff" if reason.startswith("signal bar") else reason] += 1
            continue
        if pd.Timestamp(trade["fill_ts"]) != pd.Timestamp(bar) + pd.Timedelta(minutes=1):
            exclusions["missing_fill_minute"] += 1
            continue
        if fee is not None:
            trade["usd"] = trade["pm"] * micros - fee
        settled[kind].append(trade)
    return settled, dict(exclusions)


def displacement_outcomes(streams, bars, days, engine, slip_ticks):
    """Walk V2's DR/DP flip candidates with its 30-minute spacing and no overlap."""
    sys.path.insert(0, str(engine))
    displacement = import_module("strategies.flip5.live.displacement")
    frame = bars.frame().rename(columns={"open": "o", "high": "h", "low": "l", "close": "c"})
    frame.index = frame.index.tz_convert(streams.NY)
    frame["v"] = 1  # Displacement uses OHLC only.
    streams.ENTRY_CUT, streams.FLAT_CUT = (15, 54), (15, 55)
    streams.EARLY_ENTRY_CUT, streams.EARLY_FLAT_CUT = (12, 0), (12, 45)
    outcomes = defaultdict(list)
    minute = pd.Timedelta(minutes=1)
    for day in sorted(set(days) - streams.ROLL_DAYS):
        mid = pd.Timestamp(day, tz=streams.NY)
        signals = displacement.displacement_signals(frame.loc[mid - pd.Timedelta(days=2):mid + pd.Timedelta(hours=16)], day)
        for kind, target, micros, fee, minimum in (
            ("flip50Displacement", 16, 5, 7.5, 150),
            ("flip25Displacement", 10.75, 5, 7.5, 100),
            ("flipBenchmark200Displacement", 10.5, 10, 5, 200),
        ):
            next_entry = None
            for signal in sorted(signals, key=lambda row: pd.Timestamp(row["bar"])):
                stamp = pd.Timestamp(signal["bar"])
                if next_entry is not None and stamp < next_entry:
                    continue
                trade, _ = streams.walk(bars, stamp, signal["side"], 15, target, micros, slip_ticks)
                if trade is None or pd.Timestamp(trade["fill_ts"]) != stamp + minute:
                    continue
                fill, close = pd.Timestamp(trade["fill_ts"]), pd.Timestamp(trade["exit_ts"])
                next_entry = max(fill + pd.Timedelta(minutes=30), close + minute)
                trade["usd"] = trade["pm"] * micros - fee
                # Compare provider benchmark success. A time exit can still qualify.
                trade["reason"] = "target" if trade["usd"] >= minimum else "stop"
                outcomes[kind].append(trade)
    return outcomes


def summarize(trades):
    record = Counter(trade["reason"] for trade in trades)
    won, lost, flat = (record[key] for key in ("target", "stop", "flatten"))
    return {
        "won": won, "lost": lost, "flat": flat,
        "rate": won / (won + lost) if won + lost else None,
        "days": len({trade["day"] for trade in trades}),
        "modeledTradePnl": round(sum(trade["usd"] for trade in trades), 2),
    }


def statistics(settled, train_through):
    stages = {}
    for kind, trades in sorted(settled.items()):
        daily = defaultdict(list)
        for trade in sorted(trades, key=lambda trade: trade["fill_ts"]):
            daily[trade["day"]].append(trade)
        train = [trade for trade in trades if trade["day"] <= train_through]
        holdout = [trade for trade in trades if trade["day"] > train_through]
        stages[kind] = {
            "all": summarize(trades),
            "train": summarize(train),
            "holdout": summarize(holdout),
            "firstPerDay": summarize([day[0] for day in daily.values()]),
            "daily": {day: summarize(outcomes) for day, outcomes in sorted(daily.items())},
        }
    return stages


def g1_rows(streams, alerts, first, last):
    """Supplement the alerts mirror with producer files where its copies ended."""
    rows = streams.load_g1_rows(first, last)
    present = set(rows.day)
    sys.path.insert(0, str(alerts))
    watcher_config = import_module("trade_alerts.config")
    for path in sorted((watcher_config.G1_DATA / "signals").glob("signals_*.jsonl")):
        stamp = path.stem[-8:]
        day = f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}"
        if first <= day <= last and day not in present:
            supplement = pd.DataFrame(read_jsonl(path))
            if not supplement.empty:
                rows = pd.concat([rows, supplement.assign(day=day)], ignore_index=True)
    return rows


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--kit", type=Path, required=True, help="Directory containing streams15.py and its data")
    args.add_argument("--alerts", type=Path, required=True, help="Live watcher checkout, read only")
    args.add_argument("--engine", type=Path, required=True, help="Trading engine source containing strategies/flip5")
    args.add_argument("--first", type=date.fromisoformat, required=True)
    args.add_argument("--train-through", type=date.fromisoformat, required=True)
    args.add_argument("--last", type=date.fromisoformat, required=True)
    args.add_argument("--historical-through", type=date.fromisoformat, default=date(2026, 11, 10))
    args.add_argument("--slip-ticks", type=float, default=1)
    args.add_argument("--output", type=Path, required=True)
    config = args.parse_args()
    if not (config.first <= config.train_through < config.last and config.slip_ticks >= 0):
        args.error("Use a nonempty chronological training and holdout period and nonnegative slippage.")
    first, split, last = map(str, (config.first, config.train_through, config.last))
    sys.path.insert(0, str(config.kit))
    streams = import_module("streams15")
    streams.BARS_PQ = config.kit / "data" / "bars_from_2026-07-12T22Z.parquet"
    streams.LIVE_OUT = config.alerts / "out"
    bars = streams.load_bars(last)

    source_g1 = g1_rows(streams, config.alerts, first, last)
    g1 = (
        (row.day, row.bar, row.side, *stage)
        for row in source_g1.itertuples(index=False) for stage in g1_brackets(row, streams)
    )
    g1_out, g1_skips = market_outcomes(streams, bars, g1, config.slip_ticks)
    print("G1 market paths complete", flush=True)

    v2_input, v2_coverage = v2_rows(streams, config.alerts, first, last, str(config.historical_through))
    v2 = (
        (row["day"], row["bar"], row["side"], *stage)
        for row in v2_input for stage in v2_brackets(row, streams)
    )
    # Match the legacy V2 main-book 16:00 ET flatten. The last full minute starts at 15:59.
    streams.ENTRY_CUT, streams.FLAT_CUT = (16, 0), (15, 59)
    streams.EARLY_ENTRY_CUT, streams.EARLY_FLAT_CUT = (13, 0), (12, 59)
    v2_out, v2_skips = market_outcomes(streams, bars, v2, config.slip_ticks)
    v2_out.update(displacement_outcomes(streams, bars, [row["day"] for row in v2_input], config.engine, config.slip_ticks))
    result = {
        "first": first, "trainThrough": split, "last": last, "slipTicksPerMarketSide": config.slip_ticks,
        "g1": {"stages": statistics(g1_out, split), "exclusions": g1_skips},
        "v2": {"stages": statistics(v2_out, split), "exclusions": v2_skips, "liveBookRecovery": v2_coverage},
    }
    config.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    for fleet in ("g1", "v2"):
        print(f"{fleet.upper()} · {result[fleet]['exclusions']}")
        for kind, stage in result[fleet]["stages"].items():
            scores = " | ".join(
                f"{period} {row['won']}W/{row['lost']}L/{row['flat']}F"
                for period in ("train", "holdout", "all") if (row := stage[period])
            )
            print(f"  {kind:22s} {scores}")
    print("V2 live book recovery", v2_coverage)


if __name__ == "__main__":
    main()
