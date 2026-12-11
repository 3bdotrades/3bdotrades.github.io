"""Export a private, time-aligned CME input for the Perps optimizer."""

import argparse
from collections import defaultdict
import json
from pathlib import Path
import sys

import pandas as pd


def export(source_dir, output, last_day, vest_file):
    sys.path.insert(0, str(source_dir.resolve()))
    import streams15 as source

    source.BARS_PQ = source_dir / "data" / "bars_from_2026-07-12T22Z.parquet"
    first_day = source.FIRST_DAY
    bars = source.load_bars(last_day)
    entries = source.load_entries(first_day, last_day)
    market = defaultdict(list)
    clock = pd.to_datetime(bars.ts, utc=True).tz_convert(source.NY)
    for i, local in enumerate(clock):
        date = local.date().isoformat()
        minute = local.hour * 60 + local.minute
        if local.dayofweek < 5 and 2 * 60 <= minute < 16 * 60:
            market[date].append([int(bars.ts[i]) // 1_000_000, minute, *map(float, (
                bars.o[i], bars.h[i], bars.l[i], bars.c[i],
            ))])

    signals = defaultdict(list)
    for row in entries[entries.takeable].itertuples(index=False):
        earliest = row.bar_ts + pd.Timedelta(minutes=1)
        # An order cannot use the open of a minute that has already started.
        if row.source == "live":
            if not isinstance(row.sent_at, str):
                continue
            earliest = max(earliest, pd.Timestamp(row.sent_at)).ceil("min")
        local = earliest.tz_convert(source.NY)
        minute = local.hour * 60 + local.minute
        cutoff = 12 * 60 if row.day in source.EARLY_CLOSE else 14 * 60 + 30
        if row.day == local.date().isoformat() and 2 * 60 <= minute < cutoff:
            signals[row.day].append([row.engine, int(row.side), earliest.value // 1_000_000, row.source])

    sessions = []
    for date, day_bars in sorted(market.items()):
        flat = 12 * 60 + 45 if date in source.EARLY_CLOSE else 15 * 60 + 30
        by_time = {bar[0]: i for i, bar in enumerate(day_bars)}
        if day_bars[-1][1] < flat:
            continue
        eligible = [signal for signal in signals[date] if signal[2] in by_time]
        eligible.sort(key=lambda signal: (signal[2], signal[0]))
        sessions.append({"date": date, "flat": flat, "bars": day_bars, "signals": eligible})

    matched = {"cme": [], "vest": []}
    if vest_file:
        payload = json.loads(vest_file.read_text(encoding="utf-8"))
        vest = {int(row[0]): row[1:5] for row in (payload["rows"] if isinstance(payload, dict) else payload)}
        for day in sessions:
            cme_bars = day["bars"]
            common_bars = [bar for bar in cme_bars if bar[0] in vest]
            if len(common_bars) < .95 * len(cme_bars):
                continue
            timestamps = {bar[0] for bar in common_bars}
            common_signals = [signal for signal in day["signals"] if signal[2] in timestamps]
            if not common_signals:
                continue
            matched["cme"].append({**day, "signals": common_signals})
            matched["vest"].append({**day, "signals": common_signals, "bars": [
                [stamp, minute, *vest[stamp]] for stamp, minute, *_ in common_bars
            ]})

    assert sessions and sessions[-1]["date"] == last_day, "Missing complete final CME session"
    output.write_text(json.dumps({"sessions": sessions, "matched": matched}, separators=(",", ":")), encoding="utf-8")
    print(f"{len(sessions)} CME sessions, {sum(len(day['signals']) for day in sessions)} eligible alerts")
    print(f"{len(matched['vest'])} paired Vest sessions")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Directory containing streams15.py and data/")
    parser.add_argument("output", type=Path, help="Private temporary JSON path")
    parser.add_argument("--last-day", required=True)
    parser.add_argument("--vest", type=Path)
    args = parser.parse_args()
    export(args.source, args.output, args.last_day, args.vest)
