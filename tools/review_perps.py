"""Offline three-firm replay. Run with the trade-alerts Python environment and -B.

Only the reviewed E4 signals and local minute bars are inputs. Account balances,
passed evaluations, pending payments and personal cash are separate ledgers.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sys
from collections import deque
from dataclasses import replace, asdict, dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path
from statistics import fmean
from review_math import worst_from_start

sys.dont_write_bytecode = True
SITE = Path(__file__).resolve().parents[1]
OUT = SITE / "data" / "review-perps.json"
STOP, TARGET_SLIP, TICK = 25, .25, .25
COIN_SEED = 3300000
EPS = 1e-8
CALENDAR_SOURCE = "https://www.cmegroup.com/trading-hours"
# During the reviewed interval NQ has an open session on every weekday,
# including shortened Labor Day and Thanksgiving sessions present in the tape.
# Extend only after checking the Globex holiday schedule for the new interval.
CALENDAR_START = date(2026, 7, 13).toordinal()
CALENDAR_END = date(2026, 12, 14).toordinal()


def settlement_gaps(dates):
    """Open NQ dates before each observed date. All inputs and outputs are ordinals."""
    return _settlement_gaps(tuple(dates))


@lru_cache(maxsize=32)
def _settlement_gaps(dates):
    if not dates:
        return ()
    if dates[0] < CALENDAR_START or dates[-1] > CALENDAR_END:
        raise ValueError("Check the NQ exchange calendar before extending the replay")
    result = [()]
    for previous, today in zip(dates, dates[1:]):
        if previous >= today:
            raise ValueError("Settlement requires strictly increasing dates")
        result.append(tuple(d for d in range(previous + 1, today) if date.fromordinal(d).weekday() < 5))
    return tuple(result)


@dataclass(frozen=True, slots=True)
class Firm:
    key: str
    name: str
    capital: int
    fee: float
    evalSeats: int
    fundedSeats: int
    copies: int
    evalRR: int | None
    fundedRR: int
    bps: float
    leverage: int
    minGross: int
    target: float = .10
    loss: float = .05
    daily: float = .03
    split: float = .80
    risk: float = 0.  # share of capital risked per trade; 0 uses 94% of the daily limit
    stop: int = 25    # stop distance in points
    hours: str = ""   # New York trading window, HH:MM-HH:MM; empty takes every signal
    single: bool = False  # one open position in the whole firm at a time, on one account


# Recurring evaluation prices. No first-purchase rebates.
# E8 targets the evaluation balance directly. MFP executes one position at a time.
FIRMS = (
    Firm("e8", "E8 Markets", 50000, 232.90, 8, 10, 2, None, 3, .5, 15, 0, .08, .08, .025, 1.0),
    Firm("propr", "Propr", 10000, 71.25, 20, 30, 5, 2, 1, .1, 40, 25),
    Firm("mfp", "MyFundedPerps", 10000, 84, 10, 10, 1, 2, 3, .25, 40, 50),
)
# Each firm's own best plan, replayed alone with --firm. Settings were chosen on coin-flip direction at 1.5 points of
# entry cost, so the plan has to pay from the account terms before any signal edge. Every plan aims an evaluation
# trade straight at the pass target. A firm rejects two of its accounts in a trade together (the owner, 18 Dec 2026), so
# every plan sends a signal to one account and waits for that trade to close before the next (single).
# Vest: 1-Step 50K, 10% target, 6% static loss, no daily limit, list $850 less 5%. Its funded accounts have no API.
# Tradeify: Limitless 25K with reduced fees, list $349.80 less the 40% LAUNCH code (ends 31 Dec 2026).
# Its 3% daily limit pauses the account; here it ends it, which is stricter.
EXTRA = (
    Firm("vest", "Vest", 50000, 807.50, 2, 2, 1, None, 4, .25, 50, 0, .10, .06, 0., .80, .02, 25, "09:30-16:00", True),
    Firm("tradeify", "Tradeify Perps", 25000, 209.88, 2, 2, 1, None, 4, .25, 30, 200, hours="09:30-16:00", single=True),
)
BEST = {
    "e8": replace(FIRMS[0], fundedRR=3, stop=50, copies=1, single=True),
    "propr": replace(FIRMS[1], evalRR=None, fundedRR=2, stop=50, copies=1, single=True, evalSeats=8, fundedSeats=8),
    "mfp": replace(FIRMS[2], evalRR=None, fundedRR=2, stop=50),
    "vest": EXTRA[0],
    "tradeify": EXTRA[1],
}
NOTES = {
    "e8": "E8 Pro 50K at $232.90, the $274 list price less 15%. Funded profit is capped at 2% a trade and pays 100%. "
          "Best plan: 50-point stop, evaluation trades aim straight at the pass target, funded trades aim at 1:3. Only one account holds a position at a time: the firm rejects two of its accounts in a trade together.",
    "propr": "Propr 1-Step Max 10K at $71.25, which needs code MAX4 and four evaluations per order. "
             "Best plan: 50-point stop, evaluation trades aim straight at the pass target, funded trades aim at 1:2. Only one account holds a position at a time: the firm rejects two of its accounts in a trade together.",
    "mfp": "MyFundedPerps Elite 10K at $84. It takes one position at a time, sized with an eight-point allowance. "
           "Best plan: 50-point stop, evaluation trades aim straight at the pass target, funded trades aim at 1:2. Only one account holds a position at a time: the firm rejects two of its accounts in a trade together.",
    "vest": "Vest 1-Step 50K (10% target, 6% maximum loss, 80% split) at $807.50, the $850 list price less 5%. "
            "Best plan: signals from 09:30 to 16:00 New York only, 25-point stop, 2% of the account risked a trade, "
            "evaluation trades aim straight at the pass target, funded trades aim at 1:4. Vest fills on its own "
            "exchange and gives funded accounts no API, so these trades would be placed by hand. Only one account holds a position at a time: the firm rejects two of its accounts in a trade together.",
    "tradeify": "Tradeify Limitless 25K with reduced fees at $209.88: the $349.80 list price less the 40% LAUNCH code, "
                "which ends on 31 December 2026. Best plan: signals from 09:30 to 16:00 New York only, 25-point stop, "
                "evaluation trades aim straight at the pass target, funded trades aim at 1:4. The daily limit is "
                "treated as the end of the account; Tradeify only pauses it. Tradeify's rules prohibit automated trading. Only one account holds a position at a time: the firm rejects two of its accounts in a trade together.",
}


def mfp_units(firm, price, fee, profit):
    """Mirror the MFP 8-point allowance and the last-trade sizing exception."""
    daily = firm.capital * firm.daily
    normal = .97 * daily
    pad = normal / STOP * fee + 1
    available = profit + firm.capital * firm.loss - pad
    if available < .35 * normal:
        return 0.
    risk = min(normal, available, daily - pad)
    buffered = risk / (STOP + 8)
    units = buffered if available - buffered * STOP >= .35 * normal else risk / STOP
    return min(units, .98 * firm.leverage * min(firm.capital, firm.capital + profit) / price)


def transitions(firm, slip, walk, prices, drag=0.):
    """Cache repeated copies by their exact starting state and bar, across paths.

    drag is the entry cost in points: how much worse than the signal price a trade fills. It is treated as a known
    cost, like the fee: the size allows for it, a target that must reach a set profit sits that much further away,
    and a fixed 1:1, 1:2 or 1:3 target earns that much less.
    """
    c = firm.capital
    target = c * firm.target
    e8 = firm.key == "e8"
    limit = c * (firm.risk or firm.daily * .94)

    @lru_cache(maxsize=100_000)
    def step(funded, profit, base, entry, side):
        # Profit is measured from starting capital. After E8's first withdrawal
        # the floor locks at starting capital, and a fresh 1% must be earned.
        floor = 0 if e8 and funded and base > 0 else -c * firm.loss
        price = prices[entry]
        fee = 2 * firm.bps * .0001 * price + drag
        budget = min(limit, profit - floor)
        qty = min(budget / (STOP + slip + fee), firm.leverage * c / price)
        if firm.key == "mfp":
            qty = mfp_units(firm, price, fee, profit)
        if qty <= 0:
            # Retire without consuming a signal if the remaining room cannot trade.
            return "retire", 0, 0, 0, -1
        if funded:
            gain = min(qty * (firm.fundedRR * STOP - fee - TARGET_SLIP), .02 * c if e8 else math.inf)
        else:
            gain = target - profit
            if firm.evalRR:
                gain = min(gain, qty * (firm.evalRR * STOP - fee - TARGET_SLIP))
        # An unreachable target never earns more than a 300-point move.
        tp = min(300, gain / qty + fee + TARGET_SLIP)
        points, why, exit_time = walk(entry, side, tp)
        if why == "target":
            delta = min(gain, qty * (tp - fee - TARGET_SLIP))
        elif why == "stop":
            # The shared walker already debits a tick and preserves gap losses.
            delta = qty * (points + TICK - slip - fee)
        elif why == "flatten":
            delta = qty * (points - fee)
        else:
            raise ValueError(f"Missing exit for bar {entry}")
        profit += delta
        if profit <= floor + EPS or (firm.daily and delta <= -c * firm.daily + EPS):
            return "dead", 0, 0, 0, exit_time
        if firm.key == "mfp" and not mfp_units(firm, price, fee, profit):
            return "dead", 0, 0, 0, exit_time
        if not funded and profit >= target - EPS:
            return "pass", 0, 0, 0, exit_time
        if funded and profit > 0:
            eligible = not e8 or (profit >= .03 * c - EPS and profit - base >= .01 * c - EPS)
            gross = profit * (.5 if e8 else 1)
            if eligible and gross >= firm.minGross - EPS:
                profit -= gross
                return "pay", profit, profit, round(gross * firm.split, 2), exit_time
        return "keep", profit, base, 0, exit_time

    return step


class Book:
    def __init__(self, firm, step, horizon, delay, *, gaps=()):
        self.firm, self.step, self.delay = firm, step, delay
        self.settled_through = -1
        self.gaps = gaps
        self.session = self.skipped = 0
        self.between_paid = self.between_count = 0
        # Each seat keeps profit, prior payout base and first eligible session.
        self.evals, self.funded, self.queue = [], [], deque()
        self.due = [0.] * (horizon + sum(map(len, gaps)) + delay)
        self.payments = [0] * len(self.due)
        self.buys = self.passes = self.trades = self.payouts = 0
        self.cash = self.received = self.peak = self.mid = 0.

    def settle(self, slot):
        self.payouts += self.payments[slot]
        self.received += self.due[slot]
        self.cash += self.due[slot]
        self.settled_through = slot

    def open_day(self, today, *, evening=False):
        """Hold an eval slot while waiting, except for MFP's separate allocation."""
        f = self.firm
        if self.gaps:
            # Settle gap payments before purchasing any new accounts.
            # No fills, promotions or purchases on dates absent from the tape.
            for _ in self.gaps[self.session]:
                slot = self.settled_through + 1
                self.settle(slot)
                self.between_paid += self.due[slot]
                self.between_count += self.payments[slot]
                self.skipped += 1
            self.session += 1
        while self.queue and len(self.funded) < f.fundedSeats:
            self.queue.popleft()
            self.funded.append((0., 0., 0))
        count = f.evalSeats - len(self.evals) - (0 if f.key == "mfp" else len(self.queue))
        if f.key == "mfp" and self.received >= 100_000:
            count = 0
        self.evals.extend([(0., 0., 0)] * count)
        self.buys += count
        self.cash -= count * f.fee
        self.peak = max(self.peak, -self.cash)
        return count * f.fee

    def trade_day(self, i, today, signals):
        """Funded first, then evaluations. Unused accounts get first turn next day."""
        i += self.skipped  # Eligibility and due dates use the complete settlement calendar.
        f = self.firm
        used_eval, used_funded = [], []
        ready = deque(a for a in self.funded if a[2] <= i)
        paused = [a for a in self.funded if a[2] > i]
        evals = deque(self.evals)
        last_exit, last_side = -1, 0
        for entry, fill, side in signals:
            if not ready and not evals:
                break
            if fill <= last_exit and (f.key == "mfp" or f.single or side != last_side):
                continue
            last_side = side
            copies = 0
            while copies < f.copies and (ready or evals):
                funded = bool(ready)
                profit, base, _ = (ready if funded else evals).popleft()
                event, profit, base, paid, exit_time = self.step(funded, profit, base, entry, side)
                if event == "retire":
                    continue
                copies += 1
                last_exit = max(last_exit, exit_time)
                self.trades += 1
                if event == "pass":
                    self.queue.append(today)
                    self.passes += 1
                elif event == "pay":
                    due = i + self.delay
                    self.due[due] += paid
                    self.payments[due] += 1
                    used_funded.append((profit, base, due + 1))
                elif event == "keep":
                    (used_funded if funded else used_eval).append((profit, base, 0))
        self.evals = list(evals) + used_eval
        self.funded = list(ready) + paused + used_funded
        self.settle(i)

    def summary(self, n):
        pending_start = self.settled_through + 1
        return dict(net=round(self.cash, 2), cashPeak=round(self.peak, 2),
                    fullPace=round(self.cash * 21 / n, 2),
                    secondNet=round(self.cash - self.mid, 2),
                    firstPace=round(self.mid * 21 / (n // 2), 2) if n > 1 else 0,
                    pace=round((self.cash - self.mid) * 21 / (n - n // 2), 2),
                    evals=self.buys, passes=self.passes, payouts=self.payouts,
                    paid=round(self.received, 2), pending=round(sum(self.due[pending_start:]), 2),
                    betweenPaid=round(self.between_paid, 2), betweenCount=self.between_count,
                    pendingCount=sum(self.payments[pending_start:]),
                    queued=len(self.queue), trades=self.trades)


def worst21(daily):
    """Worst 21-trading-day cash change with all 21 days in the second half."""
    n = len(daily)
    if n - n // 2 < 21:
        raise ValueError("Need 21 days in the second half")
    return round(min(daily[i] - daily[i-21] for i in range(n // 2 + 20, n)), 2)


def simulate(steps, dates, streams, delay, *, before_receipts=None):
    n = len(dates)
    gaps = settlement_gaps(dates)
    books = [Book(f, step, n, delay, gaps=gaps) for f, step in zip(FIRMS, steps, strict=True)]
    daily = []
    if before_receipts is None:
        before_receipts = []
    between_receipts = []
    peak = 0.
    for i, (today, signals) in enumerate(zip(dates, streams, strict=True)):
        between = 0.
        for book in books:
            if i == n // 2:
                book.mid = book.cash
            prior = book.received
            book.open_day(today)
            between += book.received - prior
        # Gap receipts precede purchases. Today's receipts still arrive after fees.
        cash = sum(b.cash for b in books)
        peak = max(peak, -cash)
        before_receipts.append(round(cash, 2))
        between_receipts.append(round(between, 2))
        for book in books:
            book.trade_day(i, today, signals)
        daily.append(round(sum(b.cash for b in books), 2))
    firms = {b.firm.key: b.summary(n) for b in books}
    return dict(net=daily[-1], cashPeak=round(peak, 2), dailyNet=daily, byFirm=firms,
                dailyBeforeReceipts=before_receipts, dailyBetweenReceipts=between_receipts,
                worst21=worst21(daily), worst21All=worst_from_start(daily),
                fullPace=round(daily[-1] * 21 / n, 2),
                secondNet=round(daily[-1] - daily[n//2 - 1], 2),
                firstPace=round(daily[n//2 - 1] * 21 / (n // 2), 2),
                pace=round(sum(b.cash - b.mid for b in books) * 21 / (n - n // 2), 2),
                **{k: round(sum(s[k] for s in firms.values()), 2) for k in
                   ("evals", "passes", "payouts", "paid", "betweenPaid", "betweenCount", "pending", "pendingCount", "queued", "trades")})


def aggregate(rows):
    n = len(rows)
    peaks = sorted(x["cashPeak"] for x in rows)
    return dict(runs=n, meanNet=round(fmean(x["net"] for x in rows), 2),
                meanFullPace=round(fmean(x["fullPace"] for x in rows), 2),
                minFullPace=min(x["fullPace"] for x in rows),
                meanFirstPace=round(fmean(x["firstPace"] for x in rows), 2),
                minFirstPace=min(x["firstPace"] for x in rows),
                secondProfitRate=sum(x["secondNet"] > 0 for x in rows) / n,
                meanPace=round(fmean(x["pace"] for x in rows), 2),
                minPace=min(x["pace"] for x in rows), minNet=min(x["net"] for x in rows),
                meanCashPeak=round(fmean(peaks), 2), p99CashPeak=peaks[math.ceil(.99 * n) - 1],
                maxCashPeak=peaks[-1], profitRate=sum(x["net"] > 0 for x in rows) / n)


def distribution(rows):
    result = aggregate(rows)
    result["worst21"] = min(r["worst21"] for r in rows)
    result["worst21All"] = min(r["worst21All"] for r in rows)
    result["dailyNet"] = [round(fmean(v), 2) for v in zip(*(r["dailyNet"] for r in rows), strict=True)]
    result["byFirm"] = {f.key: aggregate([r["byFirm"][f.key] for r in rows]) for f in FIRMS}
    return result


def coin_stream(stream, seed):
    # Randomise once per signal, independently of which copies get used.
    rng = random.Random(seed)
    return [[(e, t, 1 if rng.random() < .5 else -1) for e, t, _ in day] for day in stream]


def scenario(days, stream, prices, walk, samples, slip, delay, drag=0.):
    dates = [date.fromisoformat(d).toordinal() for d in days]
    steps = [transitions(f, slip, walk, prices, drag) for f in FIRMS]
    historical = simulate(steps, dates, stream, delay)
    coin = distribution([simulate(steps, dates, coin_stream(stream, COIN_SEED + k), delay)
                         for k in range(len(samples))])
    bootstrap = distribution([simulate(steps, dates, [stream[i] for i in ix], delay) for ix in samples])
    return dict(assumptions=dict(stopSlip=slip, settlementDays=delay, entryCost=drag), historical=historical,
                coin=coin, bootstrap=bootstrap)


ENTRY_COSTS = (1.5, 3.)


def entry_cost_row(points, result):
    """One line of the entry-cost table: the baseline replay with every fill that many points worse."""
    h, b, c = result["historical"], result["bootstrap"], result["coin"]
    side = lambda x: dict(meanNet=x["meanNet"], profitRate=x["profitRate"], p99CashPeak=x["p99CashPeak"], minNet=x["minNet"])
    return dict(points=points, historical=dict(net=h["net"], cashPeak=h["cashPeak"], passes=h["passes"], evals=h["evals"],
                                               payouts=h["payouts"], byFirm={k: v["net"] for k, v in h["byFirm"].items()}),
                bootstrap=side(b), coin=side(c))


def main():
    global FIRMS, STOP
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=1000)
    parser.add_argument("--write", action="store_true", help="Replace only data/review-perps.json")
    parser.add_argument("--firm", choices=[f.key for f in FIRMS + EXTRA],
                        help="Replay one firm alone and write data/review-perps-<firm>.json")
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be positive")
    target = OUT
    if args.firm:
        FIRMS = (BEST[args.firm],)
        STOP = FIRMS[0].stop
        target = OUT.with_name(f"review-perps-{args.firm}.json")
    from review_inputs import AUDIT, RP, block_indices, load
    days, gos, _, tsl, arr = load()
    if args.firm and FIRMS[0].hours:
        from datetime import datetime
        from zoneinfo import ZoneInfo
        lo, hi = (int(t[:2]) * 60 + int(t[3:]) for t in FIRMS[0].hours.split("-"))
        zone = ZoneInfo("America/New_York")

        def inside(g):
            t = datetime.fromtimestamp(g["fill"] / 1e9, zone)
            return lo <= t.hour * 60 + t.minute < hi
        gos = {d: [g for g in gos[d] if inside(g)] for d in days}
    stream = [[(g["e"], g["fill"], g["side"]) for g in gos[d]] for d in days]
    signals = {g["e"]: g for d in days for g in gos[d]}
    if len(signals) != sum(map(len, stream)):
        raise ValueError("Expected one resolved signal per entry bar")

    @lru_cache(maxsize=250_000)
    def walk(entry, side, tp):
        return RP.walk(tsl, arr, signals[entry], side, STOP, tp)

    samples = list(block_indices(len(days), args.runs))
    out = scenario(days, stream, arr[0], walk, samples, 1.5, 2)
    out["inputs"] = AUDIT
    out["window"] = dict(dates=days, first=days[0], last=days[-1], days=len(days),
                         signals=len(signals), paceDays=len(days) - len(days) // 2)
    out["firms"] = {f.key: asdict(f) for f in FIRMS}
    out["assumptions"].update(
        stop=STOP, targetSlip=TARGET_SLIP, coinSeed=COIN_SEED, blockSeed=4242601, blockDays=5,
        buyFirstDay=round(sum(f.fee * f.evalSeats for f in FIRMS), 2),
        seats=sum(f.evalSeats + f.fundedSeats for f in FIRMS),
        timing="Settlement counts open NQ sessions including shortened dates and dates missing from the price tape. Gap payments precede the next purchases. Same-session payments arrive after purchases. Trading resumes on the first observed session after settlement.",
        settlementOnlyDates=[date.fromordinal(d).isoformat()
                             for gap in settlement_gaps([date.fromisoformat(d).toordinal() for d in days]) for d in gap],
        calendarSource=CALENDAR_SOURCE,
        queue="Passes hold their evaluation slot until promotion except at MFP.",
        pause="Trading on each requesting account pauses through settlement by choice.",
        eligibility="E8 requires 3% total profit and 1% new profit. MFP purchases stop at $100,000 received.",
        execution="One trade per account per day, funded first. No opposing overlap per firm. MFP trades singly.",
        mfp="8-point sizing allowance except on the last trade. Evaluation 1:2 and funded 1:3 use the proposed plan.",
        limitations="NQ bars proxy perpetual fills. Funding, news restrictions, discretionary denials and venue outages are excluded.",
    )
    if args.write:
        print("Baseline", out["historical"]["net"], out["coin"]["p99CashPeak"], flush=True)
    out["stress"] = scenario(days, stream, arr[0], walk, samples, 2, 5)
    # The baseline again with a worse entry fill. Neither published scenario includes an entry cost.
    out["entryCost"] = [entry_cost_row(0., out)] + [
        entry_cost_row(points, scenario(days, stream, arr[0], walk, samples, 1.5, 2, points)) for points in ENTRY_COSTS]
    out["assumptions"]["entryCostNote"] = (
        "Entry cost is the points lost between the signal price and the fill. Baseline and stress use zero. "
        "The table reruns the baseline with the cost known in advance: sizes allow for it and it comes off every trade.")
    if args.firm:
        f = FIRMS[0]
        out["firm"] = dict(key=f.key, name=f.name, note=NOTES[f.key],
                           capFees=round(f.fee * f.evalSeats * len(days), 2))
        if f.key == "tradeify":
            # The same purchases at the price that returns when the code ends.
            out["firm"]["listFee"] = 349.80
            out["firm"]["listNet"] = round(out["historical"]["net"] - out["historical"]["evals"] * (349.80 - f.fee), 2)
    data = json.dumps(out, indent=2, allow_nan=False) + "\n"
    if args.write:
        target.write_text(data, encoding="utf-8", newline="\n")
    else:
        print(data, end="")


if __name__ == "__main__":
    main()
