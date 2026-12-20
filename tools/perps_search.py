"""Search one Perps firm's plan settings for the lowest share of coin-flip runs that end without profit.
Stress test (2 points of stop slippage, 5 sessions to settlement), market entries costing 1.5 points, 102 sessions.
usage: perps_search.py VARIANT N [quick]      VARIANT: e8 propr50 propr10 mfp50 mfp10 tradeify50 tradeify25"""
import itertools, json, random, sys, time
from dataclasses import replace
from datetime import date, datetime
from functools import lru_cache
from statistics import fmean, median
from zoneinfo import ZoneInfo
import review_perps as R, review_five
from review_inputs import RP, block_indices, load

VARIANT, N = sys.argv[1], int(sys.argv[2])
QUICK = len(sys.argv) > 3
INF = float("inf")
days, gos, _, tsl, arr = load()
gos, _bk = review_five.with_backup(days, gos, tsl)
signals = {g["e"]: g for d in days for g in gos[d]}
NY = ZoneInfo("America/New_York")
for d in days:
    for g in gos[d]:
        t = datetime.fromtimestamp(g["fill"] / 1e9, NY)
        R.SIGNAL_TAGS[g["e"]] = (t.hour * 60 + t.minute, bool(g.get("backup")))
R.FLEET = True
STREAM = [[(g["e"], g["fill"], g["side"]) for g in gos[d]] for d in days]
DATES = [date.fromisoformat(d).toordinal() for d in days]
GAPS = R.settlement_gaps(DATES)


def coin(seed):
    rng = random.Random(seed)
    return [[(e, t, 1 if rng.random() < .5 else -1) for e, t, _ in day] for day in STREAM]


COINS = [coin(300000 + i) for i in range(N)]
BOOT = [[STREAM[i] for i in ix] for ix in block_indices(len(days), N)]

BASE = {
    "e8": (R.BEST["e8"], (4, 8)),
    "propr50": (R.BEST["propr"], (4, 8)),
    "propr10": (replace(R.FIRMS[1], copies=1, single=True, near=True, g1=True, stop=50), (8, 20)),
    "mfp50": (R.BEST["mfp"], (2, 4)),
    "mfp10": (replace(R.FIRMS[2], copies=1, single=True, near=True, hours="09:30-16:00"), (4, 10)),
    "tradeify50": (R.BEST["tradeify"], (1, 2)),
    "tradeify25": (R.EXTRA[1], (1, 2)),
}
firm0, SEATS = BASE[VARIANT]


@lru_cache(maxsize=None)
def market_at(stop, entry, side, tp):
    return RP.walk(tsl, arr, signals[entry], side, stop, tp)


class Capped(R.Book):
    room = INF

    def open_day(self, today, *, evening=False):
        f = self.firm
        if self.gaps:
            for _ in self.gaps[self.session]:
                self.settle(self.settled_through + 1)
                self.skipped += 1
            self.session += 1
        while self.queue and len(self.funded) < f.fundedSeats:
            self.queue.popleft()
            self.funded.append((0., 0., 0))
        count = f.evalSeats - len(self.evals) - (0 if f.key == "mfp" else len(self.queue))
        if f.key == "mfp" and self.received >= 100_000:
            count = 0
        count = max(0, count)
        if self.room != INF:
            count = min(count, max(0, int((self.room + 1e-9) // f.fee)))
        self.evals.extend([(0., 0., 0)] * count)
        self.buys += count
        self.cash -= count * f.fee
        return count * f.fee


def one(firm, step, sig, budget):
    b = Capped(firm, step, len(DATES), 5, gaps=GAPS)
    low = 0.
    for i, (today, s) in enumerate(zip(DATES, sig)):
        b.room = budget + b.cash
        b.open_day(today)
        low = min(low, b.cash)
        b.trade_day(i, today, s)
    return b.cash, -low


GRID = dict(evalRR=(None, 1, 2, 3, 4), fundedRR=(1, 2, 3, 4), stop=(25, 50), risk=(0., .01, .015, .02))
if QUICK:
    GRID = dict(evalRR=(None, 2), fundedRR=(3,), stop=(50,), risk=(0.,))
LIMITS = (2000, 4000, 8000)
rows = []
t0 = time.time()
for evalRR, fundedRR, stop, risk in itertools.product(*GRID.values()):
    f = replace(firm0, evalRR=evalRR, fundedRR=fundedRR, stop=stop, risk=risk)
    step = R.transitions(f, 2 + R.size_slip(f), lambda e, s, tp, st: market_at(st, e, s, round(tp, 2)), arr[0], 1.5)
    for seats in SEATS:
        fs = replace(f, evalSeats=seats)
        for L in LIMITS:
            r = [one(fs, step, s, L) for s in COINS]
            last = [x[0] for x in r]
            rows.append(dict(evalRR=evalRR, fundedRR=fundedRR, stop=stop, risk=risk, seats=seats, limit=L,
                             lose=sum(x <= 0 for x in last) / N, mean=round(fmean(last)), mid=round(median(last)),
                             worst=round(min(last)), out=round(max(x[1] for x in r))))
    market_at.cache_info()
print(f"{VARIANT}: {len(rows)} plans, {time.time() - t0:.0f}s", flush=True)
rows.sort(key=lambda x: (x["lose"], -x["mean"]))
for x in rows[:14]:
    print(f"  lose {x['lose']:.1%} mean {x['mean']:>7} mid {x['mid']:>7} worst {x['worst']:>7} out {x['out']:>5} | eval {'whole target' if x['evalRR'] is None else '1:' + str(x['evalRR']):<12} funded 1:{x['fundedRR']} stop {x['stop']} risk {x['risk'] or 'max':<5} seats {x['seats']:>2} limit {x['limit']}")
now = [x for x in rows if (x["evalRR"], x["fundedRR"], x["stop"], x["risk"]) == (firm0.evalRR, firm0.fundedRR, firm0.stop, firm0.risk)]
for x in now:
    print(f"  TODAY lose {x['lose']:.1%} mean {x['mean']:>7} seats {x['seats']} limit {x['limit']}")
with open(f"perps_search_{VARIANT}.json", "w", encoding="utf-8") as fh:
    json.dump(rows, fh)
