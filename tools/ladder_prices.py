"""The four-firm staged start (addfirm.py scheme g, as published), rerun with market entries at an entry cost.
usage: ladder_market.py N"""
import sys, random
from dataclasses import replace
from datetime import date, datetime
from functools import lru_cache
from statistics import fmean, median
from zoneinfo import ZoneInfo
import review_perps as R, review_five
from review_inputs import block_indices, contract, load
N = int(sys.argv[1])
days, gos, bars, tsl, arr = load()
gos, _bk = review_five.with_backup(days, gos, tsl)
signals = {g["e"]: g for d in days for g in gos[d]}
NY = ZoneInfo("America/New_York")
for d in days:
    for g in gos[d]:
        t = datetime.fromtimestamp(g["fill"] / 1e9, NY)
        R.SIGNAL_TAGS[g["e"]] = (t.hour * 60 + t.minute, bool(g.get("backup")))
R.FLEET = R.HOLD = True  # trades stay open until their stop or target, as the bots trade (21 Dec 2026)
R.CROSS = True  # and no firm opens against another firm's open trade (22 Dec 2026)
TAPE = R.OpenTape(tsl, arr, [contract(x) for x in bars.symbol])
STREAM = [[(g["e"], g["fill"], g["side"]) for g in gos[d]] for d in days]
DATES = [date.fromisoformat(d).toordinal() for d in days]
@lru_cache(maxsize=None)
def limit_at(*trade): return TAPE.walk(*trade, R.LIMIT_WAIT)
@lru_cache(maxsize=None)
def market_at(*trade): return TAPE.walk(*trade)
def coin(seed):
    rng = random.Random(seed)
    return [[(e, t, 1 if rng.random() < .5 else -1) for e, t, _ in day] for day in STREAM]
COINS = [coin(300000 + i) for i in range(N)]
BOOT = [[STREAM[i] for i in ix] for ix in block_indices(len(days), N)]
ORDER = ("e8", "mfp", "propr", "tradeify")
F = {k: R.BEST[k] for k in ORDER}
INF = float("inf")

class Capped(R.Book):
    room = INF; batch = 1; single_fee = None
    def open_day(self, today, *, evening=False):
        f = self.firm
        if self.gaps:
            for _ in self.gaps[self.session]:
                slot = self.settled_through + 1
                self.release(slot, today, self.evals, self.funded); self.settle(slot); self.skipped += 1
            self.session += 1
        while self.queue and len(self.funded) + self.holding(True) < f.fundedSeats:
            self.queue.popleft(); self.funded.append((0., 0., 0))
        count = f.evalSeats - len(self.evals) - self.holding(False) - (0 if f.key == "mfp" else len(self.queue))
        if f.key == "mfp" and self.received >= 100_000: count = 0
        count = max(0, count)
        if self.room != INF: count = min(count, max(0, int((self.room + 1e-9) // f.fee)))
        fee = f.fee
        if f.key == 'propr' and count % 4:
            if MODE == 'wait': count -= count % 4
            elif MODE == 'list':
                extra = (count % 4) * (495. - f.fee)
                if self.room != INF and count * f.fee + extra > self.room + 1e-9: count -= count % 4; extra = 0.
                self.cash -= extra
        self.evals.extend([(0., 0., 0)] * count); self.buys += count; self.cash -= count * f.fee
        return count * f.fee

def run(sig, steps, budget, stages, delay):
    gaps = R.settlement_gaps(DATES); n = len(DATES)
    books = {k: Capped(replace(F[k], evalSeats=0), steps[k], n, delay, gaps=gaps) for k in ORDER}
    stage = -1; low = 0.; reached = [None] * len(stages)
    for i, (today, s) in enumerate(zip(DATES, sig)):
        total = sum(b.cash for b in books.values())
        while stage + 1 < len(stages) and total >= stages[stage + 1][0]:
            stage += 1; reached[stage] = i
            for k, v in stages[stage][1].items():
                books[k].firm = replace(F[k], evalSeats=v)
        for k in ORDER:
            b = books[k]
            b.room = budget + sum(x.cash for x in books.values())
            b.open_day(today)
        low = min(low, sum(b.cash for b in books.values()))
        R.trade_together(list(books.values()), i, today, s)
    return sum(b.cash for b in books.values()), -low, reached

def steps_for(slip, mode, drag):
    at = limit_at if mode == "limit" else market_at
    return {k: R.transitions(F[k], slip + R.size_slip(F[k]), lambda key, e, s, tp, stop, funded, back: at(key, e, s, round(tp, 2), stop, funded, round(back, 2)), arr[0], drag) for k in ORDER}

def pct(xs, q): xs = sorted(xs); return xs[min(len(xs) - 1, int(q * len(xs)))]
def report(label, stages, slip, delay, mode, drag, kinds=("coin", "engines")):
    steps = steps_for(slip, mode, drag); out = []
    for name, streams in (("coin", COINS), ("engines", BOOT)):
        if name not in kinds: continue
        r = [run(s, steps, 4000, stages, delay) for s in streams]; nets = [x[0] for x in r]; outs = [x[1] for x in r]
        got = " ".join(f"{sum(x[2][j] is not None for x in r) / len(r):.0%}@{median([x[2][j] for x in r if x[2][j] is not None] or [0]):.0f}" for j in range(1, len(stages)))
        out.append(f"{name}: mean {fmean(nets):>7.0f} med {median(nets):>7.0f} win {sum(x > 0 for x in nets) / len(nets):.1%} worst {min(nets):>7.0f} p10 {pct(nets, .1):>7.0f} maxout {max(outs):>6.0f} stages {got}")
    print(f"{label:<10} {mode:<6} cost {drag} slip {slip} delay {delay} | " + " | ".join(out), flush=True)

MODE = 'plain'
FOUR = [(0, {"e8": 4}), (3000, {"mfp": 4}), (5000, {"e8": 8}), (8000, {"propr": 8}), (12000, {"tradeify": 2})]
THREE = FOUR[:-1]
BASE = dict(F)
def case(label, stages, mode='plain', tdfy=None):
    global MODE
    MODE = mode
    F.update(BASE)
    if tdfy: F["tradeify"] = replace(BASE["tradeify"], fee=tdfy)
    report(label, stages, 2, 5, "market", 1.5, ("coin",))
    report(label, stages, 4, 10, "market", 1.5, ("coin",))
case("as-plan", FOUR)
case("tdfy-list", FOUR, tdfy=708.40)
case("no-tdfy", THREE)
case("propr-wait4", FOUR, mode='wait')
case("propr-list1", FOUR, mode='list')
case("both-worst", FOUR, mode='list', tdfy=708.40)