"""Export a private, time-aligned CME input for the Perps optimizer."""

import argparse
from collections import Counter, defaultdict
import json
from math import isfinite
from pathlib import Path
import re
import sys

import pandas as pd


def funded_entries(source, alert_project, last_day, audit, extra_g1_dir=None):
    """Read the funded book directly or recover it as of a logged V2 alert."""
    sys.path.insert(0, str(alert_project.resolve()))
    from trade_alerts import v2

    start_live = source.LIVE_FROM
    journal = alert_project / "out"
    day_end = pd.Timestamp(f"{last_day} 17:00", tz=source.NY).tz_convert("UTC")
    days = (pd.Timestamp(last_day) - pd.Timestamp(start_live)).days
    observed_bars = v2.BarStore().frame(day_end, hours=(days + 5) * 24)
    known_books = defaultdict(set)
    marker = re.compile(r"outbox: GO V2:(\S+?):([^:]+):([^:]+):([^:]+):([+-]?\d+) sent")
    for hit in marker.finditer((journal / "v2_alerts.log").read_text(encoding="utf-8", errors="replace")):
        bar, session, signal_type, book, side = hit.groups()
        known_books[pd.Timestamp(bar), signal_type, int(side)].add((session, book))

    for record in source._jsonl(source.REPLAY / "g1_days_final.jsonl"):
        if source.FIRST_DAY <= record["day"] < start_live:
            for row in record["signals"]:
                if row.get("book") == "funded" and row.get("lane") in {"NF", "ONF"}:
                    yield "G1", row, pd.Timestamp(row["bar"]) + pd.Timedelta(minutes=1), "replay"
    g1_files = {log.stem: log for log in (journal / "g1").glob("signals_*.jsonl")}
    if extra_g1_dir:
        for log in extra_g1_dir.glob("signals_*.jsonl"):
            g1_files.setdefault(log.stem, log)
    for log in sorted(g1_files.values(), key=lambda file: file.stem):
        date = log.stem[-8:]
        if not start_live.replace("-", "") <= date <= last_day.replace("-", ""):
            continue
        for row in source._jsonl(log):
            if row.get("book") != "funded" or row.get("lane") not in {"NF", "ONF"}:
                continue
            if not row.get("first_seen_utc"):
                audit["g1MissingTimestamp"] += 1
                continue
            yield "G1", row, pd.Timestamp(row["first_seen_utc"]), "live"
    for row in source._jsonl(source.REPLAY / "v2_gos.jsonl"):
        if row.get("book") == "funded" and not row.get("backlog") and source.FIRST_DAY <= row["day"] < start_live:
            yield "V2", row, pd.Timestamp(row["seen_at_bar"]) + pd.Timedelta(minutes=1), "replay"

    used = set()
    checks = {}
    for intent in source._jsonl(journal / "intents_v2.jsonl"):
        bar = pd.Timestamp(intent["bar"])
        date = v2.trading_day(bar)
        if not start_live <= date <= last_day or not intent.get("sent_at"):
            continue
        sent = pd.Timestamp(intent["sent_at"])
        closed = sent.floor("min")
        key = (bar, intent["type"], int(intent["side"]), float(intent["ref_px"]), float(intent["stop_pts"]))
        if key in used or closed <= bar:
            continue
        used.add(key)
        audit["v2LoggedChecked"] += 1
        if closed not in checks:
            prefix = observed_bars.loc[closed - pd.Timedelta(hours=v2.WINDOW_H):closed - pd.Timedelta(minutes=1)]
            recovered = v2.signals(prefix, date)
            if recovered:
                checks[closed] = [
                    {**signal, "tgt_pt": native["tgt_pt"]}
                    for signal, native in zip(recovered, v2.V2.ENTRIES, strict=True)
                ]
            else:
                checks[closed] = []
        candidates = [
            row for row in checks[closed]
            if pd.Timestamp(row["bar"]) == bar and row["type"] == intent["type"] and row["side"] == intent["side"]
            and abs(row["px"] - intent["ref_px"]) < .01 and abs(row["stop_pt"] - intent["stop_pts"]) < .01
        ]
        confirmed = known_books.get((bar, intent["type"], int(intent["side"])))
        if confirmed:
            candidates = [row for row in candidates if (row["sess"], row["book"]) in confirmed]
        if len(candidates) != 1:
            audit["v2UnmatchedOrAmbiguous"] += 1
            continue
        row = candidates[0]
        if row["book"] == "funded":
            audit["v2FundedValidated"] += 1
            audit["v2OutboxConfirmed"] += bool(confirmed)
            yield "V2", {**row, "day": date}, sent, "live"


def funded_signals(source, alert_project, last_day, audit, extra_g1_dir):
    signals = defaultdict(list)
    seen = set()
    for engine, row, available, origin in funded_entries(source, alert_project, last_day, audit, extra_g1_dir):
        bar = pd.Timestamp(row["bar"])
        known = max(available, bar + pd.Timedelta(minutes=1))
        fill = known.ceil("min")
        local = fill.tz_convert(source.NY)
        minute = local.hour * 60 + local.minute
        date = row["day"]
        close = 12 * 60 if date in source.EARLY_CLOSE else 14 * 60 + 30
        if date != local.date().isoformat() or date in source.ROLL_DAYS or not 2 * 60 <= minute < close:
            continue
        if row["entry"] != "market":
            audit["nonMarket"] += 1
            continue
        side = int(row["side"])
        if engine == "G1":
            reference, stop, target = map(float, (row["entry_px"], row["stop_pts"], row["tgt_pts"]))
        else:
            reference, stop = map(float, (row["px"], row["stop_pt"]))
            target = float(row["tgt_pt"]) if "tgt_pt" in row else source.tick(stop * float(row["rr"]))
        if side not in {-1, 1} or not all(isfinite(value) and value > 0 for value in (reference, stop, target)):
            audit["invalidGeometry"] += 1
            continue
        signature = (engine, bar, side, reference, stop, target)
        if signature in seen:
            continue
        seen.add(signature)
        signals[date].append([engine, side, fill.value // 1_000_000, origin, {
            "ref": reference, "stop": stop, "target": target, "known": known.value // 1_000_000,
        }])
    return signals


def export(source_dir, output, last_day, vest_file, funded_project=None, extra_g1_dir=None):
    sys.path.insert(0, str(source_dir.resolve()))
    import streams15 as source

    source.BARS_PQ = source_dir / "data" / "bars_from_2026-07-12T22Z.parquet"
    first_day = source.FIRST_DAY
    bars = source.load_bars(last_day)
    market = defaultdict(list)
    clock = pd.to_datetime(bars.ts, utc=True).tz_convert(source.NY)
    for i, local in enumerate(clock):
        date = local.date().isoformat()
        minute = local.hour * 60 + local.minute
        if local.dayofweek < 5 and 2 * 60 <= minute < 16 * 60:
            market[date].append([int(bars.ts[i]) // 1_000_000, minute, *map(float, (
                bars.o[i], bars.h[i], bars.l[i], bars.c[i],
            ))])

    audit = Counter()
    if funded_project:
        signals = funded_signals(source, funded_project, last_day, audit, extra_g1_dir)
    else:
        entries = source.load_entries(first_day, last_day)
        signals = defaultdict(list)
        for row in entries[entries.takeable].itertuples(index=False):
            earliest = row.bar_ts + pd.Timedelta(minutes=1)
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
        eligible.sort(key=lambda signal: (signal[2], signal[4]["known"] if funded_project else signal[2], signal[0]))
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
            venue_signals = common_signals
            if funded_project:
                prior = {bar[0] + 60_000: bar[5] for bar in common_bars}
                common_signals = [signal for signal in common_signals if signal[2] in prior]
                venue_signals = []
                for engine, side, fill, origin, geometry in common_signals:
                    basis = vest[fill - 60_000][3] - prior[fill]
                    venue_signals.append([engine, side, fill, origin, {**geometry, "ref": geometry["ref"] + basis}])
            if not common_signals:
                continue
            matched["cme"].append({**day, "signals": common_signals})
            matched["vest"].append({**day, "signals": venue_signals, "bars": [
                [stamp, minute, *vest[stamp]] for stamp, minute, *_ in common_bars
            ]})

    assert sessions and sessions[-1]["date"] == last_day, "Missing complete final CME session"
    output.write_text(json.dumps({
        "sessions": sessions, "matched": matched, "fundedGeometry": bool(funded_project), "audit": audit,
    }, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    print(f"{len(sessions)} CME sessions, {sum(len(day['signals']) for day in sessions)} eligible alerts")
    print(f"{len(matched['vest'])} paired Vest sessions")
    if funded_project:
        print(dict(audit))
        print(dict(Counter(f"{signal[0]} {signal[3]}" for day in sessions for signal in day["signals"])))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Directory containing streams15.py and data/")
    parser.add_argument("output", type=Path, help="Private temporary JSON path")
    parser.add_argument("--last-day", required=True)
    parser.add_argument("--vest", type=Path)
    parser.add_argument("--funded-project", type=Path, help="Trade Alerts checkout with recorded signal streams")
    parser.add_argument("--g1-signal-dir", type=Path, help="G1 producer archive for dates absent from the alert mirror")
    args = parser.parse_args()
    export(args.source, args.output, args.last_day, args.vest, args.funded_project, args.g1_signal_dir)
