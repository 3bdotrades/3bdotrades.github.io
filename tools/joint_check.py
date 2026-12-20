"""Add up fleets run by run. Each input is a month_check.py dump made with JOINT=1 and the same N, so run i of every
fleet saw the same directions (coin) or the same resampled sessions (engines).
usage: joint_check.py five.json perps.json cfd.json"""
import json, sys
from statistics import fmean, median

F = {}
for path, key in zip(sys.argv[1:4], ("five", "perps", "cfd")):
    with open(path, encoding="utf-8") as fh:
        F[key] = json.load(fh)
for k, d in F.items():
    print(k, "plans:", " | ".join(d))

# name -> (cap in $, {fleet: plan name})
COMBOS = {
    "today: futures 2000 + CFD 1000 + Perps steps 4000": (7000, dict(five="all 20, limit 2000, 50K first", cfd="50K four first, 100K at +300, limit 1000", perps="published steps, limit 4000")),
    "today without Perps: futures 2000 + CFD 1000": (3000, dict(five="all 20, limit 2000, 50K first", cfd="50K four first, 100K at +300, limit 1000")),
    "futures 3000 + CFD 1500": (4500, dict(five="all 20, limit 3000, 50K first", cfd="50K four first, 100K at +300, limit 1500")),
    "futures 4000 + CFD 1500": (5500, dict(five="all 20, limit 4000, 50K first", cfd="50K four first, 100K at +300, limit 1500")),
    "futures 4000 + CFD 2000": (6000, dict(five="all 20, limit 4000, 50K first", cfd="50K four first, 100K at +300, limit 2000")),
    "futures 4000 + CFD 3000": (7000, dict(five="all 20, limit 4000, 50K first", cfd="50K four first, 100K at +300, limit 3000")),
    "futures 5000 + CFD 2000": (7000, dict(five="all 20, limit 5000, 50K first", cfd="50K four first, 100K at +300, limit 2000")),
    "futures 4000 + CFD 2000 + E8 x8 6000": (12000, dict(five="all 20, limit 4000, 50K first", cfd="50K four first, 100K at +300, limit 2000", perps="E8 only: 8 at once, limit 6000")),
    "futures 4000 + CFD 2000 + Perps steps 4000": (10000, dict(five="all 20, limit 4000, 50K first", cfd="50K four first, 100K at +300, limit 2000", perps="published steps, limit 4000")),
    "futures 2000 + CFD 1000 + E8 x4 4000": (7000, dict(five="all 20, limit 2000, 50K first", cfd="50K four first, 100K at +300, limit 1000", perps="E8 only: 4, 8 at +4000, limit 4000")),
}


def pct(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))]


for name, (cap, parts) in COMBOS.items():
    if any(v not in F[k] for k, v in parts.items()):
        print("skip", name, [v for k, v in parts.items() if v not in F[k]])
        continue
    for kind in ("coin", "engines"):
        sets = [F[k][v][kind] for k, v in parts.items()]
        n = min(map(len, sets))
        runs = [[sum(x) for x in zip(*(s[i] for s in sets))] for i in range(n)]
        last = [r[-1] for r in runs]
        low = [min(r) for r in runs]
        alone = " ".join(f"{k} {sum(s[i][-1] <= 0 for i in range(n)) / n:.1%}" for k, s in zip(parts, sets))
        both = sum(all(s[i][-1] <= 0 for s in sets) for i in range(n)) / n
        marks = " ".join(f"s{m}: {sum(r[m - 1] >= 0 for r in runs) / n:.0%}" for m in (21, 42, 63, 102))
        print(f"{name:<46} {kind:<7} cap {cap:>5} | no profit at the end {sum(x <= 0 for x in last) / n:.1%} | lost 90% of cap {sum(x <= -.9 * cap for x in last) / n:.1%} "
              f"| ever 90% of cap out {sum(x <= -.9 * cap for x in low) / n:.1%} | deepest: worst {min(low):.0f} p99 {pct(low, .01):.0f} mid {median(low):.0f} "
              f"| end: mean {fmean(last):.0f} mid {median(last):.0f} worst {min(last):.0f} | at or above zero {marks} | each alone without profit: {alone} | all at once {both:.1%}", flush=True)
