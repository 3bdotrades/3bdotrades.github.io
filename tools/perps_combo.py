"""Several Perps firms on one cash limit, all bought on day one. Coin flip and engines, stress test, market entries
costing 1.5 points, 102 sessions. usage: perps_combo.py N"""
import random, sys
from dataclasses import replace
from datetime import date, datetime
from functools import lru_cache
from statistics import fmean, median
from zoneinfo import ZoneInfo
import review_perps as R, review_five
from review_inputs import RP, block_indices, load

N = int(sys.argv[1])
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


SETS = dict(coin=[coin(300000 + i) for i in range(N)], engines=[[STREAM[i] for i in ix] for ix in block_indices(len(days), N)])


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


P10 = replace(R.FIRMS[1], copies=1, single=True, near=True, g1=True, stop=25, evalRR=None, fundedRR=4, evalSeats=20)
M10 = replace(R.FIRMS[2], copies=1, single=True, near=True, hours="09:30-16:00", stop=25, evalRR=None, fundedRR=4, risk=.01, evalSeats=4)
# Propr Turbo 10K as read on propr.xyz on 19 Dec 2026: $50, 9% target, 3% static loss, 3% daily, 10x.
TURBO = replace(P10, fee=50., target=.09, loss=.03, leverage=10)


def stepper(f):
    return R.transitions(f, 2 + R.size_slip(f), lambda e, s, tp, st: market_at(st, e, s, round(tp, 2)), arr[0], 1.5)


SP, SM, ST = stepper(P10), stepper(M10), stepper(TURBO)
# Prices read on 19 Dec 2026. Propr Max 10K: $95 list, $76 with SANTA20 (ends 23 Dec), $71.25 is the plan's older MAX4
# price (four an order, not seen on the page today). MyFundedPerps Elite 10K: $115 list, $86 for the first two, then $92.
COMBOS = {}
for label, pf in (("Propr $71.25 (as first tested)", 71.25), ("Propr $76 (until 23 Dec)", 76.), ("Propr $95 (list)", 95.)):
    for mlabel, mf in (("MFP $84 (as first tested)", 84.), ("MFP $92", 92.)):
        if (pf, mf) in ((71.25, 92.), (76., 84.), (95., 84.)):
            continue
        COMBOS[f"{label} x20 + {mlabel} x4"] = ((replace(P10, fee=pf), SP), (replace(M10, fee=mf), SM))
COMBOS["Propr $95 x20 alone"] = ((replace(P10, fee=95.), SP),)
COMBOS["Propr Turbo $50 x20 alone"] = ((TURBO, ST),)
COMBOS["Propr Turbo $50 x20 + MFP $92 x4"] = ((TURBO, ST), (replace(M10, fee=92.), SM))
COMBOS["Propr Turbo $40 (until 23 Dec) x20 + MFP $92 x4"] = ((replace(TURBO, fee=40.), ST), (replace(M10, fee=92.), SM))

def one(firms, sig, budget):
    books = [Capped(f, step, len(DATES), 5, gaps=GAPS) for f, step in firms]
    low, daily = 0., []
    for i, (today, s) in enumerate(zip(DATES, sig)):
        for b in books:
            b.room = budget + sum(x.cash for x in books)
            b.open_day(today)
        low = min(low, sum(b.cash for b in books))
        for b in books:
            b.trade_day(i, today, s)
        daily.append(sum(b.cash for b in books))
    return daily, -low


for name, firms in COMBOS.items():
    first = sum(f.fee * f.evalSeats for f, _ in firms)
    for L in (5000, 8000, 12000):
        cells = []
        for kind in ("coin", "engines"):
            r = [one(firms, s, L) for s in SETS[kind]]
            last = [d[-1] for d, _ in r]
            cells.append(f"{kind}: lose {sum(x <= 0 for x in last) / N:.1%} mean {fmean(last):>7.0f} mid {median(last):>7.0f} worst {min(last):>7.0f} out {max(o for _, o in r):>6.0f} "
                         f"s21 {sum(d[20] >= 0 for d, _ in r) / N:.0%} s42 {sum(d[41] >= 0 for d, _ in r) / N:.0%} s63 {sum(d[62] >= 0 for d, _ in r) / N:.0%}")
        print(f"{name:<52} first {first:>6.0f} limit {L:>6} | " + " | ".join(cells), flush=True)
