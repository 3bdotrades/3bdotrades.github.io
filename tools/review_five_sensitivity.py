"""Reconcile the 5ers historical cash change without running random paths.

Run with -B tools/review_five_sensitivity.py --write after review_five.py.
"""
import argparse
import json
import sys
from unittest.mock import patch

sys.dont_write_bytecode = True
from review_five import LAG, MODEL, OUTPUT, PLAN, STRESS_LAG, Replay, nq_small_days, with_backup
from review_inputs import AUDIT, RP, load
from review_sensitivity import original_stream

OUT = OUTPUT.with_name("review-five-sensitivity.json")


def changes(daily):
    return [round(now - prev, 2) for now, prev in zip(daily, [0] + daily[:-1])]


def legacy(key, label, days, gos, ts, arr, hold):
    """Use the original simulator with an optional gate for paid seats."""
    day_for = {id(g): d for d in days for g in gos[d]}
    paid_seats = set()
    receipts = dict.fromkeys(days, 0.)

    class Events:
        def append(self, event):
            # RP.run emits the actual payout before asking its gate about trades.
            # Track the slot number to also cover a fifth payout and replacement.
            parts = event.split()
            if parts[1] == "payout":
                day, slot = parts[0], int(parts[3].split("#")[1])
                paid_seats.add((day, slot))
                receipts[day] += float(parts[-1].replace(",", ""))

    def allowed(signal, seat, _plan):
        return (day_for[id(signal)], seat.n) not in paid_seats

    trace = []
    r = RP.run(days, gos, ts, arr, order="small_first", log=Events(), trace=trace,
               gate=allowed if hold else None)
    same = sum((days[t["i"]], t["n"]) in paid_seats for t in trace)
    if len(paid_seats) != sum(r["payouts"].values()) or (hold and same):
        raise ValueError("Payout-day routing failed")
    paid = round(r["payout_usd"], 2)
    if paid != round(sum(receipts.values()), 2):
        raise ValueError("Payout ledger differs from replay")
    daily = r["his_day"]
    return dict(key=key, label=label, days=len(days), net=r["his"], paid=paid,
                cashPeak=-r["low"], fees=round(paid - r["his"], 2), dailyNet=daily,
                dailyFees=[round(receipts[d] - delta, 2) for d, delta in zip(days, changes(daily))],
                payoutDayTrades=same, payouts=len(paid_seats), trades=r["trades"],
                evals=sum(r["evals"].values()), passes=sum(r["passed"].values()))


def reviewed(key, label, sim, lag):
    row = sim.run(lag)
    daily = row["dailyNet"]
    before = row["dailyBeforeReceipts"]
    fees = [round(prev + gap - low, 2) for prev, gap, low in
            zip([0] + daily[:-1], row["dailyGapReceipts"], before, strict=True)]
    if fees != row["dailyFees"] or min(fees) < 0 or -min(before) != row["cashPeak"]:
        raise ValueError(f"{key} failed daily cash reconciliation")
    return dict(key=key, label=label, days=len(daily), dailyFees=fees, payoutDayTrades=0,
                **{k: row[k] for k in ("net", "paid", "fees", "cashPeak", "dailyNet",
                                      "dailyBeforeReceipts", "dailyGapReceipts",
                                      "payouts", "trades", "evals", "passes", "pending")})


def build():
    baseline = json.loads(OUTPUT.read_text(encoding="utf-8"))
    days, gos, _, ts, arr = load()
    if baseline["inputs"] != AUDIT:
        raise ValueError("Inputs changed. Rerun review_five.py first.")
    with nq_small_days():
        original_days, original_gos = original_stream(ts)
        old = Replay(original_days, original_gos, ts, arr, settlement_calendar=False)
        observed = Replay(days, gos, ts, arr, settlement_calendar=False)
        frozen = Replay(days, gos, ts, arr)
        trading = Replay(days, gos, ts, arr, instant=True)
        sale = Replay(days, gos, ts, arr, instant=True, sale=True)
        ordered = Replay(days, gos, ts, arr, **MODEL)
        signals, backup = with_backup(days, gos, ts)
        if baseline["backup"] != backup:
            raise ValueError("G1 signals changed. Rerun review_five.py first.")
        new = Replay(days, signals, ts, arr, **MODEL)
        bridge = [
            legacy("original", "Original 105-day replay", original_days, original_gos, ts, arr, False),
            legacy("hold", "Keep paid slots idle until tomorrow", original_days, original_gos, ts, arr, True),
            reviewed("credits", "Apply credits to later purchases", old, 0),
            reviewed("settlement", "Wait two trading days for payment", old, 2),
            reviewed("baseline", "Reviewed dates and signals", observed, 2),
            reviewed("calendar", "Count open days in funding and payment delays", frozen, 2),
            reviewed("instant", "Trade again as soon as a payout is requested", trading, 2),
            reviewed("sameDayCash", "Receive the payout the same day", trading, LAG),
            reviewed("sale", "Pay $49 and $83 with no hub credits", sale, LAG),
            reviewed("order", "Trade 50K evaluations before 25K", ordered, LAG),
            reviewed("backup", "Add G1 signals from 09:30 New York as a backup", new, LAG),
        ]
    bridge.append(reviewed("mnq", "Trade every small day on MNQ with a stop", new, LAG))
    new = Replay(days, signals, ts, arr, **PLAN)
    bridge.append(reviewed("second", "Add a second profile with its own 10 accounts", new, LAG))
    checks = [
        reviewed("oneDay", "One-day payment delay", new, 1),
        reviewed("threeDays", "Three-day payment delay", new, 3),
        reviewed("stress", "Five-day payment delay", new, STRESS_LAG),
        reviewed("oldInputs", "Original dates and signals, no G1 backup", Replay(original_days, original_gos, ts, arr, **PLAN), LAG),
    ]
    with patch.object(RP, "TICK", 0):
        # A separate replay keeps the regular fill cache out of this check.
        checks.append(reviewed("zeroSlip", "No execution slippage", Replay(days, signals, ts, arr, **PLAN), LAG))

    if (old.count != 1062 or bridge[0]["net"] != 26954.30 or bridge[0]["payoutDayTrades"] != 33
            or bridge[1]["net"] != 20207 or bridge[1]["payouts"] != 29):
        raise ValueError("Original replay or payout-day hold no longer matches the audit")
    for row, doc in ((bridge[-1], baseline), (next(r for r in checks if r["key"] == "stress"), baseline["stress"])):
        for k in ("dailyNet", "dailyBeforeReceipts", "dailyGapReceipts", "dailyFees",
                  "cashPeak", "net", "paid", "fees", "payouts", "trades"):
            if row[k] != doc["historical"][k]:
                raise ValueError(f"{row['key']} differs on {k}")
    for row in bridge + checks:
        if (row["net"] != round(row["paid"] - row["fees"], 2)
                or row["fees"] != round(sum(row["dailyFees"]), 2)):
            raise ValueError(f"{row['key']} failed cash reconciliation")
    for before, after in zip(bridge, bridge[1:]):
        after["change"] = round(after["net"] - before["net"], 2)
    for row in checks:
        row["change"] = round(row["net"] - bridge[-1]["net"], 2)
    return dict(inputs=AUDIT, dates=days, originalDates=original_days, bridge=bridge, checks=checks,
                notes="Daily net is cumulative cash. The first two rows net earned credits against fees immediately. "
                      "Later rows spend credits only on future orders. The calendar row counts open sessions without observed signals toward funding and payment delays. "
                      "The five rows before the last apply the owner's rules of 17 December 2026: payouts, sale prices, account order and the G1 backup. The last row moves every small day to MNQ with a resting stop (18 December 2026). "
                      "Gap receipts arrive before purchases on the next observed date. The bridge is sequential and order-dependent. "
                      "Checks restart from the reviewed baseline. Waiting changes which slots receive later signals.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    text = json.dumps(build(), indent=2, allow_nan=False) + "\n"
    if args.write:
        OUT.write_text(text, encoding="utf-8", newline="\n")
    else:
        print(text, end="")
