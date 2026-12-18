"""Replay 5ers and Perps using the same signals, dates, random signs and day blocks.

The systems keep independent account rules. Only settled cash is shared. Run this
after producing the two standalone reviews. Each marginal replay must match its
standalone results before the combined report can be written.
"""
from __future__ import annotations

import argparse
import json
from datetime import date
from functools import lru_cache
from pathlib import Path

import review_five as five
import review_perps as perps
from review_math import worst_from_start
from review_inputs import AUDIT, RP, block_indices, load

OUTPUT = Path(__file__).resolve().parents[1] / "data" / "review-combined.json"


def cents(value):
    return round(value * 100)


def combine(f, p, before_f, before_p):
    """Pool same-day cash balances, then evaluate each joint path separately."""
    for result, before in ((f, before_f), (p, before_p)):
        if not before or len(before) != len(result["dailyNet"]):
            raise ValueError("Missing cash dates")
        if max(0, -min(before)) != result["cashPeak"]:
            raise ValueError("Pre-receipt balances disagree with standalone peak")
    before = [cents(a) + cents(b) for a, b in zip(before_f, before_p, strict=True)]
    closes = [cents(a) + cents(b) for a, b in zip(f["dailyNet"], p["dailyNet"], strict=True)]
    opening, fees, receipts = 0, 0, 0
    for low, close in zip(before, closes, strict=True):
        if low > opening or low > close:
            raise ValueError("Purchases must precede receipts each day")
        fees += opening - low
        receipts += close - low
        opening = close
    if receipts != cents(f["paid"]) + cents(p["paid"]) or closes[-1] != cents(f["net"]) + cents(p["net"]):
        raise ValueError("Combined receipts or cash do not reconcile")
    pending = (cents(f["pending"]) + cents(p["pending"])) / 100
    daily = [c / 100 for c in closes]
    split = len(closes) // 2
    change = closes[-1] - (closes[split - 1] if split else 0)
    return {
        "net": daily[-1], "cashPeak": max(0, -min(before)) / 100,
        "pace": round(change * five.MONTH_DAYS / (len(daily) - split) / 100, 2),
        "worst21": five.worst_month(daily), "worst21All": worst_from_start(daily), "firstBuy": -before[0] / 100,
        "paid": receipts / 100, "payoutCash": receipts / 100, "fees": fees / 100,
        "pending": pending, "pendingCash": pending,
        "dailyNet": daily, "dailyBeforeReceipts": [c / 100 for c in before],
        **{k: f[k] + p[k] for k in ("evals", "passes", "payouts", "trades")},
        "eligible": f["eligible"], "credits": f["credits"], "missed": f["missed"],
        "queued": p["queued"], "expired": p["expired"],
    }


def check(actual, expected, label):
    if actual != expected:
        if isinstance(actual, dict) and isinstance(expected, dict):
            fields = sorted(k for k in set(actual) | set(expected) if actual.get(k) != expected.get(k))
            label += " " + ", ".join(fields)
        raise ValueError(f"Standalone review mismatch for {label}")


def scenario(sim, stream, walk, prices, samples, report_f, report_p):
    lag = report_p["assumptions"]["settlementDays"]
    slip = report_p["assumptions"]["stopSlip"]
    check(lag, report_f["assumptions"]["settlementDays"], "settlement timing")
    steps = [perps.transitions(f, slip, walk, prices) for f in perps.FIRMS]
    dates = [d.toordinal() for d in sim.dates]

    def paired(indices=None, seed=None):
        before_f, before_p = [], []
        if seed is not None:
            path = perps.coin_stream(stream, seed)
            signs = [side for day in path for _, _, side in day]
        else:
            path = stream if indices is None else [stream[i] for i in indices]
            signs = None
        f = sim.run(lag, indices=indices, signs=signs, before_receipts=before_f)
        p = perps.simulate(steps, dates, path, lag, before_receipts=before_p)
        return f, p, combine(f, p, before_f, before_p)

    def distribution(key, pairs):
        # Compare the entire published distribution including daily curves,
        # terminal tails and each firm's summary, then aggregate paired paths.
        rows_f, rows_p, together = zip(*pairs, strict=True)
        check(five.summarize(rows_f), report_f[key], f"5ers {key}")
        check(perps.distribution(rows_p), report_p[key], f"Perps {key}")
        return five.summarize(together)

    f, p, historical = paired()
    check(f, report_f["historical"], "5ers historical")
    check(p, report_p["historical"], "Perps historical")
    # Perps does not publish these trade-level counts. The 5ers-only values
    # remain available below without presenting them as portfolio totals.
    for key in ("pendingCount", "evalWins", "evalLosses", "fundedWins", "fundedLosses", "flat"):
        historical[key] = None
    historical["bySystem"] = {"five": f, "perps": p}
    return {
        "assumptions": {
            "settlementDays": lag, "receiptLag": lag, "stopSlip": slip,
            "coinSeed": perps.COIN_SEED, "blockSeed": five.BLOCK_SEED, "blockDays": five.BLOCK_DAYS,
            "cashPeak": "Both systems buy before either receives payouts. Each path uses its largest combined cash deficit.",
            "pairing": "Both systems use each signal's same direction and the same resampled sessions. Account rules stay separate.",
            "scope": "One 5ers profile and the four Perps firms. Missed turns and hub credits cover 5ers. Queues and expirations cover Perps.",
            "pace": report_f["assumptions"]["pace"],
            "buyFirstDay": historical["firstBuy"],
        },
        "historical": historical,
        "coin": distribution("coin", (paired(seed=perps.COIN_SEED + i) for i in range(len(samples)))),
        "bootstrap": distribution("bootstrap", (paired(indices=ix) for ix in samples)),
    }


def build():
    ref_f = json.loads(five.OUTPUT.read_text(encoding="utf-8"))
    ref_p = json.loads(perps.OUT.read_text(encoding="utf-8"))
    days, gos, _, tsl, arr = load()
    runs = ref_f["coin"]["runs"]
    for ref in (ref_f, ref_p):
        check(ref["inputs"], AUDIT, "input hash or signal audit")
        check(ref["window"]["dates"], days, "trading dates")
        for key, value in (("coinSeed", five.SEED), ("blockSeed", five.BLOCK_SEED), ("blockDays", five.BLOCK_DAYS)):
            check(ref["assumptions"][key], value, key)
        for case in (ref, ref["stress"]):
            for key in ("coin", "bootstrap"):
                check(case[key]["runs"], runs, f"{key} path count")
    check(perps.COIN_SEED, five.SEED, "coin seeds")
    sim = five.Replay(days, gos, tsl, arr, **five.MODEL)
    # Flattening the identical ordered sessions maps each random direction to
    # the same source signal even when the two systems skip different trades.
    stream = [[(g["e"], g["fill"], g["side"]) for _, g in session] for session in sim.sessions]
    signals = {g["e"]: g for session in sim.sessions for _, g in session}
    if len(signals) != sim.count:
        raise ValueError("Expected unique resolved entries")

    @lru_cache(maxsize=250_000)
    def walk(entry, side, target):
        return RP.walk(tsl, arr, signals[entry], side, perps.STOP, target)

    samples = list(block_indices(len(days), runs, seed=five.BLOCK_SEED, width=five.BLOCK_DAYS))
    result = scenario(sim, stream, walk, arr[0], samples, ref_f, ref_p)
    result["stress"] = scenario(sim, stream, walk, arr[0], samples, ref_f["stress"], ref_p["stress"])
    result["window"] = ref_f["window"]
    result["inputs"] = AUDIT
    result["verifiedStandalone"] = True
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Replace only data/review-combined.json")
    args = parser.parse_args()
    data = json.dumps(build(), indent=2, allow_nan=False) + "\n"
    if args.write:
        OUTPUT.write_text(data, encoding="utf-8", newline="\n")
    else:
        print(data, end="")
