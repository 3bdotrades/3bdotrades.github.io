"""data/five-mix.json for the 5ers tab: two profiles on the mix, from the lab's test A80 and the bot's own day plan.

  python tools/build_five_mix.py          reads ../lab and ../trade-alerts-wip, writes data/five-mix.json. No market data, no journal."""
import json
import sys
from pathlib import Path

SITE = Path(__file__).resolve().parents[1]
TEST = SITE.parent / "lab" / "tests" / "A80_the5ers_two"
sys.dont_write_bytecode = True
sys.path.insert(0, str(SITE.parent / "trade-alerts-wip" / "tools"))
import ba_days as DP  # noqa: E402

ROWS = {"mix": "2 | The mix | list | plain | signals", "coin": "2 | The mix | list | plain | coin",
        "coinHard": "2 | The mix | list | hard | coin"}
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
    months = json.loads((TEST / f"months80_{mode}.json").read_text(encoding="utf-8"))
    main = json.loads((TEST / f"two80_{mode}.json").read_text(encoding="utf-8"))
    out = {"name": name}
    for key, label in ROWS.items():
        m, t = months[label], main[label]
        if abs(m["net"] - t["mean"]) > .005 or abs(m["month"] - t["mean"] * 21 / 102) > .005 or abs(m["after"][-1] - t["mean"]) > .005:
            raise SystemExit("The lab's two files disagree: " + label)
        out[key] = {"net": round(m["net"], 2), "month": round(m["month"], 2), "win": round(m["win"], 4), "ready": round(m["own95"], 2),
                    "after": [round(x, 2) for x in m["after"]], "runs": m["runs"]}
    out["signals"] = round(months[ROWS["mix"]]["signals"], 1)
    out["counts"] = [round(months[ROWS["mix"]][k]) for k in ("bought", "passed", "payouts")]
    periods.append(out)

data = {
    "test": "A80", "date": "2026-12-25", "sessions": 102, "monthSessions": 21, "profiles": 2, "prices": {str(k): v for k, v in PRICE.items()},
    "firstBuy": 2 * 5 * sum(PRICE.values()), "periods": periods,
    "trades": [[name, big, {str(s): (trade(kind, s, DP.blank()) if big else after_big(kind, s)) for s in (50, 25)}]
               for kind, name in (("eval", "Evaluation"), ("funded", "Funded")) for big in (True, False)],
    "goals": {str(s): {"eval": int(DP.RULES[s]["eval_goal"]), "pay": int(DP.RULES[s]["pay_goal"]), "caps": [int(x) for x in DP.RULES[s]["caps"]]} for s in (50, 25)},
}
(SITE / "data" / "five-mix.json").write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
print(json.dumps(data["trades"], indent=0)[:1600])
