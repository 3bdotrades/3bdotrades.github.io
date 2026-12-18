"""Cash downside from the published replays, using only the two standalone JSON files."""
from __future__ import annotations

import argparse
import json
from decimal import Decimal
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"
OUTPUT = DATA / "review-downside.json"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def zero_receipts(evals, fees):
    # With only purchases, cash falls monotonically. Its trough is the final cost.
    return dict(evals=evals, fees=fees, paid=0, net=-fees, cashPeak=fees)


def ceiling(seats, daily, days):
    return dict(evalsPerDay=seats, dailyFees=daily, **zero_receipts(seats * days, daily * days))


def portfolio(row, days, seats, daily, full_price):
    fees = row["paid"] - row["net"]
    require(0 <= fees <= daily * days, "Historical fees exceed the fee ceiling")
    require(row["evals"] <= seats * days, "Historical purchases exceed the seat ceiling")
    require(row.get("fees", fees) == fees, "Published fees fail reconciliation")
    require(len(row["dailyNet"]) == days and row["dailyNet"][-1] == row["net"], "Invalid cash series")
    return {
        "historical": dict(fees=fees, **{k: row[k] for k in ("evals", "paid", "net", "cashPeak", "pending")}),
        "frozen": zero_receipts(row["evals"], fees),
        "cap": ceiling(seats, daily, days),
        "capNoDiscount": ceiling(seats, full_price, days),
    }


def build():
    def read(name):
        return json.loads((DATA / f"review-{name}.json").read_text(encoding="utf-8"), parse_float=Decimal)

    five, perps = map(read, ("five", "perps"))
    window = five["window"]
    days = window["days"]
    require(days == len(window["dates"]) == 102, "Expected the 102-session review window")
    require(perps["window"]["dates"] == window["dates"], "Mismatched sessions")
    require(perps["inputs"] == five["inputs"], "Mismatched signal or bar inputs")

    a = five["assumptions"]
    seats_f = sum(a["seats"].values())
    list_f = sum(n * a["listPrices"][size] for size, n in a["seats"].items())
    daily_f = sum(n * a["evalPrices"][size] for size, n in a["seats"].items())
    require(daily_f == five["historical"]["firstBuy"], "5ers opening price mismatch")

    firms = perps["firms"]
    require(set(firms) == {"e8", "mfp", "propr"}, "Unexpected Perps plan")
    by_firm = perps["historical"]["byFirm"]
    seats_p = sum(f["evalSeats"] for f in firms.values())
    daily_p = sum(f["evalSeats"] * f["fee"] for f in firms.values())
    require(daily_p == perps["assumptions"]["buyFirstDay"], "Perps opening price mismatch")
    for key, firm in firms.items():
        h = by_firm[key]
        require(h["evals"] * firm["fee"] == h["paid"] - h["net"], f"{key} fee mismatch")
    for field in ("net", "evals", "paid"):
        require(sum(h[field] for h in by_firm.values()) == perps["historical"][field], f"Perps {field} mismatch")

    result = {
        "inputs": five["inputs"],
        "window": window,
        "assumptions": {
            "frozen": "Keep the historical purchases, discounts and fees fixed. Remove all receipts. Pending amounts were already excluded from cash.",
            "cap": "Finite upper bound on modeled evaluation fees only. Buy every evaluation seat once each session, with no hub credits or receipts. This ignores occupancy and signal constraints and is deliberately unrealistic.",
            "capNoDiscount": "Use the 5ers list prices too. Perps retains the stated recurring prices.",
            "scope": "Independent budgets for one 5ers profile and a Perps plan with E8, Propr and MyFundedPerps. These scenarios assign no probability to a payout failure.",
            "fivePrices": a["evalPrices"],
        },
        "five": portfolio(five["historical"], days, seats_f, daily_f, list_f),
        "perps": portfolio(perps["historical"], days, seats_p, daily_p, daily_p),
    }
    for key, source in (("five", five), ("perps", perps)):
        audit = read("five-sensitivity" if key == "five" else "sensitivity")
        final = audit["bridge"][-1]
        require(final["dailyNet"] == source["historical"]["dailyNet"], "Stale replay")
        previous = [0]+final["dailyNet"][:-1]
        gap = source["historical"].get("dailyGapReceipts", source["historical"].get("dailyBetweenReceipts"))
        before = source["historical"]["dailyBeforeReceipts"]
        require(gap is not None and len(gap)==days, "Gap receipts missing")
        require(all(v >= 0 for v in gap), "Invalid gap receipts")
        require(before == [v+g-fee for v,g,fee in zip(previous,gap,final["dailyFees"],strict=True)], "Daily cash mismatch")
        require(all(b<=c for b,c in zip(before,final["dailyNet"],strict=True)), "Cash fell after receipts")
        require(-min(before) == source["historical"]["cashPeak"], "Cash peak mismatch")
        require(sum(final["dailyFees"]) == result[key]["frozen"]["fees"], "Daily expenses mismatch")
        result[key]["dailyBeforeReceipts"] = before
    result["reconciled"] = True
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Replace only data/review-downside.json")
    args = parser.parse_args()
    data = json.dumps(build(), indent=2, default=float, allow_nan=False) + "\n"
    if args.write:
        OUTPUT.write_text(data, encoding="utf-8", newline="\n")
    else:
        print(data, end="")
