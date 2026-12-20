"""Where does each run stand after 21, 42, 63 and 102 sessions, under a hard out-of-pocket limit and a staged start?
Stress test (2 points of stop slippage, 5 sessions to settlement), coin-flip direction and resampled engines.
usage: month_check.py five|perps|cfd N [name ...]
JOINT=1 gives every fleet the same directions and the same resampled sessions, so their runs can be added up;
DUMP=file writes each run's cash by session for joint_check.py."""
import inspect, json, os, random, sys, textwrap, time
from dataclasses import replace
from datetime import date, datetime
from functools import lru_cache
from statistics import fmean, median
from zoneinfo import ZoneInfo

FLEET, N = sys.argv[1], int(sys.argv[2])
ONLY = set(sys.argv[3:])
MARKS = (21, 42, 63, 102)
INF = float("inf")
JOINT, DUMP = bool(os.environ.get("JOINT")), os.environ.get("DUMP")


def shared(seed, days, table):
    """One fair direction per signal, keyed by its entry bar, the same for every fleet."""
    rng = random.Random(seed)
    return {g["e"]: (1 if rng.random() < .5 else -1) for d in days for g in sorted(table[d], key=lambda g: (g["fill"], g["e"]))}


def pct(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))]


def show(label, kind, runs):
    """runs: list of (daily cash, most out of pocket)."""
    cells = []
    for m in MARKS:
        v = [d[m - 1] for d, _ in runs]
        cells.append(f"{m:>3}: worst {min(v):>7.0f} p5 {pct(v, .05):>7.0f} mid {median(v):>7.0f} >=0 {sum(x >= 0 for x in v) / len(v):>4.0%}")
    out = max(o for _, o in runs)
    last = [d[-1] for d, _ in runs]
    print(f"   ROW {label} | {kind}: mean {fmean(last):.0f} median {median(last):.0f} win {sum(x > 0 for x in last) / len(last):.3f} worst {min(last):.0f} worst-ever {-out:.0f}")
    R_ = globals().get("REACH")
    if R_:
        k = max(map(len, R_))
        print("   REACH", [(round(sum(len(r) > j for r in R_) / len(R_), 3), sorted(r[j] for r in R_ if len(r) > j)[sum(len(r) > j for r in R_) // 2]) for j in range(k)])
        R_.clear()
    # first session after which the run never goes below zero again
    def clear(d):
        k = len(d)
        while k and d[k - 1] >= 0:
            k -= 1
        return k + 1
    c = sorted(clear(d) for d, _ in runs)
    print(f"{label:<34} {kind:<7} out {out:>6.0f} mean {fmean(last):>7.0f} | " + " | ".join(cells) +
          f" | clear for good: half by {c[len(c) // 2]}, 90% by {c[int(.9 * len(c))] if c[int(.9 * len(c))] <= len(runs[0][0]) else 'never'}", flush=True)


if FLEET == "five":
    import review_five as RF
    from review_inputs import block_indices, load

    days, gos, _, tsl, arr = load()
    signals, _ = RF.with_backup(days, gos, tsl)
    src = textwrap.dedent(inspect.getsource(RF.Replay.run))
    for old, new in (('buys = [s for s in seats if s.kind == "buy"]', 'buys = self.pick(seats, cash)'),
                     ('if session < s.ready:', 'if s.kind == "buy" or session < s.ready:')):
        assert src.count(old) == 1, old
        src = src.replace(old, new)
    ns = {}
    exec(src, vars(RF), ns)

    class Staged(RF.Replay):
        limit, stages = None, ((0, tuple(range(20))),)

        def run(self, *a, **k):
            self._stage = 0
            return ns["run"](self, *a, **k)

        def pick(self, seats, cash):
            while self._stage + 1 < len(self.stages) and cash >= self.stages[self._stage + 1][0] * 100:
                self._stage += 1
            room = None if self.limit is None else self.limit * 100 + cash
            out = []
            for j in self.stages[self._stage][1]:
                s = seats[j]
                if s.kind != "buy":
                    continue
                price = RF.SALE[s.size] * 100
                if room is not None:
                    if room < price:
                        continue
                    room -= price
                out.append(s)
            return out

    LAG = int(os.environ.get("LAG", RF.STRESS_LAG))
    sim = Staged(days, signals, tsl, arr, **RF.PLAN)
    samples = list(block_indices(len(days), N)) if JOINT else list(block_indices(len(days), N, seed=RF.BLOCK_SEED, width=RF.BLOCK_DAYS))
    SIGNS = []
    for i in range(N):
        if JOINT:
            m = shared(777000 + i, days, signals)
            SIGNS.append([m[g["e"]] for session in sim.sessions for _, g in session])
            continue
        rng = random.Random(RF.SEED + i)
        SIGNS.append([1 if rng.random() < .5 else -1 for _ in range(sim.count)])
    A25, A50, B25, B50 = (tuple(range(a, a + 5)) for a in (0, 5, 10, 15))
    ALL50 = A50 + B50 + A25 + B25           # 50K accounts first
    ALL25 = A25 + B25 + A50 + B50
    MIX = tuple(x for pair in zip(A50, A25, B50, B25) for x in pair)
    PLANS = {"all 20, no limit": (None, ((0, ALL50),))}
    for L in (8000, 6000, 5000, 4000, 3000, 2000, 1500, 1000, 660, 400):
        PLANS[f"all 20, limit {L}, 50K first"] = (L, ((0, ALL50),))
    for L in (2000, 1000, 660, 400):
        PLANS[f"all 20, limit {L}, 25K first"] = (L, ((0, ALL25),))
        PLANS[f"all 20, limit {L}, mixed"] = (L, ((0, MIX),))
    for L in (1000, 660):
        PLANS[f"one profile, 2nd at +1000, limit {L}"] = (L, ((0, A50 + A25), (1000, A50 + A25 + B50 + B25)))
        PLANS[f"4 then 10 at +300 then 20 at +1500, limit {L}"] = (
            L, ((0, A50[:2] + A25[:2]), (300, A50 + A25), (1500, A50 + A25 + B50 + B25)))

    def go(plan, kind):
        sim.limit, sim.stages = plan
        out = []
        for i in range(N):
            r = sim.run(LAG, signs=SIGNS[i]) if kind == "coin" else sim.run(LAG, samples[i])
            out.append((r["dailyNet"], r["cashPeak"]))
        return out

else:
    import review_perps as R, review_five
    from review_inputs import RP, block_indices, load

    days, gos, _, tsl, arr = load()
    gos, _bk = review_five.with_backup(days, gos, tsl)
    signals = {g["e"]: g for d in days for g in gos[d]}
    NY = ZoneInfo("America/New_York")
    for d in days:
        for g in gos[d]:
            t = datetime.fromtimestamp(g["fill"] / 1e9, NY)
            R.SIGNAL_TAGS[g["e"]] = (t.hour * 60 + t.minute, bool(g.get("backup")))
    STREAM = [[(g["e"], g["fill"], g["side"]) for g in gos[d]] for d in days]
    DATES = [date.fromisoformat(d).toordinal() for d in days]

    def coin(seed):
        if JOINT:
            m = shared(seed + 477000, days, gos)
            return [[(e, t, m[e]) for e, t, _ in day] for day in STREAM]
        rng = random.Random(seed)
        return [[(e, t, 1 if rng.random() < .5 else -1) for e, t, _ in day] for day in STREAM]
    SETS = dict(coin=[coin(300000 + i) for i in range(N)],
                engines=[[STREAM[i] for i in ix] for ix in block_indices(len(days), N)])

    if FLEET == "perps":
        R.FLEET = True
        ORDER = ("e8", "mfp", "propr", "tradeify")
        F = {k: R.BEST[k] for k in ORDER}
        DRAG = 1.5                          # the bots enter at market

        @lru_cache(maxsize=None)
        def market_at(stop, entry, side, tp):
            return RP.walk(tsl, arr, signals[entry], side, stop, tp)
        STEPS = {k: R.transitions(F[k], 2 + R.size_slip(F[k]), lambda e, s, tp, stop: market_at(stop, e, s, round(tp, 2)),
                                  arr[0], DRAG) for k in ORDER}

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

        FULL = {"e8": 8, "mfp": 4, "propr": 8, "tradeify": 2}
        FOUR = ((0, {"e8": 4}), (3000, {"mfp": 4}), (5000, {"e8": 8}), (8000, {"propr": 8}), (12000, {"tradeify": 2}))
        PLANS = {"all four at once, no limit": (INF, ((0, FULL),))}
        for L in (20000, 12000, 8000, 6000, 4000, 2500, 1500, 1000):
            PLANS[f"published steps, limit {L}"] = (L, FOUR)
        for L in (12000, 8000, 6000):
            PLANS[f"E8 only: 4, 8 at +4000, limit {L}"] = (L, ((0, {"e8": 4}), (4000, {"e8": 8})))
            PLANS[f"E8 only: 8 at once, limit {L}"] = (L, ((0, {"e8": 8}),))
        for L in (1000, 500):
            PLANS[f"E8 2 then 4 at +700 then steps, limit {L}"] = (
                L, ((0, {"e8": 2}), (700, {"e8": 4}), (3000, {"mfp": 4}), (5000, {"e8": 8}), (8000, {"propr": 8}), (12000, {"tradeify": 2})))
        PLANS["E8 1 then 2 at +300, 4 at +1000, limit 500"] = (
            500, ((0, {"e8": 1}), (300, {"e8": 2}), (1000, {"e8": 4}), (3000, {"mfp": 4}), (5000, {"e8": 8}), (8000, {"propr": 8}), (12000, {"tradeify": 2})))
        PLANS["E8 only: 4, 8 at +4000, limit 1000"] = (1000, ((0, {"e8": 4}), (4000, {"e8": 8})))
        PLANS["E8 only: 4, 8 at +4000, limit 4000"] = (4000, ((0, {"e8": 4}), (4000, {"e8": 8})))
    else:
        SLIP, DELAY, DRAG = (float(os.environ.get(k, v)) for k, v in (("SLIP", 2), ("DELAY", 5), ("DRAG", 0)))
        DELAY = int(DELAY)
        R.FIRMS = R.FLEET_BEST["5cfd"]
        R.STOP = R.FIRMS[0].stop
        R.ROTATION = R.FLEET_ROTATION.get("5cfd", "funded")
        ORDER = tuple(f.key for f in R.FIRMS)
        F = {f.key: f for f in R.FIRMS}

        @lru_cache(maxsize=250_000)
        def walk(entry, side, tp, stop=None):
            return RP.walk(tsl, arr, signals[entry], side, stop or R.STOP, tp)
        STEPS = {k: R.transitions(F[k], SLIP + R.size_slip(F[k]), walk, arr[0], DRAG) for k in ORDER}

        class Capped(R.CfdBook):
            room = INF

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
                if self.room != INF:
                    count = min(count, max(0, int((self.room + 1e-9) // f.fee)))
                self.evals.extend([0., 0, 0] for _ in range(count))
                self.buys += count
                spent += count * f.fee
                self.cash -= spent
                self.peak = max(self.peak, -self.cash)
                return spent

        FULL = {k: F[k].evalSeats for k in ORDER}
        SW = {"5sum": 2, "5win": 2, "5sum50": 2, "5win50": 2}   # as published until 20 Dec 2026
        SMALL = {"5hs10": 3, "5hs5": 3, "5hs2": 3}
        BIG = {"5hs25": 1, "5hc25": 1, "5hc5": 1, "5hc2": 1}
        PUB = ((0, SW), (500, SMALL), (1500, {"5hsc": 1}), (3000, BIG))
        PLANS = {"all 22 at once, no limit": (INF, ((0, FULL),))}
        for L in (2000, 1500, 1000):
            PLANS[f"published steps, limit {L}"] = (L, PUB)
        for L in (3000, 2000, 1500, 1000, 500):
            PLANS[f"50K four first, 100K at +300, limit {L}"] = (
                L, ((0, {"5sum50": 2, "5win50": 2}), (300, {"5sum": 2, "5win": 2}), (800, SMALL), (1500, {"5hsc": 1}), (3000, BIG)))
            PLANS[f"small High Stakes first, limit {L}"] = (
                L, ((0, SMALL), (300, {"5sum50": 2, "5win50": 2}), (800, {"5sum": 2, "5win": 2}), (1500, {"5hsc": 1}), (3000, BIG)))
        # 20 Dec 2026: the5ers took the Summer plan off sale. The same starts with no Summer account (18 accounts).
        for L in (4000, 3000, 2000, 1500, 1000):
            PLANS[f"no Summer A: Winter 50K two first, Winter 100K at +300, limit {L}"] = (
                L, ((0, {"5win50": 2}), (300, {"5win": 2}), (800, SMALL), (1500, {"5hsc": 1}), (3000, BIG)))
            PLANS[f"no Summer B: all four Winter first, limit {L}"] = (
                L, ((0, {"5win50": 2, "5win": 2}), (500, SMALL), (1500, {"5hsc": 1}), (3000, BIG)))
            PLANS[f"no Summer C: Winter 50K and small High Stakes first, limit {L}"] = (
                L, ((0, {"5win50": 2, **SMALL}), (500, {"5win": 2}), (1500, {"5hsc": 1}), (3000, BIG)))
        NOSUM = {k: v for k, v in FULL.items() if k not in ("5sum", "5sum50")}
        for L in (12000, 8000, 6000):
            PLANS[f"no Summer B: all four Winter first, limit {L}"] = (
                L, ((0, {"5win50": 2, "5win": 2}), (500, SMALL), (1500, {"5hsc": 1}), (3000, BIG)))
        for L in (12000, 8000, 6000, 4000, 3000):
            PLANS[f"no Summer D: four Winter and small High Stakes first, limit {L}"] = (
                L, ((0, {"5win50": 2, "5win": 2, **SMALL}), (1500, {"5hsc": 1}), (3000, BIG)))
            PLANS[f"no Summer E: all 18 at once, limit {L}"] = (L, ((0, NOSUM),))
        PLANS["no Summer E: all 18 at once, no limit"] = (INF, ((0, NOSUM),))
        for k in ("5win50", "5win"):
            PLANS[f"2 x {k} alone, limit 500"] = (500, ((0, {k: 2}),))
        # Summer left the fleet on 20 Dec 2026: the plans that hold a Summer account can no longer be run
        PLANS = {n: p for n, p in PLANS.items() if all(k in F for _, st in p[1] for k in st)}

    REACH = []

    def one(sig, budget, stages):
        gaps = R.settlement_gaps(DATES)
        n = len(DATES)
        books = {k: Capped(replace(F[k], evalSeats=0), STEPS[k], n, globals().get("DELAY", 5), gaps=gaps) for k in ORDER}
        stage, low, daily = -1, 0., []
        REACH.append([])
        for i, (today, s) in enumerate(zip(DATES, sig)):
            total = sum(b.cash for b in books.values())
            while stage + 1 < len(stages) and total >= stages[stage + 1][0]:
                stage += 1
                REACH[-1].append(i + 1)
                for k, v in stages[stage][1].items():
                    books[k].firm = replace(F[k], evalSeats=v)
            for k in ORDER:
                b = books[k]
                b.room = budget + sum(x.cash for x in books.values())
                b.open_day(today)
            low = min(low, sum(b.cash for b in books.values()))
            for b in books.values():
                b.trade_day(i, today, s)
            daily.append(sum(b.cash for b in books.values()))
        return daily, -low

    def go(plan, kind):
        return [one(s, *plan) for s in SETS[kind]]

KEEP = {}
for name, plan in PLANS.items():
    if ONLY and not any(o in name for o in ONLY):
        continue
    t0 = time.time()
    for kind in ("coin", "engines"):
        runs = go(plan, kind)
        show(name, kind, runs)
        if DUMP:
            KEEP.setdefault(name, {})[kind] = [[round(x, 2) for x in d] for d, _ in runs]
    print(f"   ({time.time() - t0:.0f}s)", flush=True)
if DUMP:
    with open(DUMP, "w", encoding="utf-8") as fh:
        json.dump(KEEP, fh)
