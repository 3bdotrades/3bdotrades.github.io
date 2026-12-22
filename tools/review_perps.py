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
    # The5ers CFD day plan, as on the futures accounts: one big day, then small days that each just clear the
    # profitable-day minimum, with a near target and a far stop.
    smallTp: float = 0.     # target distance of a small day in points; 0 trades every day the same way
    smallMult: float = 7.5  # a small day's stop, as a multiple of its target distance
    fundedBig: float = 0.   # funded, where the best day is limited: a big day's share of the payout; 0 means a third
    g1: bool = False        # also take G1's backup signals (09:30 to 14:30 New York), as the futures relay sends them
    near: bool = False      # the account nearest its goal takes the next signal, instead of the one that waited longest
    days: int = 0           # funded, where a payout goes by profitable days (Winter): the days collected before asking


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
    # The peak plan of 19 Dec 2026 (peak.py, peak_g1.py, peakplan.py: each lever alone, then together, on coin flips
    # with slippage that grows with the position): Propr and MyFundedPerps on 50K accounts, Tradeify on 50K, E8 and
    # Propr also take G1's backup signals, and at E8, Propr and MyFundedPerps the account nearest its goal goes next.
    "e8": replace(FIRMS[0], fundedRR=3, stop=50, copies=1, single=True, near=True, g1=True),
    "propr": replace(FIRMS[1], capital=50000, fee=371.25, evalRR=None, fundedRR=4, stop=50, copies=1, single=True,
                     evalSeats=8, fundedSeats=8, near=True, g1=True),
    "mfp": replace(FIRMS[2], capital=50000, fee=436., evalSeats=4, fundedSeats=4, evalRR=None, fundedRR=4, stop=25,
                   hours="09:30-16:00", near=True),
    "vest": EXTRA[0],
    "tradeify": replace(EXTRA[1], capital=50000, fee=425.04),
}
NOTES = {
    "all": (
        "E8, Propr, MyFundedPerps and Tradeify on one cash balance, each on its own plan, all on the same "
        "signals. One account in a trade at a time at each firm. MyFundedPerps and Tradeify trade 09:30 to 16:00 "
        "New York; E8 and Propr take every Engine 4 signal plus G1's backup signals. 50K accounts at Propr, "
        "MyFundedPerps and Tradeify. The account nearest its goal goes next. Entries are planned as limit orders "
        "at the signal price; stop slippage grows with the position. A firm is in only if its plan, run alone, wins on coin "
        "flips under hard stress (4 points of stop slippage, 10 sessions to settlement), with limit entries and "
        "with market entries costing 1.5 points. Vest is out: it fails that test. Trades stay open until their "
        "stop or target. A signal against a trade that is open at another firm is skipped. Both as the bots trade."),
    "5cfd": (
        "18 accounts at 5% off list. High Stakes, 14: Classic 100K, 25K, 5K and 2.5K; New 25K, three 10K, three "
        "5K, three 2.5K. Winter: two 100K, two 50K. The Summer plan is off sale since 20 Dec 2026 and is left "
        "out. High Stakes Classic 100K: Engine 4 from 09:30 to 16:00 New York, 25-point stop, funded "
        "1:4. The 25K sizes and Classic 5K and 2.5K: the same hours, 50-point stop, funded 1:4. High Stakes New "
        "10K, 5K and 2.5K: every Engine 4 signal, 50-point stop, funded 1:2. "
        "Winter: every Engine 4 signal, 50-point stop in the evaluation. "
        "Where three profitable days are needed, an evaluation takes one big day, then small days with a near "
        "target and a far stop. Evaluations take a signal before funded accounts. Winter pays by the profitable "
        "days since the last payout ($200 on 100K): $1,000 at 80% with 0 to 7 days, $2,000 at 90% with 8 to 12, "
        "$3,000 at 100% with 13 or more. A funded Winter account takes a +1% day while its profit is under 2%, "
        "then +0.22% days on a 200-point stop, and asks at 13 days. Winter closes an account that loses "
        "3% of the day's opening balance; each trade is sized from that balance. Left out: ProGrowth, Bootcamp "
        "and Hyper Growth, which lose too often on coin flips. Assumed: a 3.5% fee on Winter payouts; "
        "a funded account and a new evaluation of the same size "
        "count as one account. Not modelled: the NAS100 spread (see the entry-cost rows) and scaling."),
    "e8": (
        "E8 Pro 50K at $232.90 ($274 list less 15%), 100% split. Funded profit is capped at 2% a trade. Plan: "
        "50-point stop, evaluations aim at the pass target, funded 1:3, Engine 4 plus G1's backup signals, the "
        "account nearest its goal goes next, one account in a trade at a time."),
    "propr": (
        "Propr 1-Step Max 50K at $371.25, which needs code MAX4 and four evaluations per order. Plan: 50-point "
        "stop, evaluations aim at the pass target, funded 1:4, Engine 4 plus G1's backup signals, the account "
        "nearest its goal goes next, one account in a trade at a time."),
    "mfp": (
        "MyFundedPerps Elite 50K at $436, four evaluations and four funded. The 25% code covers the first two "
        "purchases; after that the price is $464, which these numbers do not include. Plan: signals from 09:30 to "
        "16:00 New York, 25-point stop, evaluations aim at the pass target, funded 1:4, the account nearest its "
        "goal goes next, one position at a time sized with an eight-point allowance."),
    "vest": (
        "Vest 1-Step 50K at $807.50 ($850 list less 5%): 10% target, 6% maximum loss, 80% split. Plan: signals "
        "from 09:30 to 16:00 New York, 25-point stop, 2% risked a trade, evaluations aim at the pass target, "
        "funded 1:4, one account in a trade at a time. Funded accounts have no API, so trades would be placed by "
        "hand. Not in the Perps system: it loses on coin flips under hard stress."),
    "tradeify": (
        "Tradeify Limitless 50K with reduced fees at $425.04: $708.40 list less the 40% LAUNCH code, which ends "
        "on 31 December 2026. Plan: signals from 09:30 to 16:00 New York, 25-point stop, evaluations aim at the "
        "pass target, funded 1:4, one account in a trade at a time. The daily limit is treated as the end of the "
        "account; Tradeify only pauses it. Tradeify's rules prohibit automated trading."),
}


@dataclass(frozen=True, slots=True)
class Prog:
    """A The5ers CFD program. Rules read from the5ers.com on 18 Dec 2026; prices are list less the owner's 5% (CFD codes stop at 5%, unlike futures)."""
    targets: tuple          # profit target of each evaluation step, as a share of that step's balance
    balances: tuple = ()    # balance of each evaluation step; empty means the firm's capital throughout
    minDays: int = 0        # profitable days needed per step; a day counts at 0.5% of the balance
    fundedLoss: float = 0.  # maximum loss once funded; 0 means the evaluation's
    payCaps: tuple = ()     # most the trader may withdraw, by payout number; the last repeats; empty means no cap
    minPay: float = 150.
    payGap: int = 10        # sessions from funding or the last payout to the next request (14 calendar days)
    refund: float = 0.      # share of the fee returned in cash with payout number refundAt
    refundAt: int = 1
    activation: float = 0.  # paid when the account is funded
    consistency: bool = False  # funded: the best day must stay under half of the profit withdrawn
    accounts: int = 1       # active accounts allowed, evaluation and funded together
    # Winter (the5ers.com/winter-plan, 19 Dec 2026): a payout's cap and split go by the profitable days since the
    # last payout, and the count restarts after each one. (days, cap as a share of the balance, split), rising.
    tiers: tuple = ()
    dayMin: float = .005    # what counts as a profitable day, as a share of the balance
    moving: bool = False    # the daily limit is a share of the day's opening balance, not of the account size
    payFee: float = 0.      # taken off a payout; worker 18's 3.5% on Winter, not on the firm's page, kept as the worse reading


WINTER_TIERS = ((0, .01, .80), (8, .02, .90), (13, .03, 1.))
# A funded Winter account's day (worker 18's card, 19 Dec 2026): a +1% day while its profit is under 2%, then +0.22%
# days, all on a 200-point stop; the small days trade 5 lots a 100K once profit is over 2.8%.
CARD = dict(big=.01, until=.02, small=.0022, stop=200., lean=.028, leanLots=.00005)

CFD = {
    "5hs": Prog((.10, .05), minDays=3, payCaps=(4000.,), minPay=500., refund=.7),
    "5hsc": Prog((.08, .05), minDays=3, payCaps=(4000.,), minPay=500., refund=.7),
    "5hs25": Prog((.10, .05), minDays=3, refund=.7),
    "5hs10": Prog((.10, .05), minDays=3, refund=.7, accounts=3),
    "5win": Prog((.10, .05), minPay=500., consistency=True, accounts=2, tiers=WINTER_TIERS, dayMin=.002, moving=True,
                 payFee=.035),
    # Summer's fee comes back as Hub Credits (10% at step 1, 20% at step 2, 70% with the third payout), not cash:
    # counted as nothing (the5ers.com/summer-plan, 19 Dec 2026).
    "5sum": Prog((.10, .05), payCaps=(2000.,), minPay=250., consistency=True, accounts=2, moving=True),
    "5sum200": Prog((.10, .05), payCaps=(3000.,), minPay=250., consistency=True, refund=.9, refundAt=3),
    "5sum1": Prog((.10,), minDays=3, payCaps=(2000.,), minPay=250., consistency=True, refund=.9, refundAt=3, accounts=2),
    "5pg": Prog((.10,), minDays=3),
    "5hg": Prog((.10,), accounts=2),
    "5bc": Prog((.06, .06, .06), balances=(25000, 50000, 75000), fundedLoss=.04, activation=164.),
    # The other sizes. The owner's limits, 18 Dec 2026: High Stakes Classic and New 14 accounts together,
    # Hyper Growth 4, Bootcamp 4, ProGrowth 3, 25 in all.
    "5hs5": Prog((.10, .05), minDays=3, refund=.7, accounts=3),
    "5hs2": Prog((.10, .05), minDays=3, refund=.7, accounts=3),
    "5hc25": Prog((.08, .05), minDays=3, refund=.7),
    "5hc5": Prog((.08, .05), minDays=3, refund=.7),
    "5hc2": Prog((.08, .05), minDays=3, refund=.7),
    "5pg20": Prog((.10,), minDays=3),
    "5pg10": Prog((.10,), minDays=3),
    "5bc250": Prog((.06, .06, .06), balances=(100000, 150000, 200000), fundedLoss=.04, activation=280.),
    "5bc20": Prog((.06, .06, .06), balances=(5000, 10000, 15000), fundedLoss=.04, activation=40., accounts=2),
    "5sum50": Prog((.10, .05), payCaps=(1000.,), minPay=250., consistency=True, accounts=2, moving=True),
    "5win50": Prog((.10, .05), minPay=250., consistency=True, accounts=2, tiers=WINTER_TIERS, dayMin=.002, moving=True,
                   payFee=.035),
    "5sum8": Prog((.08, .05), payCaps=(2000.,), minPay=250., consistency=True, refund=.9, refundAt=3, accounts=2),
    "5sum850": Prog((.08, .05), payCaps=(1000.,), minPay=250., consistency=True, refund=.9, refundAt=3, accounts=2),
    "5sum150": Prog((.10,), minDays=3, payCaps=(1000.,), minPay=250., consistency=True, refund=.9, refundAt=3, accounts=2),
    "5pg5": Prog((.10,), minDays=3),
}
# key, name, capital, fee, seats, seats, copies, evalRR, fundedRR, bps, index leverage, minGross, target, loss, daily, split
CFD_FIRMS = (
    Firm("5hs", "The5ers High Stakes New 100K", 100000, 324., 1, 1, 1, None, 2, 0., 25, 0, .10, .08, .04, .80),
    Firm("5hsc", "The5ers High Stakes Classic 100K", 100000, 364., 1, 1, 1, None, 2, 0., 25, 0, .08, .08, .04, .80),
    Firm("5hs25", "The5ers High Stakes New 25K", 25000, 140.80, 1, 1, 1, None, 2, 0., 25, 0, .10, .10, .05, .80),
    Firm("5hs10", "The5ers High Stakes New 10K", 10000, 55.20, 3, 3, 1, None, 2, 0., 25, 0, .10, .10, .05, .80),
    Firm("5win", "The5ers Winter Plan 100K", 100000, 111.20, 2, 2, 1, None, 2, 0., 25, 0, .10, .10, .03, .80),
    Firm("5sum", "The5ers Summer 2-Step 100K", 100000, 119.20, 2, 2, 1, None, 2, 0., 25, 0, .10, .10, .03, .80),
    Firm("5sum200", "The5ers Summer 2-Step 200K", 200000, 239.20, 1, 1, 1, None, 2, 0., 25, 0, .10, .10, .03, .80),
    Firm("5sum1", "The5ers Summer 1-Step 100K", 100000, 199.20, 2, 2, 1, None, 2, 0., 25, 0, .10, .06, .03, .75),
    Firm("5pg", "The5ers Pro Growth 50K", 50000, 263.20, 1, 1, 1, None, 2, 0., 7.5, 0, .10, .06, .03, .75),
    Firm("5hg", "The5ers Hyper Growth 20K", 20000, 680., 2, 2, 1, None, 2, 0., 7.5, 0, .10, .06, .03, .50),
    Firm("5bc", "The5ers Bootcamp 100K", 100000, 76., 1, 1, 1, None, 2, 0., 7.5, 0, .06, .05, 0., .50),
    Firm("5hs5", "The5ers High Stakes New 5K", 5000, 28., 3, 3, 1, None, 2, 0., 25, 0, .10, .10, .05, .80),
    Firm("5hs2", "The5ers High Stakes New 2.5K", 2500, 15.20, 3, 3, 1, None, 2, 0., 25, 0, .10, .10, .05, .80),
    Firm("5hc25", "The5ers High Stakes Classic 25K", 25000, 156., 1, 1, 1, None, 2, 0., 25, 0, .08, .10, .05, .80),
    Firm("5hc5", "The5ers High Stakes Classic 5K", 5000, 31.20, 1, 1, 1, None, 2, 0., 25, 0, .08, .10, .05, .80),
    Firm("5hc2", "The5ers High Stakes Classic 2.5K", 2500, 17.60, 1, 1, 1, None, 2, 0., 25, 0, .08, .10, .05, .80),
    Firm("5pg20", "The5ers Pro Growth 20K", 20000, 151.20, 1, 1, 1, None, 2, 0., 7.5, 0, .10, .06, .03, .75),
    Firm("5pg10", "The5ers Pro Growth 10K", 10000, 78.40, 1, 1, 1, None, 2, 0., 7.5, 0, .10, .06, .03, .75),
    Firm("5bc250", "The5ers Bootcamp 250K", 250000, 180., 1, 1, 1, None, 2, 0., 7.5, 0, .06, .05, 0., .50),
    Firm("5bc20", "The5ers Bootcamp 20K", 20000, 17.60, 2, 2, 1, None, 2, 0., 7.5, 0, .06, .05, 0., .50),
    Firm("5sum50", "The5ers Summer 2-Step 50K", 50000, 79.20, 2, 2, 1, None, 2, 0., 25, 0, .10, .10, .03, .80),
    Firm("5win50", "The5ers Winter Plan 50K", 50000, 71.20, 2, 2, 1, None, 2, 0., 25, 0, .10, .10, .03, .80),
    Firm("5sum8", "The5ers Summer 2-Step 8/5 100K", 100000, 159.20, 2, 2, 1, None, 2, 0., 25, 0, .08, .10, .03, .80),
    Firm("5sum850", "The5ers Summer 2-Step 8/5 50K", 50000, 95.20, 2, 2, 1, None, 2, 0., 25, 0, .08, .10, .03, .80),
    Firm("5sum150", "The5ers Summer 1-Step 50K", 50000, 143.20, 2, 2, 1, None, 2, 0., 25, 0, .10, .06, .03, .75),
    Firm("5pg5", "The5ers Pro Growth 5K", 5000, 41.60, 1, 1, 1, None, 2, 0., 7.5, 0, .10, .06, .03, .75),
)
# The fees above were entered at 20% off; CFD discount codes are limited to 5% (owner, 18 Dec 2026).
CFD_FIRMS = tuple(replace(f, fee=round(f.fee / .80 * .95, 2)) for f in CFD_FIRMS)

# Sets of accounts that may be held together.
CFD_FLEETS = {
    "hs": ("5hs", "5hs25", "5hs10", "5hs5", "5hs2", "5hc25", "5hc5", "5hc2"),   # 14 accounts
    "pg": ("5pg", "5pg20", "5pg10"),                                            # 3
    "bc": ("5bc250", "5bc", "5bc20"),                                           # 4
    "sw": ("5sum", "5sum200", "5sum50", "5win", "5win50"),                      # the seasonal plans, 9 by their own pages
}
# The 5ers CFD tab: every account size that still wins with coin-flip direction, on one setting.
# ProGrowth, Bootcamp and Hyper Growth are left out: they lose in about half of coin-flip runs or more.
# Summer and Winter share a $600,000 cap on account sizes (the5ers.com/winter-plan, 18 Dec 2026): 2 x 100K and
# 2 x 50K in each plan fill it. Classic takes the one 100K High Stakes slot.
# The day plan of each size was searched the way the futures plan was (18 Dec 2026): on the engines' real signals,
# resampled, with coin flips as the floor. 96 to 168 shapes a size: signals, stop, risk, small days, funded target.
RTH = "09:30-16:00"
CFD_PLAN = {
    "5hsc": dict(stop=25, fundedRR=4, smallTp=40., hours=RTH),
    "5hs25": dict(stop=50, fundedRR=4, smallTp=15., hours=RTH),
    "5hs10": dict(stop=50, fundedRR=2, smallTp=25.),
    "5hs5": dict(stop=50, fundedRR=2, smallTp=25.),
    "5hs2": dict(stop=50, fundedRR=2, smallTp=25.),
    "5hc25": dict(stop=50, fundedRR=4, smallTp=15., hours=RTH),
    "5hc5": dict(stop=50, fundedRR=4, smallTp=15., hours=RTH),
    "5hc2": dict(stop=50, fundedRR=4, smallTp=15., hours=RTH),
    # the5ers took the Summer plan off sale (20 Dec 2026): 5sum and 5sum50 (stop 25, 1:2, G1 backup) are out
    "5win": dict(stop=50, fundedRR=2, days=13),
    "5win50": dict(stop=50, fundedRR=2, days=13),
}
FLEET_BEST = {"5cfd": tuple(replace(f, **CFD_PLAN[k]) for k in CFD_PLAN for f in CFD_FIRMS if f.key == k),
              # The five perps firms as one system: each on its own best plan, all fed the same signals.
              # Only firms whose own plan wins on coin flips under hard stress (hard.py search, 18 Dec 2026).
              "all": tuple(BEST[k] for k in ("e8", "propr", "mfp", "tradeify"))}
FLEET_NAMES = {"5cfd": "The5ers CFD", "all": "Perps"}
# Who takes a signal first, where it was tested against the plan's funded-first (rot.py, 18 Dec 2026, 500 runs at
# stress with 1.5 points of entry cost). The5ers CFD: evaluations first made 7% more on coin flips and 13% more on
# the engines. Every perps firm did best with funded accounts first.
FLEET_ROTATION = {"5cfd": "evals"}
# entry bar -> (minute of the New York day, is a G1 backup signal); filled when a CFD set is replayed
SIGNAL_TAGS = {}
# Which account takes a signal. ROTATION: funded accounts first (the plan) or evaluations first. SORT: the order
# inside each group: the queue as it stands (the plan), or by profit, nearest its goal first or furthest first.
ROTATION, SORT = "funded", "queue"
FLEET = False  # several perps firms replayed together, each on its own stop and hours


# Perps trades stay open until their stop or target, as the bots trade (the owner, 21 Dec 2026). On for the perps pages
# only: The5ers CFD and the old three-firm set still close at 15:30 New York.
HOLD = False
CARRY = .164  # points of funding per hour mark, both directions; 11 live MyFundedPerps trades, 24-27 Nov 2026
LIMIT_WAIT = 3  # minute bars a limit entry rests before it is cancelled
# Perps firms replayed together never hold opposite trades: a signal against a trade that is open at another firm is
# skipped, as the bots do (the owner, 22 Dec 2026). Propr forbids the opposite side at another prop firm. Needs HOLD.
CROSS = False


class OpenTape:
    """Minute bars for trades with no clock exit. A session is a trading day, 18:00 to 17:00 New York.

    Prices before a contract change are shifted by the step at the change, so a held trade sees no false jump.
    Where a firm sets its daily limit from equity, an open trade's stop follows at each reset, so what it can lose from
    there stays inside the limit: MyFundedPerps at midnight New York (its bot does this), Tradeify at 16:45. Tradeify
    cuts leverage to 5x from Friday 16:45, so its trades close on the last bar before that. Propr sets the limit from
    the balance and E8 from the starting balance: an open trade changes nothing there.
    """

    def __init__(self, tsl, arr, symbols):
        import numpy as np
        import pandas as pd
        o, h, l, c = (np.array(x, dtype=float) for x in arr)
        for i in range(1, len(tsl)):
            if symbols[i] != symbols[i - 1]:
                step = o[i] - c[i - 1]
                for x in (o, h, l, c):
                    x[:i] += step
        t = pd.to_datetime(np.array(tsl, dtype=np.int64), utc=True).tz_convert("America/New_York")
        first = lambda late: np.append(False, np.diff((t + late).tz_localize(None).normalize().asi8) != 0).tolist()
        clock = np.asarray(t.hour * 60 + t.minute)
        day = (t + pd.Timedelta(hours=6)).tz_localize(None).normalize()
        self.o, self.h, self.l, self.c = (x.tolist() for x in (o, h, l, c))
        self.hour = (np.array(tsl, dtype=np.int64) // 3_600_000_000_000).tolist()
        self.minute = ((clock - 1080) % 1440).tolist()
        self.session = np.unique(day.asi8, return_inverse=True)[1].tolist()
        self.resets = dict(mfp=first(pd.Timedelta(0)), tradeify=first(pd.Timedelta(hours=7, minutes=15)))
        before = np.asarray(day.weekday == 4) & ((clock < 1005) | (clock >= 1080))
        self.weekend = dict(tradeify=(before & ~np.append(before[1:], False)).tolist())

    def walk(self, key, entry, side, tp, stop, funded, back, wait=0):
        """(points, reason, (sessions ahead, minute of that session), hour marks, points open at the last reset).

        back: how far the stop may sit from the price at a reset. wait: minutes a limit entry rests, as in limit_walk;
        0 enters at the open plus a tick. An evaluation's target moves out by the funding paid, so a hit still passes.
        A trade still open when the bars end closes at the last price in the session after, so it counts for nothing
        in the real order of days and does not block the firm when days are resampled.
        """
        o, h, l, c, hour = self.o, self.h, self.l, self.c, self.hour
        n, k = len(o), entry
        if wait:
            for k in range(entry, min(entry + wait, n)):
                if (l[k] <= o[entry] - TICK) if side > 0 else (h[k] >= o[entry] + TICK):
                    break
            else:
                return 0., "miss", (0, self.minute[entry]), 0, 0.
        ent = side * o[entry] + (0. if wait else TICK)
        stp, tgt, ref, begun = ent - stop, ent + tp, 0., hour[k]
        resets, weekend, carry = self.resets.get(key), self.weekend.get(key), 0. if funded else CARRY
        at = lambda j: (self.session[j] - self.session[entry], self.minute[j])
        for j in range(k, n):
            if resets and j > k and resets[j]:
                ref = side * c[j - 1] - ent
                stp = max(stp, ent + ref - back)
            O, FAV, ADV = (o[j], h[j], l[j]) if side > 0 else (-o[j], -l[j], -h[j])
            fresh = wait and j == k  # the bar that filled a limit order: its stop can hit, its target cannot
            if ADV <= stp:
                return (stp if fresh else min(stp, O)) - TICK - ent, "stop", at(j), hour[j] - begun, ref
            if not fresh and FAV >= tgt + carry * (hour[j] - begun):
                return tp, "target", at(j), hour[j] - begun, ref
            if weekend and weekend[j]:
                return side * c[j] - TICK - ent, "flatten", at(j), hour[j] - begun, ref
        return side * c[-1] - TICK - ent, "flatten", (at(n - 1)[0] + 1, 0), hour[-1] - begun, ref


def limit_walk(tsl, arr, g, s, stop_pts, target_pts, wait=LIMIT_WAIT):
    """A limit entry at the signal price, then the shared walker's exit rules.

    The order fills only when a bar trades a tick through the price inside the wait, so the fill has no entry cost
    and the trades that run at once are missed. In the fill bar the stop can hit and the target cannot, since the
    dip that filled the order may have come after the bar's best price.
    """
    o, h, l, c = arr
    e, fl = g["e"], g["fl"]
    price = o[e]
    for k in range(e, min(e + wait, len(tsl))):
        if tsl[k] >= fl:
            return 0., "miss", tsl[e]
        if (l[k] <= price - TICK) if s > 0 else (h[k] >= price + TICK):
            break
    else:
        return 0., "miss", tsl[e]
    ent = s * price
    stp, tgt = ent - stop_pts, ent + target_pts
    last_ns, last_close = tsl[k], price
    for j in range(k, len(tsl)):
        t = tsl[j]
        if t > fl:
            return s * last_close - TICK - ent, "flatten", last_ns
        O, FAV, ADV, CL = (o[j], h[j], l[j], c[j]) if s > 0 else (-o[j], -l[j], -h[j], -c[j])
        if ADV <= stp:
            return min(stp, O if j > k else stp) - TICK - ent, "stop", t
        if j > k and FAV >= tgt:
            return target_pts, "target", t
        if t == fl:
            return CL - TICK - ent, "flatten", t
        last_ns, last_close = t, c[j]
    return None, "open", None


def mfp_units(firm, price, fee, profit):
    """Mirror the MFP 8-point allowance and the last-trade sizing exception."""
    daily = firm.capital * firm.daily
    normal = .97 * daily
    STOP = firm.stop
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
    if firm.key in CFD:
        return slip, walk, prices, drag
    c = firm.capital
    target = c * firm.target
    e8 = firm.key == "e8"
    # Firms replayed together keep their own stop; a firm alone uses the module's.
    own = firm.stop if FLEET else None
    STOP = firm.stop if FLEET else globals()["STOP"]
    limit = c * (firm.risk or firm.daily * .94)
    hold = HOLD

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
        carry = open_then = 0.
        if hold:
            back = limit / qty - slip if firm.key in ("mfp", "tradeify") else 0.
            points, why, exit_time, hours, ref = walk(firm.key, entry, side, tp, STOP, funded, back)
            carry, open_then = qty * CARRY * hours, qty * ref
        else:
            points, why, exit_time = walk(entry, side, tp) if own is None else walk(entry, side, tp, own)
        if why == "miss":
            return "miss", profit, base, 0, -1
        if why == "target":
            delta = min(gain, qty * (tp - fee - TARGET_SLIP))
        elif why == "stop":
            # The shared walker already debits a tick and preserves gap losses.
            delta = qty * (points + TICK - slip - fee)
        elif why == "flatten":
            delta = qty * (points - fee)
        else:
            raise ValueError(f"Missing exit for bar {entry}")
        if funded or why != "target":
            delta -= carry
        profit += delta
        # The daily limit counts from the equity at the last reset, open profit included, where a firm sets it so.
        if profit <= floor + EPS or (firm.daily and delta - open_then <= -c * firm.daily + EPS):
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
        self.held = None  # a trade open past its session: (session it closes in, minute, result)
        self.side, self.until = 0, (-1, -1)  # the last trade's side and when it ends: (session, minute)

    def book(self, i, today, result, evals, funded):
        """Apply a closed trade's result on session i; the account goes to the back of its list."""
        was_funded, event, profit, base, paid = result
        if event == "pass":
            self.queue.append(today)
            self.passes += 1
        elif event == "pay":
            due = i + self.delay
            self.due[due] += paid
            self.payments[due] += 1
            funded.append((profit, base, due + 1))
        elif event == "keep":
            (funded if was_funded else evals).append((profit, base, 0))

    def release(self, i, today, evals, funded):
        """Book the held trade if it closes in session i; return the minute it closed, else None."""
        if self.held is None or self.held[0] != i:
            return None
        _, minute, result = self.held
        self.held = None
        self.book(i, today, result, evals, funded)
        return minute

    def holding(self, funded):
        """Seats of that kind taken by an account in a held trade."""
        return int(self.held is not None and bool(self.held[2][0]) == funded)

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
            # No fills, promotions or purchases on dates absent from the tape; a held trade can close there.
            for _ in self.gaps[self.session]:
                slot = self.settled_through + 1
                self.release(slot, today, self.evals, self.funded)
                self.settle(slot)
                self.between_paid += self.due[slot]
                self.between_count += self.payments[slot]
                self.skipped += 1
            self.session += 1
        while self.queue and len(self.funded) + self.holding(True) < f.fundedSeats:
            self.queue.popleft()
            self.funded.append((0., 0., 0))
        count = f.evalSeats - len(self.evals) - self.holding(False) - (0 if f.key == "mfp" else len(self.queue))
        if f.key == "mfp" and self.received >= 100_000:
            count = 0
        self.evals.extend([(0., 0., 0)] * count)
        self.buys += count
        self.cash -= count * f.fee
        self.peak = max(self.peak, -self.cash)
        return count * f.fee

    def trade_day(self, i, today, signals):
        """Funded first, then evaluations. Unused accounts get first turn next day."""
        for _ in self.turns(i, today, signals):
            pass

    def turns(self, i, today, signals, others=()):
        """One session, stopping before each signal, so that firms replayed together can take their turns side by side."""
        i += self.skipped  # Eligibility and due dates use the complete settlement calendar.
        f = self.firm
        lo, hi = (int(t[:2]) * 60 + int(t[3:]) for t in f.hours.split("-")) if f.hours else (0, 1440)
        used_eval, used_funded = [], []
        ready = deque(a for a in self.funded if a[2] <= i)
        paused = [a for a in self.funded if a[2] > i]
        evals = deque(self.evals)
        sort = "near" if f.near else SORT
        if sort != "queue":
            ready = deque(sorted(ready, key=lambda a: a[0], reverse=sort == "near"))
            evals = deque(sorted(evals, key=lambda a: a[0], reverse=sort == "near"))
        last_exit, last_side = -1, 0
        closed = self.release(i, today, used_eval, used_funded)
        if closed is not None:
            last_exit = closed
        for entry, fill, side in signals:
            yield
            if SIGNAL_TAGS and not (f.g1 if SIGNAL_TAGS[entry][1] else lo <= SIGNAL_TAGS[entry][0] < hi):
                continue
            if not ready and not evals:
                break
            if self.held is not None:
                break  # one trade at a time: nothing opens until this one closes, in a later session
            if HOLD:
                fill = (SIGNAL_TAGS[entry][0] - 1080) % 1440  # exits are read as minutes of the session
            if fill <= last_exit and (f.key == "mfp" or f.single or side != last_side):
                continue
            if any(b.side == -side and b.until >= (i, fill) for b in others):
                continue  # another firm's trade is open the other way
            last_side = side
            copies = 0
            while copies < f.copies and (ready or evals):
                funded = bool(ready) if ROTATION == "funded" else not evals
                profit, base, held = (ready if funded else evals).popleft()
                event, profit, base, paid, exit_time = self.step(funded, profit, base, entry, side)
                if event == "retire":
                    continue
                if event == "miss":
                    # A limit entry that never filled: the account keeps its turn for the next signal.
                    (ready if funded else evals).appendleft((profit, base, held))
                    break
                copies += 1
                self.trades += 1
                result = (funded, event, profit, base, paid)
                if HOLD:
                    ahead, exit_time = exit_time
                    self.side, self.until = side, (i + ahead, exit_time)
                    if ahead:
                        self.held = (i + ahead, exit_time, result)
                        break
                last_exit = max(last_exit, exit_time)
                self.book(i, today, result, used_eval, used_funded)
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


class CfdBook(Book):
    """The5ers CFD accounts: several evaluation steps, profitable-day minimums, payouts every 14 days.

    An evaluation account is [profit, step, profitable days]; a funded one is
    [profit, profit left after the last payout, best day since, first session a payout may be asked, payouts so far,
    profitable days since the last payout].
    Scaling plans are left out: a funded account keeps its starting size.
    """

    def __init__(self, firm, step, horizon, delay, *, gaps=()):
        super().__init__(firm, step, horizon + CFD[firm.key].payGap, delay, gaps=gaps)
        self.prog = CFD[firm.key]
        self.slip, self.walk, self.prices, self.drag = step

    def open_day(self, today, *, evening=False):
        f, p = self.firm, self.prog
        if self.gaps:
            for _ in self.gaps[self.session]:
                slot = self.settled_through + 1
                self.settle(slot)
                self.between_paid += self.due[slot]
                self.between_count += self.payments[slot]
                self.skipped += 1
            self.session += 1
        spent = 0.
        while self.queue and len(self.funded) < f.fundedSeats:
            self.queue.popleft()
            self.funded.append([0., 0., 0., None, 0, 0])
            spent += p.activation
        count = max(0, min(f.evalSeats - len(self.evals) - len(self.queue),
                           p.accounts - len(self.evals) - len(self.queue) - len(self.funded)))
        self.evals.extend([0., 0, 0] for _ in range(count))
        self.buys += count
        spent += count * f.fee
        self.cash -= spent
        self.peak = max(self.peak, -self.cash)
        return spent

    def goal(self, a):
        """Gross profit that fills the next payout's cap; infinite without a cap."""
        if self.prog.tiers:
            # Paid by profitable days: nothing fills it until the days are in, then the account sits out.
            return a[0] if a[5] >= self.firm.days else math.inf
        caps = self.prog.payCaps
        return caps[min(a[4], len(caps) - 1)] / self.firm.split if caps else math.inf

    def consistent(self, a):
        return not self.prog.consistency or a[2] < .5 * (a[0] - a[1]) - EPS

    def pay(self, a, i):
        f, p = self.firm, self.prog
        if a[3] is None:
            a[3] = i + p.payGap
        if p.tiers:
            if i < a[3] or a[5] < f.days or a[0] - a[1] < p.minPay or not self.consistent(a):
                return
            cap, split = next((c, s) for d, c, s in reversed(p.tiers) if a[5] >= d)
            gross = min(a[0], cap * f.capital)
            a[4] += 1
            due = i + self.delay
            self.due[due] += round(gross * split * (1 - p.payFee), 2)
            self.payments[due] += 1
            a[0] -= gross
            a[1], a[2], a[3], a[5] = a[0], 0., i + p.payGap, 0
            return
        if i < a[3] or a[0] * f.split < p.minPay or not self.consistent(a):
            return
        gross = min(a[0], self.goal(a))
        a[4] += 1
        paid = gross * f.split + (f.fee * p.refund if a[4] == p.refundAt else 0.)
        due = i + self.delay
        self.due[due] += round(paid, 2)
        self.payments[due] += 1
        a[0] -= gross
        a[1], a[2], a[3] = a[0], 0., i + p.payGap

    def trade(self, funded, a, entry, side):
        f, p = self.firm, self.prog
        stop = f.stop
        c = f.capital if funded or not p.balances else p.balances[a[1]]
        loss = (p.fundedLoss or f.loss) if funded else f.loss
        price = self.prices[entry]
        fee = 2 * f.bps * .0001 * price + self.drag
        # Winter and Summer: the daily limit is a share of the day's opening balance, so a drawn-down account risks less.
        opened = c + a[0]
        budget = min((min(c, opened) if p.moving else c) * (f.risk or (f.daily or loss) * .94), a[0] + c * loss)
        most = f.leverage * c / price
        card = funded and p.tiers and f.days
        if card:
            stop = CARD["stop"]
        qty = min(budget / (stop + self.slip + fee), most)
        small = False
        win = .0055 * c  # a small day: the 0.5% that counts as a profitable day, with a margin
        if card:
            big = a[0] < CARD["until"] * c - EPS
            gain = (CARD["big"] if big else CARD["small"]) * c
            if not big and a[0] >= CARD["lean"] * c:
                qty = min(qty, CARD["leanLots"] * c)
        elif funded:
            gain = qty * (f.fundedRR * stop - fee - TARGET_SLIP)
            goal = self.goal(a)
            if goal < math.inf and p.consistency:
                left = goal - (a[0] - a[1])
                gain = min((f.fundedBig or 1 / 3) * goal, max(left, .001 * c))
                small = bool(f.smallTp) and gain <= 2 * win
            elif goal < math.inf:
                gain = min(gain, max(goal - a[0], .001 * c))
        else:
            target = c * p.targets[a[1]]
            need = max(0, p.minDays - a[2])
            left = target - a[0]
            if f.smallTp and p.minDays:
                # The big day leaves the other profitable days to small ones.
                small = left <= max(need, 1) * win
                gain = win if small else left - max(0, need - 1) * win
            else:
                gain = max(left / max(1, need), .005 * c)
            if f.evalRR and not small:
                gain = min(gain, qty * (f.evalRR * stop - fee - TARGET_SLIP))
        if small and f.smallTp > fee + TARGET_SLIP:
            units = min(gain / (f.smallTp - fee - TARGET_SLIP), most)
            far = min(f.smallMult * f.smallTp, budget / units - self.slip - fee)
            if far >= f.smallTp:
                qty, stop = units, far
        tp = min(300, gain / qty + fee + TARGET_SLIP)
        points, why, exit_time = self.walk(entry, side, tp, stop)
        if why == "target":
            delta = min(gain, qty * (tp - fee - TARGET_SLIP))
        elif why == "stop":
            delta = qty * (points + TICK - self.slip - fee)
        elif why == "flatten":
            delta = qty * (points - fee)
        else:
            raise ValueError(f"Missing exit for bar {entry}")
        a[0] += delta
        if a[0] <= -c * loss + EPS or (p.moving and delta <= -f.daily * opened + EPS):
            return "dead", exit_time
        if funded:
            a[2] = max(a[2], delta)
            if delta >= p.dayMin * c - EPS:
                a[5] += 1
            return "keep", exit_time
        if delta >= .005 * c - EPS:
            a[2] += 1
        if a[0] >= target - EPS and a[2] >= p.minDays:
            a[0], a[1], a[2] = 0., a[1] + 1, 0
            if a[1] == len(p.targets):
                return "pass", exit_time
        return "keep", exit_time

    def trade_day(self, i, today, signals):
        i += self.skipped
        f = self.firm
        if SIGNAL_TAGS:
            lo, hi = ((int(t[:2]) * 60 + int(t[3:]) for t in f.hours.split("-")) if f.hours else (0, 1440))
            signals = [x for x in signals if (f.g1 if SIGNAL_TAGS[x[0]][1] else lo <= SIGNAL_TAGS[x[0]][0] < hi)]
        for a in self.funded:
            self.pay(a, i)
        # A funded account that has filled its payout sits out until the payout is asked for.
        idle = [a for a in self.funded if a[0] >= self.goal(a) - EPS and self.consistent(a)]
        ready = deque(a for a in self.funded if not any(a is b for b in idle))
        evals, used_eval, used_funded = deque(self.evals), [], []
        if SORT != "queue":
            ready = deque(sorted(ready, key=lambda a: a[0], reverse=SORT == "near"))
            evals = deque(sorted(evals, key=lambda a: a[0], reverse=SORT == "near"))
        last_exit, last_side = -1, 0
        for entry, fill, side in signals:
            if not ready and not evals:
                break
            if fill <= last_exit and (self.firm.single or side != last_side):
                continue
            last_side = side
            funded = bool(ready) if ROTATION == "funded" else not evals
            a = (ready if funded else evals).popleft()
            event, exit_time = self.trade(funded, a, entry, side)
            last_exit = max(last_exit, exit_time)
            self.trades += 1
            if event == "pass":
                self.queue.append(today)
                self.passes += 1
            elif event == "keep":
                (used_funded if funded else used_eval).append(a)
        self.evals = list(evals) + used_eval
        self.funded = list(ready) + idle + used_funded
        self.settle(i)


def trade_together(books, i, today, signals):
    """One session at several firms, signal by signal. With CROSS a firm skips a signal against another firm's open trade."""
    if not CROSS:
        for book in books:
            book.trade_day(i, today, signals)
        return
    turns = [b.turns(i, today, signals, [x for x in books if x is not b]) for b in books]
    for _ in range(len(signals) + 1):
        for firm in turns:
            next(firm, None)


def worst21(daily):
    """Worst 21-trading-day cash change with all 21 days in the second half."""
    n = len(daily)
    if n - n // 2 < 21:
        raise ValueError("Need 21 days in the second half")
    return round(min(daily[i] - daily[i-21] for i in range(n // 2 + 20, n)), 2)


def simulate(steps, dates, streams, delay, *, before_receipts=None):
    n = len(dates)
    gaps = settlement_gaps(dates)
    books = [(CfdBook if f.key in CFD else Book)(f, step, n, delay, gaps=gaps) for f, step in zip(FIRMS, steps, strict=True)]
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
        trade_together(books, i, today, signals)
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
    steps = [transitions(f, slip + size_slip(f), walk, prices, drag) for f in FIRMS]
    historical = simulate(steps, dates, stream, delay)
    coin = distribution([simulate(steps, dates, coin_stream(stream, COIN_SEED + k), delay)
                         for k in range(len(samples))])
    bootstrap = distribution([simulate(steps, dates, [stream[i] for i in ix], delay) for ix in samples])
    return dict(assumptions=dict(stopSlip=slip, settlementDays=delay, entryCost=drag), historical=historical,
                coin=coin, bootstrap=bootstrap)


def size_slip(firm):
    """Extra stop slippage in points for a firm's position size. The 1.5 points measured live were on 4.4 units; the
    public XYZ100 book of 18 Dec 2026 costs about 0.43 * sqrt(units) points from mid, so a larger position slips more."""
    if firm.key in CFD:
        return 0.
    units = firm.capital * (firm.risk or firm.daily * .94) / (firm.stop + 2)
    return max(0., .43 * (math.sqrt(units) - math.sqrt(4.4)))


ENTRY_COSTS = (1.5, 3.)


def entry_cost_row(points, result):
    """One line of the entry-cost table: the baseline replay with every fill that many points worse."""
    h, b, c = result["historical"], result["bootstrap"], result["coin"]
    side = lambda x: dict(meanNet=x["meanNet"], profitRate=x["profitRate"], p99CashPeak=x["p99CashPeak"], minNet=x["minNet"],
                          maxCashPeak=x["maxCashPeak"], meanFullPace=x["meanFullPace"], meanPace=x["meanPace"])
    return dict(points=points, historical=dict(net=h["net"], cashPeak=h["cashPeak"], passes=h["passes"], evals=h["evals"],
                                               payouts=h["payouts"], byFirm={k: v["net"] for k, v in h["byFirm"].items()}),
                bootstrap=side(b), coin=side(c))


def main():
    global FIRMS, STOP, FLEET, ROTATION, HOLD, CROSS
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=1000)
    parser.add_argument("--write", action="store_true", help="Replace only data/review-perps.json")
    parser.add_argument("--firm", choices=list(BEST) + list(FLEET_BEST),
                        help="Replay one firm alone and write data/review-perps-<firm>.json")
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be positive")
    target = OUT
    if args.firm:
        FIRMS = FLEET_BEST.get(args.firm) or (BEST[args.firm],)
        STOP = FIRMS[0].stop
        target = OUT.with_name(f"review-perps-{args.firm}.json")
        ROTATION = FLEET_ROTATION.get(args.firm, "funded")
        HOLD = args.firm != "5cfd"
        CROSS = HOLD and len(FIRMS) > 1
        if HOLD and any(f.copies != 1 or not (f.single or f.key == "mfp") for f in FIRMS):
            parser.error("open trades are replayed one at a time per firm")
    from review_inputs import AUDIT, RP, block_indices, contract, load
    days, gos, bars, tsl, arr = load()
    backup = any(f.g1 for f in FIRMS) and args.firm != "5cfd"
    if backup:
        # Engine 4 plus G1's backup entries; each firm then takes the part its plan names.
        import review_five
        gos, _ = review_five.with_backup(days, gos, tsl)
    if args.firm in BEST and FIRMS[0].hours and not backup:
        from datetime import datetime
        from zoneinfo import ZoneInfo
        lo, hi = (int(t[:2]) * 60 + int(t[3:]) for t in FIRMS[0].hours.split("-"))
        zone = ZoneInfo("America/New_York")

        def inside(g):
            t = datetime.fromtimestamp(g["fill"] / 1e9, zone)
            return lo <= t.hour * 60 + t.minute < hi
        gos = {d: [g for g in gos[d] if inside(g)] for d in days}
    if args.firm in FLEET_BEST:
        # Engine 4 at all hours plus G1's backup entries; each account size then takes the part its plan names.
        from datetime import datetime
        from zoneinfo import ZoneInfo
        if args.firm == "5cfd":
            import review_five
            gos, _ = review_five.with_backup(days, gos, tsl)
        else:
            FLEET = True
    if args.firm in FLEET_BEST or backup or HOLD:
        from datetime import datetime
        from zoneinfo import ZoneInfo
        FLEET = FLEET or backup
        zone = ZoneInfo("America/New_York")
        for d in days:
            for g in gos[d]:
                t = datetime.fromtimestamp(g["fill"] / 1e9, zone)
                SIGNAL_TAGS[g["e"]] = (t.hour * 60 + t.minute, bool(g.get("backup")))
    stream = [[(g["e"], g["fill"], g["side"]) for g in gos[d]] for d in days]
    signals = {g["e"]: g for d in days for g in gos[d]}
    if len(signals) != sum(map(len, stream)):
        raise ValueError("Expected one resolved signal per entry bar")

    @lru_cache(maxsize=250_000)
    def walk(entry, side, tp, stop=None):
        return RP.walk(tsl, arr, signals[entry], side, stop or STOP, tp)

    if HOLD:
        tape = OpenTape(tsl, arr, [contract(x) for x in bars.symbol])
        walk = lru_cache(maxsize=250_000)(tape.walk)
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
    # The stress test again with a worse entry fill, then with harder conditions. The page shows the stress test.
    hard = lambda points: dict(entry_cost_row(points, scenario(days, stream, arr[0], walk, samples, 4, 10, points)),
                               stopSlip=4, settlementDays=10)
    out["entryCost"] = [entry_cost_row(0., out["stress"])] + [
        entry_cost_row(points, scenario(days, stream, arr[0], walk, samples, 2, 5, points)) for points in ENTRY_COSTS]
    if FIRMS[0].key in CFD:
        out["entryCost"] += [hard(3.), hard(5.)]
    else:
        # Perps entries are planned as limit orders at the signal price: no entry cost, some trades missed.
        @lru_cache(maxsize=250_000)
        def resting(entry, side, tp, stop=None):
            return limit_walk(tsl, arr, signals[entry], side, stop or STOP, tp)
        if HOLD:
            resting = lru_cache(maxsize=250_000)(lambda *trade: tape.walk(*trade, LIMIT_WAIT))
        limit = lambda slip, delay: dict(entry_cost_row(0., scenario(days, stream, arr[0], resting, samples, slip, delay)),
                                         limit=True, **(dict(stopSlip=slip, settlementDays=delay) if slip > 2 else {}))
        out["entryCost"] += [limit(2, 5), limit(4, 10), dict(entry_cost_row(1.5, scenario(
            days, stream, arr[0], walk, samples, 4, 10, 1.5)), stopSlip=4, settlementDays=10)]
        # What the live MyFundedPerps bot met on 44 trades (24-27 Nov 2026): stops filled 1.5 points past their
        # price on average (4.2 at worst), market entries cost nothing on average, payouts came the same day.
        out["entryCost"].append(dict(entry_cost_row(0., scenario(days, stream, arr[0], walk, samples, 1.5, 1)), measured=True))
    out["assumptions"]["entryCostNote"] = (
        "Entry cost is the points lost between the signal price and the fill. The stress test uses zero. "
        "The table reruns the stress test with the cost known in advance: sizes allow for it and it comes off every "
        "trade. Hard stress doubles the stop slippage and the days to settlement. A limit entry rests at the signal "
        "price for three minutes: it fills only if price trades a tick through it, at no entry cost, else it is missed.")
    if FIRMS[0].key in CFD:
        out["assumptions"].update(
            stops={f.key: f.stop for f in FIRMS},
            execution="One trade per account per day, evaluations first. No opposing overlap between the accounts.",
            plans={f.key: dict(stop=f.stop, hours=f.hours or "all", g1=f.g1, smallTp=f.smallTp, smallMult=f.smallMult,
                               fundedRR=f.fundedRR, fundedBig=f.fundedBig, days=f.days) for f in FIRMS},
            limitations="NQ futures bars stand in for the NAS100 CFD. Spread, swaps, news restrictions, scaling, "
                        "discretionary denials and platform outages are excluded.")
    if HOLD:
        out["assumptions"].update(
            hold=True, carry=CARRY,
            exits="A trade ends at its stop or target, however long that takes. At MyFundedPerps the stop follows at "
                  "midnight New York and at Tradeify at 16:45, where the daily limit is set again from equity. Tradeify "
                  "trades close before Friday 16:45, when leverage is cut to 5x. A held account keeps its seat, its firm "
                  "opens nothing else, and it trades again from the next session.",
            limitations="NQ bars proxy perpetual fills: a trade held over a weekend meets the whole move at the Sunday "
                        "reopening. News restrictions, discretionary denials and venue outages are excluded.")
    if CROSS:
        out["assumptions"].update(cross=True, execution="One trade per account per day, funded first. One trade at a time "
                                  "at each firm. A signal against a trade that is open at another firm is skipped.")
    if args.firm:
        f = FIRMS[0]
        fleet = args.firm in FLEET_BEST
        out["firm"] = dict(key=args.firm, name=FLEET_NAMES[args.firm] if fleet else f.name, note=NOTES[args.firm],
                           members=",".join(sorted(x.key for x in FIRMS)),
                           capFees=round(sum(x.fee * x.evalSeats for x in FIRMS) * len(days), 2))
        if f.key == "tradeify":
            # The same purchases at the price that returns when the code ends.
            out["firm"]["listFee"] = 708.40
            out["firm"]["listNet"] = round(out["historical"]["net"] - out["historical"]["evals"] * (708.40 - f.fee), 2)
    data = json.dumps(out, indent=2, allow_nan=False) + "\n"
    if args.write:
        target.write_text(data, encoding="utf-8", newline="\n")
    else:
        print(data, end="")


if __name__ == "__main__":
    main()
