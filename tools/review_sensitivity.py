"""Compare E8, Propr and MFP historical cash ledgers. No live inputs or orders.

Run with -B tools/review_sensitivity.py --write after review_perps.py.
The bridge changes assumptions cumulatively. Each isolated check starts over
from the reviewed baseline, including its opening accounts and prices.
"""
import argparse
import csv
import json
import sys
from bisect import bisect_left
from dataclasses import replace
from datetime import date
from unittest.mock import patch

sys.dont_write_bytecode = True
import review_perps as model
from review_inputs import AUDIT, FIRST, HISTORY, LAST, RP, WIP, load

OUT = model.OUT.with_name("review-sensitivity.json")
KEYS = ("e8", "propr", "mfp")
E8, PROPR, MFP = (next(f for f in model.FIRMS if f.key == key) for key in KEYS)
FIRMS = (E8, PROPR, MFP)
OLD_RR = (E8, replace(PROPR, evalRR=4, fundedRR=4), replace(MFP, evalRR=None, fundedRR=4))


def original_stream(ts):
    """Reproduce e4_plan_one.py's old date, cutoff and next-available-bar tests."""
    calendar = json.loads((WIP / "out/signals_day/signals_day.json").read_text(encoding="utf-8"))
    days = sorted(d for d in calendar["per_day"] if FIRST <= d <= LAST)
    gos = {d: [] for d in days}
    with HISTORY.open(encoding="utf-8-sig", newline="") as source:
        for row in csv.DictReader(source):
            if not FIRST <= row["ts_et"][:10] <= LAST:
                continue
            bar = row["signal_bar_utc"]
            d = RP.S.trading_day(bar)
            if d not in gos or RP.S.entry_block(bar):
                continue
            entry = bisect_left(ts, RP.S._ts(row["ts_utc"]).value)
            flat = RP.S.flat_ns(d)
            if entry < len(ts) and ts[entry] <= flat:
                gos[d].append(dict(e=entry, fill=ts[entry], fl=flat, side=1 if row["side"] == "long" else -1))
    return days, {d: sorted(gos[d], key=lambda g: g["fill"]) for d in days}


def legacy_day(f, signals, evals, funded, waiting, walk):
    """Old fixed slot order, uncapped waiting list, one-point stops, same-day payouts."""
    c = f.capital
    floor = c * (1 - f.loss)
    fee = 2 * f.bps * 1e-4 * 26400
    cap = .94 * f.daily * c
    while waiting and len(funded) < f.fundedSeats:
        funded.append(waiting.pop())
    cost = evals.count(None) * f.fee
    evals[:] = [a or [c, floor] for a in evals]
    paid = 0
    old = funded[:]
    funded.clear()
    for i, account in enumerate(old + evals):
        live = i < len(old)
        if i // f.copies < len(signals):
            g = signals[i // f.copies]
            balance, bottom = account
            room = min(cap, balance - bottom)
            if room < .05 * cap:
                account = None
            else:
                q = min(room / (26 + fee), f.leverage * c / 26400)
                rr = f.fundedRR if live else f.evalRR
                gain = q * (25 * rr - .25 - fee) if rr else float("inf")
                if not live:
                    gain = min(gain, c * (1 + f.target) - balance)
                elif f.key == "e8":
                    gain = min(gain, .02 * c)
                tp = gain / q + fee + .25
                if tp > 300:
                    tp, gain = 300, q * (300 - .25 - fee)
                points, why, _ = walk(g, tp)
                if why == "target":
                    balance += gain
                elif why == "stop":
                    balance -= q * (26 + fee)
                elif why == "flatten":
                    balance += q * (points - fee)
                else:
                    raise ValueError("Missing historical exit")
                account = [balance, bottom]
                if balance <= bottom + 1e-9:
                    account = None
                elif not live and balance >= c * (1 + f.target) - 1e-9:
                    waiting.append([c, floor])
                    account = None
                elif live and balance - c >= (.03 * c if f.key == "e8" else f.minGross):
                    gross = (balance - c) * (.5 if f.key == "e8" else 1)
                    account = [balance - gross, c if f.key == "e8" else bottom]
                    paid += gross * f.split
        if live and account:
            funded.append(account)
        elif not live:
            evals[i - len(old)] = account
    return cost, paid


def build():
    baseline = json.loads(model.OUT.read_text(encoding="utf-8"))
    days, gos, _, ts, bars = load()
    if baseline["inputs"] != AUDIT:
        raise ValueError("Inputs changed. Rerun review_perps.py first.")
    if set(baseline["firms"]) != set(KEYS):
        raise ValueError("Run the E8, Propr and MFP replay before the sensitivity checks")
    old_days, old_gos = original_stream(ts)
    stream = [[(g["e"], g["fill"], g["side"]) for g in gos[d]] for d in days]
    entries = {g["e"]: g for d in days for g in gos[d]}

    def run(key, label, *, old=False, original=False, firms=FIRMS, slip=1.5, delay=2,
            no_overlap_check=False, frictionless=False, observed_only=False):
        dates, signals = (old_days, old_gos) if original else (days, gos)
        ordinals = [date.fromisoformat(d).toordinal() for d in dates]
        gaps = () if old or observed_only else model.settlement_gaps(ordinals)
        fees, receipts, between = [0.] * len(dates), [0.] * len(dates), [0.] * len(dates)
        by_firm = {}

        def walk(entry, side, tp):
            pts, why, exit_at = RP.walk(ts, bars, entries[entry], side, 25, tp)
            return pts, why, -1 if no_overlap_check else exit_at

        def old_walk(g, tp):
            return RP.walk(ts, bars, g, g["side"], 25, tp)

        tick = 0 if frictionless else .25
        with patch.object(RP, "TICK", tick), patch.object(model, "TICK", tick), patch.object(model, "TARGET_SLIP", tick):
            for f in firms:
                if old:
                    evals, funded, waiting = [None] * f.evalSeats, [], []
                else:
                    book = model.Book(f, model.transitions(f, slip, walk, bars[0]), len(dates), delay, gaps=gaps)
                cash = 0.
                for i, d in enumerate(dates):
                    if old:
                        bought, paid = legacy_day(f, signals[d], evals, funded, waiting, old_walk)
                    else:
                        today = ordinals[i]
                        prior = book.received
                        bought = book.open_day(today)
                        between[i] += book.received - prior
                        book.trade_day(i, today, stream[i])
                        paid = book.received - prior
                    fees[i] += bought
                    receipts[i] += paid
                    cash += paid - bought
                by_firm[f.key] = round(cash, 2)
        cash = peak = 0.
        daily, before = [], []
        for cost, paid, early in zip(fees, receipts, between, strict=True):
            before.append(round(cash + early - cost, 2))
            peak = max(peak, -before[-1])
            cash += paid - cost
            daily.append(round(cash, 2))
        return dict(key=key, label=label, days=len(dates), net=daily[-1], fees=round(sum(fees), 2),
                    paid=round(sum(receipts), 2), cashPeak=round(peak, 2), byFirm=by_firm, dailyNet=daily,
                    dailyBeforeReceipts=before, dailyBetweenReceipts=[round(x, 2) for x in between],
                    dailyFees=[round(x, 2) for x in fees])

    # Rules are introduced one group at a time. Old MFP gave each signal two copies.
    old = (*OLD_RR[:2], replace(OLD_RR[2], copies=2))
    fixed = (E8, PROPR, replace(MFP, copies=2))
    bridge = [
        run("original", "Original 105-day rules for E8, Propr and MFP", old=True, original=True, firms=old),
        run("inputs", "Use the 102 reviewed sessions and filtered signals", old=True, firms=old),
        run("propr", "Use the displayed Propr targets", old=True, firms=(E8, PROPR, old[2])),
        run("targets", "Use the displayed MFP targets", old=True, firms=fixed),
        run("copies", "Use one MFP account per signal", old=True),
        run("routing", "Apply reviewed routing, sizing, costs and queues", slip=1, delay=0),
        run("sameDay", "Increase stop slippage to 1.5 points", delay=0),
        run("settlement", "Wait two observed sessions for payment before resuming", observed_only=True),
        run("baseline", "Count open sessions missing from the price tape toward payment"),
    ]
    checks = [
        run("observedDelay", "Count only observed dates toward settlement", observed_only=True),
        run("observedDelayStress", "Two-point stop slippage and five observed sessions to payment",
            slip=2, delay=5, observed_only=True),
        run("zeroSlip", "No execution slippage", slip=0, frictionless=True),
        run("onePoint", "One-point stop slippage", slip=1),
        run("sameDay", "Same-day settlement and next-day return", delay=0),
        run("oneDay", "One open session to settlement", delay=1),
        run("threeDays", "Three open sessions to settlement", delay=3),
        run("fiveDays", "Five-day settlement and trading pause", delay=5),
        run("stress", "Two-point stop slippage and five open sessions to payment", slip=2, delay=5),
        run("oldPropr", "Original Propr targets", firms=(E8, OLD_RR[1], MFP)),
        run("oldMfp", "Original MFP targets", firms=(E8, PROPR, OLD_RR[2])),
        run("oldTargets", "Original Propr and MFP targets", firms=OLD_RR),
        run("overlap", "Allow overlapping and opposing trades", no_overlap_check=True),
    ]
    expected = {"e8": 43005.45, "propr": 87839.88, "mfp": 38768.53}
    if bridge[0]["byFirm"] != expected or sum(map(len, old_gos.values())) != 1062:
        raise ValueError("The three original firm ledgers did not reconcile")
    for row in bridge + checks:
        if set(row["byFirm"]) != set(KEYS) or abs(sum(row["byFirm"].values()) - row["net"]) > .011:
            raise ValueError(f"{row['key']} firm totals differ")
        previous = [0] + row["dailyNet"][:-1]
        for start, gap, fees, low, close in zip(previous, row["dailyBetweenReceipts"], row["dailyFees"],
                                                row["dailyBeforeReceipts"], row["dailyNet"], strict=True):
            if gap < 0 or fees < 0 or round(start + gap - fees, 2) != low or low > close:
                raise ValueError(f"{row['key']} daily receipts do not reconcile")
        if row["cashPeak"] != -min(row["dailyBeforeReceipts"]) or round(row["paid"] - row["fees"], 2) != row["net"]:
            raise ValueError(f"{row['key']} cash totals differ")
    stress = next(r for r in checks if r["key"] == "stress")
    for row, doc in ((bridge[-1], baseline), (stress, baseline["stress"])):
        ref = doc["historical"]
        for k in ("dailyNet", "dailyBeforeReceipts", "dailyBetweenReceipts", "cashPeak", "net", "paid"):
            if row[k] != ref[k]:
                raise ValueError(f"{row['key']} differs on {k}")
        if row["byFirm"] != {f: s["net"] for f, s in ref["byFirm"].items()}:
            raise ValueError("Firm amounts did not reconcile")
        if row["fees"] != round(sum(v["evals"] * baseline["firms"][key]["fee"]
                                    for key, v in ref["byFirm"].items()), 2):
            raise ValueError(f"{row['key']} evaluation fees do not reconcile")
    for before, after in zip(bridge, bridge[1:]):
        after["change"] = round(after["net"] - before["net"], 2)
    for row in checks:
        row["change"] = round(row["net"] - bridge[-1]["net"], 2)
    return dict(inputs=AUDIT, dates=days, originalDates=old_days, bridge=bridge, checks=checks,
                notes="Every row covers only E8, Propr and MFP. Daily net is cumulative cash after receipts. "
                      "Gap receipts arrive before purchases on the next observed date. "
                      "Cash peak measures the deficit after purchases and before that session's receipts. "
                      "Bridge changes are sequential and order-dependent. Checks each restart from baseline. "
                      "New sizing and trade selection can change subsequent passes, purchases and payments.")


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--write", action="store_true")
    options = args.parse_args()
    data = json.dumps(build(), indent=2, allow_nan=False) + "\n"
    if options.write:
        OUT.write_text(data, encoding="utf-8", newline="\n")
    else:
        print(data, end="")
