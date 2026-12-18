"""Offline 5ers replay. Run with the local trade-alerts Python environment.

Use the same account rules, signal queue, costs and cash timing for historical
signals, random directions and resampled signal days. No live or journal access.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
from contextlib import contextmanager
from dataclasses import dataclass
from bisect import bisect_left
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from functools import lru_cache
from pathlib import Path
from statistics import fmean
from zoneinfo import ZoneInfo

from review_math import worst_from_start
from review_inputs import AUDIT, RP, block_indices, load
from review_perps import CALENDAR_SOURCE, settlement_gaps

DP = RP.DP
OUTPUT = Path(__file__).resolve().parents[1] / "data" / "review-five.json"
RUNS = 1000
SEED = 3300000
BLOCK_SEED = 4242601
BLOCK_DAYS = 5
SIZES = (25,) * 5 + (50,) * 5
LIST = {25: 57, 50: 97}
CREDIT = {25: 5, 50: 10}
SALE = {25: 49, 50: 83}             # the5ers' sale prices read 17 Dec 2026: paid as they are, no hub credits counted
# The owner's rules of 17 Dec 2026: an account trades again the moment its payout is requested, the 40% rule is on
# funded accounts only, and he keeps accounts active by hand (no inactivity closures). Cash the same day, or 5 days late.
# Evaluations: 50K before 25K (funded accounts still go first, 25K before 50K).
MODEL = dict(instant=True, sale=True, large_evals_first=True)
# The plan from 18 Dec 2026: two profiles, each with its own 10 accounts. A signal goes to one profile only.
PLAN = dict(MODEL, profiles=2)
# go_relay.py --overlap: 2 minutes after the latest moment the other profile can have entered; 3 minutes bar to bar.
PROFILE_GAP_NS = 180 * 10**9
NEW_YORK = ZoneInfo("America/New_York")
BACKUP_HOURS = (9 * 60 + 30, 14 * 60 + 30)  # the G1 backup's entries, New York (tools/e4_relay.py --g1-backup)
LAG, STRESS_LAG = 0, 5
FUNDING_LAG = 2
PAYOUT_WAIT = 14
GAP_NS = 60 * 10**9
MONTH_DAYS = 21
NET_SHARE = Decimal("0.80") * Decimal("0.965")


@lru_cache(maxsize=1)
def g1_signals():
    """G1's own recorded signals by trading day (not V2's)."""
    return {d: [g for g in rows if str(g["id"]).startswith("G1:")] for d, rows in RP.load()[1].items()}


def with_backup(days, gos, tsl, source=None):
    """Engine 4's signals plus G1's entries from 09:30 to 14:30 New York, as the relay sends them: Engine 4 owns a
    minute it signalled, and a minute where G1 points both ways is skipped. Returns (signals, audit)."""
    source = g1_signals() if source is None else source
    out, added, digest = {}, 0, hashlib.sha256()
    for d in days:
        taken, minutes = {g["fill"] for g in gos[d]}, {}
        for g in source.get(d, []):
            t = datetime.fromtimestamp(g["fill"] / 10**9, NEW_YORK)
            if BACKUP_HOURS[0] <= t.hour * 60 + t.minute <= BACKUP_HOURS[1] and g["fill"] not in taken:
                minutes.setdefault(g["fill"], []).append(g)
        rows = []
        for fill, same in minutes.items():
            e = bisect_left(tsl, fill)
            if len({g["side"] for g in same}) == 1 and e < len(tsl) and tsl[e] == fill < same[0]["fl"]:
                rows.append({**same[0], "e": e, "backup": True})
                digest.update(f"{fill},{same[0]['side']}\n".encode())
        added += len(rows)
        out[d] = sorted([*gos[d], *rows], key=lambda g: g["fill"])
    return out, {"engine": "G1", "signals": added, "hoursNewYork": "09:30-14:30", "hash": digest.hexdigest()}


def freeze(record):
    # The last trade date is managed by the daily queue. All balance, peak,
    # consistency, cycle and payout fields survive the transition.
    return tuple((k, v) for k, v in record.items() if k != "last")


FRESH = freeze(DP.blank())


@lru_cache(maxsize=32768)
def bracket(kind, size, record):
    plan = DP.day_plan(kind, size, dict(record))
    if plan is None or plan.get("contract") not in ("NQ", "MNQ"):
        raise ValueError("Expected a tradeable NQ or MNQ day plan")
    whole = plan["stop_pts"] is None
    stop = plan["max_loss_pts"] if whole else plan["stop_pts"]
    # Since 18 December 2026 every small day is on MNQ with a resting stop.
    return plan["qty"], float(stop), float(plan["target_pts"]), whole, plan["contract"]


@lru_cache(maxsize=65536)
def transition(kind, size, record, qty, points, whole_stop, contract="NQ"):
    gross = Decimal(str(points)) * (DP.MNQ_USD if contract == "MNQ" else DP.NQ_USD) * qty
    result = DP.apply(size, dict(record), gross, qty, "", contract)
    if whole_stop or DP.room(size, result) <= 0:
        return "lost", FRESH
    return DP.status(kind, size, result), freeze(result)


@contextmanager
def nq_small_days():
    """The plan before 18 December 2026: every small day on 1 NQ, an evaluation's with no stop."""
    kept = DP.MNQ_SMALL
    DP.MNQ_SMALL = False
    bracket.cache_clear()
    transition.cache_clear()
    try:
        yield
    finally:
        DP.MNQ_SMALL = kept
        bracket.cache_clear()
        transition.cache_clear()


@lru_cache(maxsize=4096)
def payout(size, record):
    state = dict(record)
    cap = DP.RULES[size]["caps"][int(state["paid"])]
    gross = min(cap, DP.D(state["usd"]))
    cents = int((gross * NET_SHARE * 100).to_integral_value(rounding=ROUND_HALF_UP))
    return cents, freeze(DP.paid(size, state, gross))


def buy_batch(sizes, credits):
    """Return cash in cents and closing credits. Credits are whole dollars."""
    price = sum(LIST[k] for k in sizes)
    used = min(price, credits)
    return (price - used) * 80, credits - used + sum(CREDIT[k] for k in sizes)


def sale_batch(sizes):
    """Cash in cents for a batch at the sale prices."""
    return sum(SALE[k] for k in sizes) * 100


def worst_month(daily):
    """Minimum full 21-day change in the latter half of cumulative cash."""
    start = len(daily) // 2
    if len(daily) - start < MONTH_DAYS:
        return None
    return round(min(daily[i + MONTH_DAYS - 1] - (daily[i - 1] if i else 0)
                     for i in range(start, len(daily) - MONTH_DAYS + 1)), 2)


def pace_metrics(daily):
    """Scale each period's change in settled cash to 21 sessions."""
    days = len(daily)
    split = days // 2
    net = round(daily[-1] * 100)
    mid = round(daily[split - 1] * 100) if split else 0

    def scale(cents, length):
        return round(cents * MONTH_DAYS / length / 100, 2) if length else None

    return {
        "fullPace": scale(net, days),
        "firstPace": scale(mid, split),
        "pace": scale(net - mid, days - split),
    }


@dataclass
class Seat:
    size: int
    kind: str = "buy"
    record: tuple = FRESH
    ready: int = 0
    anchor: date | None = None
    due: int = 0
    profile: int = 0


class Replay:
    def __init__(self, days, gos, tsl, arr, sizes=SIZES, *, settlement_calendar=True, instant=False, sale=False,
                 large_evals_first=False, profiles=1):
        self.dates = [date.fromisoformat(d) for d in days]
        if not days or self.dates != sorted(set(self.dates)):
            raise ValueError("Expected unique chronological trading days")
        # The archive can omit open days. Keep every observation on its own
        # date but advance the funding and settlement clocks through the gaps.
        gaps = settlement_gaps([d.toordinal() for d in self.dates]) if settlement_calendar else [()] * len(days)
        self.gap_dates = [date.fromordinal(x).isoformat() for before in gaps for x in before]
        self.open_days, self.session_index = [], []
        for d, before in zip(self.dates, gaps, strict=True):
            self.open_days.extend(date.fromordinal(x) for x in before)
            self.session_index.append(len(self.open_days))
            self.open_days.append(d)
        self.sizes = sizes
        # instant: a requested payout never stops the account; its cash arrives receipt_lag sessions later.
        self.instant, self.sale = instant, sale
        self.large_evals_first = large_evals_first
        self.profiles = profiles
        self.sessions = []
        self.count = 0
        for d in days:
            session = []
            for g in sorted(gos[d], key=lambda row: row["fill"]):
                session.append((self.count, g))
                self.count += 1
            self.sessions.append(session)

        # A day can recur in a bootstrap path. Its original one-minute bars,
        # cutoff and fill times remain intact. Only the cash calendar moves.
        @lru_cache(maxsize=131072)
        def walk(entry, flat, side, stop, target):
            return RP.walk(tsl, arr, {"e": entry, "fl": flat}, side, stop, target)

        self.walk = walk

    def run(self, receipt_lag, indices=None, signs=None, *, before_receipts=None):
        if receipt_lag < 0:
            raise ValueError("Negative receipt lag")
        if indices is None:
            indices = range(len(self.dates))
        if len(indices) != len(self.dates):
            raise ValueError("A replay must span the full cash calendar")
        seats = [Seat(k, profile=p) for p in range(self.profiles) for k in self.sizes]
        cash = peak = fees = receipts = first = 0
        credits = evals = passes = payouts = trades = missed = eligible = backup = 0
        wins = {"eval": 0, "funded": 0}
        losses = {"eval": 0, "funded": 0}
        flat = 0
        daily, pre, gap_receipts, costs = [], [], [], []
        activity = {k: [] for k in ("trades", "waiting", "bought", "paidCount", "signals")}
        claims = []                                     # instant payouts on their way: (session due, cents)

        def collect(until):
            nonlocal cash, receipts, payouts
            for claim in [c for c in claims if c[0] <= until]:
                claims.remove(claim)
                cash += claim[1]
                receipts += claim[1]
                payouts += 1

        def settle(seat):
            nonlocal cash, receipts, payouts
            cash += seat.due
            receipts += seat.due
            payouts += 1
            seat.due, seat.anchor = 0, self.open_days[seat.ready]
            seat.kind = "buy" if dict(seat.record)["paid"] >= DP.MAX_PAYOUTS else "funded"

        for i, source in enumerate(indices):
            today = self.dates[i]
            session = self.session_index[i]
            opening = cash
            done_trades, done_payouts, done_evals = trades, payouts, evals
            if i and session > self.session_index[i - 1] + 1:
                for s in seats:
                    if s.kind == "pending" and s.ready < session:
                        settle(s)
            collect(session - 1)
            gap_receipts.append((cash - opening) / 100)
            cost = 0
            buys = [s for s in seats if s.kind == "buy"]
            if buys:
                if self.sale:
                    cost = sale_batch([s.size for s in buys])
                else:
                    cost, credits = buy_batch([s.size for s in buys], credits)
                if not i:
                    first = cost
                cash -= cost
                peak = max(peak, -cash)
                fees += cost
                evals += len(buys)
                for s in buys:
                    s.kind, s.record, s.ready, s.anchor = "eval", FRESH, session, None

            costs.append(cost / 100)
            pre.append(cash / 100)
            queue = []
            for s in seats:
                if session < s.ready:
                    continue
                if s.kind == "waiting":
                    if (today - s.anchor).days < PAYOUT_WAIT:
                        continue
                    s.due, s.record = payout(s.size, s.record)
                    if self.instant:
                        claims.append((session + receipt_lag, s.due))
                        s.due, s.anchor = 0, today
                        s.kind = "buy" if dict(s.record)["paid"] >= DP.MAX_PAYOUTS else "funded"
                        if s.kind == "buy":             # the 5th payout ends the account: replaced next morning
                            continue
                    else:
                        s.kind, s.ready = "pending", session + receipt_lag
                if s.kind == "pending":
                    if session == s.ready:
                        # Same-day cash arrives after purchases. This seat
                        # cannot trade or be replaced until a later session.
                        settle(s)
                    continue
                if s.kind == "funded" and s.anchor is None:
                    s.anchor = self.open_days[s.ready]
                queue.append(s)

            rank = lambda s: (s.kind != "funded",
                              -s.size if self.large_evals_first and s.kind != "funded" else s.size)
            queues = [sorted((s for s in queue if s.profile == p), key=rank) for p in range(self.profiles)]
            signals = self.sessions[source]
            eligible += len(signals)
            # Each profile holds one trade at a time. A signal goes to one profile: the one with the most accounts
            # still due. Never within PROFILE_GAP_NS of another profile's entry, never against its open trade.
            free, used = [-1] * self.profiles, [0] * self.profiles
            entered, held = [None] * self.profiles, [0] * self.profiles
            for ordinal, signal in signals:
                if all(used[p] == len(queues[p]) for p in range(self.profiles)):
                    break
                fill = signal["fill"]
                side = signal["side"] if signs is None else signs[ordinal]
                able = [p for p in range(self.profiles)
                        if used[p] < len(queues[p]) and fill >= free[p]
                        and not any(q != p and entered[q] is not None and fill - entered[q] < PROFILE_GAP_NS
                                    for q in range(self.profiles))
                        and not any(q != p and free[q] > fill and held[q] == -side for q in range(self.profiles))]
                if not able:
                    continue
                p = max(able, key=lambda p: (len(queues[p]) - used[p], (p + i) % self.profiles))
                seat = queues[p][used[p]]
                qty, stop, target, whole, contract = bracket(seat.kind, seat.size, seat.record)
                points, reason, exit_ns = self.walk(signal["e"], signal["fl"], side, stop, target)
                if points is None or exit_ns is None:
                    raise ValueError(f"Missing exit for signal {ordinal} on {today}")
                free[p], entered[p], held[p] = exit_ns + GAP_NS, fill, side
                used[p] += 1
                trades += 1
                backup += bool(signal.get("backup"))
                if reason == "target":
                    wins[seat.kind] += 1
                elif reason == "stop":
                    losses[seat.kind] += 1
                elif reason == "flatten":
                    flat += 1
                else:
                    raise ValueError(f"Unknown trade outcome {reason}")
                status, seat.record = transition(
                    seat.kind, seat.size, seat.record, qty, points, whole and reason == "stop", contract
                )
                if status == "lost":
                    seat.kind = "buy"
                elif status == "passed":
                    passes += 1
                    credits += 0 if self.sale else CREDIT[seat.size]
                    seat.kind, seat.record = "funded", FRESH
                    seat.ready, seat.anchor = session + FUNDING_LAG, None
                elif status == "payout":
                    seat.kind = "waiting"
                elif status != "trade":
                    raise ValueError(f"Unexpected account state {status}")
            missed += len(queue) - sum(used)
            collect(session)
            activity["trades"].append(trades - done_trades)
            activity["waiting"].append(sum(s.kind == "waiting" for s in seats))
            activity["bought"].append(evals - done_evals)
            activity["paidCount"].append(payouts - done_payouts)
            activity["signals"].append(len(signals))
            daily.append(cash / 100)

        if cash != receipts - fees:
            raise AssertionError("Cash does not reconcile")
        if before_receipts is not None:
            before_receipts.extend(pre)
        pending = (sum(s.due for s in seats) + sum(c[1] for c in claims)) / 100
        return {
            "net": cash / 100, "cashPeak": peak / 100,
            **pace_metrics(daily),
            "worst21": worst_month(daily), "worst21All": worst_from_start(daily),
            "evals": evals, "passes": passes, "payouts": payouts, "trades": trades,
            "missed": missed, "backupTrades": backup, "eligible": eligible, "firstBuy": first / 100,
            "fees": fees / 100, "payoutCash": receipts / 100,
            "paid": receipts / 100, "pending": pending, "pendingCash": pending,
            "pendingCount": sum(s.kind == "pending" for s in seats) + len(claims),
            "credits": credits, "evalWins": wins["eval"], "evalLosses": losses["eval"],
            "fundedWins": wins["funded"], "fundedLosses": losses["funded"],
            "flat": flat, "dailyNet": daily,
            "dailyBeforeReceipts": pre, "dailyGapReceipts": gap_receipts, "dailyFees": costs,
            "activity": activity,
        }


def summarize(results):
    # Older cash-series callers only provide the latter-half pace.
    rows = [r if "fullPace" in r and "firstPace" in r else {**r, **pace_metrics(r["dailyNet"])}
            for r in results]
    n = len(rows)
    stats = {"runs": n}
    for key in ("net", "pace", "cashPeak", "evals", "passes", "payouts", "trades", "missed", "backupTrades",
                "fees", "payoutCash", "pendingCash"):
        stats["mean" + key[0].upper() + key[1:]] = round(fmean(r[key] for r in rows), 2)
    for key, percentile in (("net", 1), ("pace", 1), ("cashPeak", 99)):
        values = sorted(r[key] for r in rows)
        label = key[0].upper() + key[1:]
        stats[f"p{percentile:02d}{label}"] = values[math.ceil(n * percentile / 100) - 1]
        if key == "cashPeak":
            stats["maxCashPeak"] = values[-1]
        else:
            stats["min" + label] = values[0]
    stats["profitRate"] = round(sum(r["net"] > 0 for r in rows) / n, 6)
    for key in ("fullPace", "firstPace"):
        values = [r[key] for r in rows if r[key] is not None]
        label = key[0].upper() + key[1:]
        stats["mean" + label] = round(fmean(values), 2) if values else None
        stats["min" + label] = min(values, default=None)
    # Compare balances directly. A positive cent can round to zero after scaling.
    stats["secondProfitRate"] = round(sum(
        daily[-1] > (daily[len(daily) // 2 - 1] if len(daily) > 1 else 0)
        for daily in (r["dailyNet"] for r in rows)
    ) / n, 6)
    stats["worst21"] = min((r["worst21"] for r in rows if r["worst21"] is not None), default=None)
    stats["worst21All"] = min(r["worst21All"] for r in rows)
    stats["dailyNet"] = [round(fmean(x), 2) for x in zip(*(r["dailyNet"] for r in rows), strict=True)]
    # The middle 90% of paths on each day, for the chart's band.
    ranks = [sorted(x) for x in zip(*(r["dailyNet"] for r in rows), strict=True)]
    stats["dailyLow"] = [x[math.ceil(n * .05) - 1] for x in ranks]
    stats["dailyHigh"] = [x[math.ceil(n * .95) - 1] for x in ranks]
    return stats


def scenario(sim, lag, samples):
    def coin_paths():
        for i in range(len(samples)):
            rng = random.Random(SEED + i)
            # Assign once per signal, including skipped signals, before routing.
            signs = [1 if rng.random() < 0.5 else -1 for _ in range(sim.count)]
            yield sim.run(lag, signs=signs)

    return {
        "assumptions": {
            "receiptLag": lag, "settlementDays": lag,
            "fundedLag": FUNDING_LAG, "payoutWait": PAYOUT_WAIT,
            "calendarSource": CALENDAR_SOURCE, "gapDates": sim.gap_dates,
            "calendar": "Open weekdays omitted from the signal archive count toward funding and payment delays. Purchases, requests and trades use observed sessions only. Gap receipts are available before the next observed purchase.",
            "seats": {"25": 5 * sim.profiles, "50": 5 * sim.profiles}, "profiles": sim.profiles, "listPrices": LIST, "evalPrices": SALE,
            "netShare": float(NET_SHARE),
            "prices": "Sale prices read on 17 December 2026, held for the whole window. No hub credits.",
            "inactivity": "Accounts are kept active by hand. No inactivity closures are modeled.",
            "consistency": "The 40% rule applies to funded accounts only.",
            "priority": "Funded accounts first, 25K before 50K. Then evaluations, 50K before 25K.",
            "execution": "Two profiles, each with its own 5 x 25K and 5 x 50K. A signal goes to one profile only, entries on different profiles are at least 3 minutes apart bar to bar, and the two never hold opposite sides. One trade per account per day, one trade at a time per profile. Big days are on NQ. Every small day is on MNQ with a resting stop: funded accounts 5 MNQ (50K) or 4 MNQ (25K), stop about $560 or $384; evaluations 6 MNQ or 4 MNQ, stop about $1,278 or $880. MNQ commission is assumed at $0.50 per contract per side. The next fill must be at least 60 seconds after the prior exit bar timestamp.",
            "payouts": "Request on the first qualifying morning at least 14 calendar days after funding or the previous request. The account trades again the same day. Its cash arrives after purchases on the settlement day.",
            "cashPeak": "Largest cash deficit after purchases and before receipts. Pending payouts, unused credits and open balances are excluded.",
            "pace": "Each rate scales settled cash change to 21 sessions. fullPace covers the entire window, firstPace the first half and pace the remaining sessions. secondProfitRate is the share of paths with a positive second-half change.",
            "coinSeed": SEED, "blockSeed": BLOCK_SEED, "blockDays": BLOCK_DAYS,
        },
        "historical": sim.run(lag),
        "coin": summarize(coin_paths()),
        "bootstrap": summarize(sim.run(lag, indices) for indices in samples),
    }


def build(runs=RUNS):
    days, gos, _, tsl, arr = load()
    signals, backup = with_backup(days, gos, tsl)
    sim = Replay(days, signals, tsl, arr, **PLAN)
    samples = list(block_indices(len(days), runs, seed=BLOCK_SEED, width=BLOCK_DAYS))
    if len(samples) != runs:
        raise ValueError("Unexpected bootstrap count")
    return {
        "inputs": AUDIT,
        "backup": backup,
        "window": {"first": days[0], "last": days[-1], "days": len(days), "dates": days,
                   "signals": sum(map(len, gos.values())), "daysWithSignals": sum(bool(gos[d]) for d in days),
                   "paceDays": len(days) - len(days) // 2},
        **scenario(sim, LAG, samples),
        "stress": scenario(sim, STRESS_LAG, samples),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=RUNS)
    parser.add_argument("--write", action="store_true", help="Replace only data/review-five.json")
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be positive")
    report = build(args.runs)
    data = json.dumps(report, indent=2, allow_nan=False) + "\n"
    if args.write:
        OUTPUT.write_text(data, encoding="utf-8", newline="\n")
    else:
        print(data, end="")
