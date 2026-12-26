"""data/five-mix.json for the 5ers tab: two profiles on every signal of both engines, from the lab's test A81 and the bot's own day plan.

  python tools/build_five_mix.py          reads ../lab and ../trade-alerts-wip, writes data/five-mix.json. No market data, no journal."""
import json
import sys
from pathlib import Path

SITE = Path(__file__).resolve().parents[1]
TEST = SITE.parent / "lab" / "tests" / "A81_coin_proof"
sys.dont_write_bytecode = True
sys.path.insert(0, str(SITE.parent / "trade-alerts-wip" / "tools"))
import ba_days as DP  # noqa: E402

PLAN = "20 accounts | all signals | 3"                 # rule 3: once +2,000, buy only while half of the best total stays
ROWS = {"mix": PLAN + " | plain | signals", "coin": PLAN + " | plain | coin", "coinHard": PLAN + " | hard | coin"}
MARKS = (21, 42, 63, 84, 102, 126, 168, 252)          # sessions: months 1 to 4, the 102 of the test, months 6, 8 and 12
PERIODS = (("insight", "Feb 2021 – Aug 2024"), ("known", "Jul – Dec 2026"))
PRICE = {50: 97, 25: 57}


def trade(kind, size, record):
    p = DP.day_plan(kind, size, record)
    usd = DP.MNQ_USD if p["contract"] == "MNQ" else DP.NQ_USD
    stop = p["max_loss_pts"] if p["stop_pts"] is None else p["stop_pts"]
    return {"qty": p["qty"], "contract": p["contract"], "target": float(p["target_pts"]), "win": float(p["gain"]),
            "stop": float(stop), "loss": float(stop * usd * p["qty"] + DP.fee_of(p["qty"], p["contract"])),
            "ends": p["stop_pts"] is None}


def after_big(kind, size):
    """The first small day of an account whose big days were won."""
    record = DP.blank()
    while (p := DP.day_plan(kind, size, record))["day"] == "big":
        record = DP.apply(size, record, p["target_pts"] * DP.NQ_USD * p["qty"], p["qty"], "", "NQ")
    return trade(kind, size, record)


periods = []
for mode, name in PERIODS:
    test = json.loads((TEST / f"proof81_{mode}_final.json").read_text(encoding="utf-8"))
    at = [test["marks"].index(m) for m in MARKS]
    each = json.loads((TEST / f"each81_{mode}.json").read_text(encoding="utf-8"))          # one profile with money of its own
    apart = {"mix": each["plain | signals"], "coin": each["plain | coin"], "coinHard": each["hard | coin"]}
    out = {"name": name, "signals": round(test["signals_a_day"][1], 1)}
    for key, label in ROWS.items():
        r = test[label]
        out[key] = {"runs": r["runs"], "month": round(r["mean"][at[4]] * 21 / 102, 2), "after": [round(r["mean"][k], 2) for k in at],
                    "win": [round(r["win"][k], 5) for k in at], "lose": [r["lose"][k] for k in at], "ready": round(r["own99"], 2), "readyEach": round(apart[key]["hole99"], 2)}
        if apart[key]["runs"] != r["runs"] or abs(apart[key]["both99"] - r["own99"]) > .005:
            raise SystemExit("The two files are of different runs: " + label)
        if any(abs(r["lose"][k] / r["runs"] + r["win"][k] - 1) > 1e-9 for k in at):
            raise SystemExit("Runs do not add up: " + label)
    periods.append(out)

data = {
    "test": "A81", "date": "2026-12-25", "sessions": 102, "marks": MARKS, "months": [1, 2, 3, 4, 5, 6, 8, 12], "keepFrom": 2000, "monthSessions": 21, "profiles": 2, "prices": {str(k): v for k, v in PRICE.items()},
    "firstBuy": 2 * 5 * sum(PRICE.values()), "periods": periods,
    "trades": [[name, big, {str(s): (trade(kind, s, DP.blank()) if big else after_big(kind, s)) for s in (50, 25)}]
               for kind, name in (("eval", "Evaluation"), ("funded", "Funded")) for big in (True, False)],
    "goals": {str(s): {"eval": int(DP.RULES[s]["eval_goal"]), "pay": int(DP.RULES[s]["pay_goal"]), "caps": [int(x) for x in DP.RULES[s]["caps"]]} for s in (50, 25)},
}
(SITE / "data" / "five-mix.json").write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
print(json.dumps(data["trades"], indent=0)[:1600])
