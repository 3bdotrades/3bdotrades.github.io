"""Write data/perps-start.json: what it takes to start each perps firm on its own.

    python -B tools/perps_start.py            write the file
    python -B tools/perps_start.py --check    fail if the file is not what this would write

The words are written here by hand. The numbers are read from each firm's own replay (data/review-perps-<firm>.json):
the stress test with limit entries and coin-flip direction, the row the plans were chosen on. Commands are run from
the trade-alerts-wip folder. F stands for a key file the owner makes; nobody else types a key.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
ORDER = ("e8", "propr", "mfp", "tradeify", "vest")
RELAY = "Start the signal relay: `python tools\\e4_relay.py --g1-backup`."
NEWS = "Every Sunday, refresh the news file: `python -B tools\\news_refresh.py`. Funded accounts wait when it has ended."
TEXT = {
    "e8": dict(
        page="perps-e8.html", trades="Bot (e8_bot.py)", status="Ready: bot on the peak plan, 180 offline checks pass.",
        steps=["Buy {n} E8 Pro 50K evaluations (8% static, 100% split) at {fee} each with your 15% code: {buy}.",
               "In E8 Terminal, Settings, API Keys, make a key and save it in a file only you hold.",
               RELAY,
               "See what the bot sees: `python tools\\e8_bot.py status --key-file F`.",
               "Dry run on your real accounts, nothing sent: `python tools\\e8_bot.py --key-file F`.",
               "Live, started by you only: `python tools\\e8_bot.py --key-file F --send`."],
        open=["With less cash, use the staged start: a $4,000 limit, 4 evaluations first, 8 from $4,000 of profit. "
              "`python tools\\perps_scale.py status` says what to buy next. On coin flips 87% of those runs end in profit and none loses more than $4,000.",
              "The first week on live accounts measures the real fill against the signal price; the plan assumes limit entries."]),
    "propr": dict(
        page="perps-propr.html", trades="Bot (propr_bot.py)", status="Ready: bot on the peak plan, 180 offline checks pass.",
        steps=["Buy {n} Propr 1-Step Max 50K evaluations (3% daily limit) at {fee} each with code MAX4, four per order: {buy}.",
               "Make an API key at Propr and save it in a file only you hold.",
               NEWS, RELAY,
               "See what the bot sees: `python tools\\propr_bot.py status --key-file F`.",
               "Dry run on your real accounts, nothing sent: `python tools\\propr_bot.py --key-file F`.",
               "Test orders on Propr's Beta host first: `python tools\\propr_bot.py --beta --key-file F --send`.",
               "Live, started by you only: `python tools\\propr_bot.py --key-file F --send`."],
        open=["This is the firm that needs the most cash. Starting it after E8 or MyFundedPerps has paid out lowers what you put in.",
              "Each trade is about 27 units of the index: check the first fills against the signal price."]),
    "mfp": dict(
        page="perps-mfp.html", trades="Bot (mfp_bot.py, Engine 4 plan)",
        status="Not ready for live: the bot is on the peak plan and 196 offline checks pass, but its Engine 4 plan refuses live mode until you say to open it.",
        steps=["Buy {n} MyFundedPerps Elite 50K evaluations (3% daily limit, 80% split) at {fee} each: {buy}.",
               NEWS,
               "Start the signal relay: `python tools\\e4_relay.py`. This firm takes Engine 4 signals only, 09:30 to 16:00 New York.",
               "Dry run on your real accounts, nothing sent: `python tools\\mfp_bot.py run --mode dry --engine4-plan`.",
               "Sandbox run with a test key: `python tools\\mfp_bot.py run --mode sandbox --engine4-plan`.",
               "Live: not open yet. It needs your word, then one change in the bot."],
        open=["Your live account list has no Elite 50K account yet; the plan trades only those.",
              "The old G1 plan for this firm is unchanged and stopped since 29 November."]),
    "tradeify": dict(
        page="perps-tradeify.html", trades="By hand", status="No bot: Tradeify's rules prohibit automated trading, so you place these trades yourself.",
        steps=["Buy {n} Tradeify Limitless 50K evaluations (3% daily limit, no consistency rule, reduced fees) at {fee} each with code LAUNCH: {buy}. The code ends on 31 December 2026; after that the price is $708.40.",
               "Start the signal relay so the alerts arrive: `python tools\\e4_relay.py`.",
               "Take Engine 4 signals from 09:30 to 16:00 New York only, one account at a time, each account once a day, funded accounts first.",
               "Every trade: limit entry at the signal price, 25-point stop, risk 2.8% of the account ($1,410). Evaluations aim at the pass target; funded accounts aim at 100 points (1:4)."],
        open=["Whether Tradeify allows more than two evaluations at once is not checked.",
              "By hand you will miss signals the test took. Missed signals lower the result; they do not raise the risk."]),
    "vest": dict(
        page="perps-vest.html", trades="By hand", status="Left out: do not start it. With coin-flip direction it loses under hard stress.",
        steps=["Nothing to buy. Vest stays out of the system because its best plan loses money on coin flips under hard stress, and under normal stress only {win} of runs end in profit.",
               "It also gives funded accounts no API, so every trade would be placed by hand."],
        open=[]),
}


def row(d: dict, pick) -> dict:
    x = next(r for r in d["entryCost"] if pick(r))
    return x["coin"]


def build() -> dict:
    out = {}
    for k in ORDER:
        d = json.loads((DATA / f"review-perps-{k}.json").read_text(encoding="utf-8"))
        f = d["firms"][k]
        s = row(d, lambda r: r.get("limit") and not r.get("stopSlip"))
        h = row(d, lambda r: r.get("limit") and r.get("stopSlip"))
        money = lambda v: f"${v:,.2f}"
        fill = dict(n=f["evalSeats"], fee=money(f["fee"]), buy=money(f["fee"] * f["evalSeats"]), win=f"{s['profitRate']:.1%}")
        t = TEXT[k]
        out[k] = dict(name=f["name"], page=t["page"], trades=t["trades"], status=t["status"], inSystem=k != "vest",
                      steps=[x.format(**fill) for x in t["steps"]], open=t["open"],
                      solo=dict(firstBuy=round(f["fee"] * f["evalSeats"], 2), cash=s["p99CashPeak"], net=s["meanNet"], win=s["profitRate"],
                                pace=s["meanPace"], worst=s["minNet"], hardNet=h["meanNet"], hardWin=h["profitRate"], hardCash=h["p99CashPeak"]),
                      inputHash=d["inputs"]["inputHash"])
    return dict(order=list(ORDER), firms=out)


if __name__ == "__main__":
    text = json.dumps(build(), indent=1) + "\n"
    target = DATA / "perps-start.json"
    if "--check" in sys.argv:
        ok = target.exists() and target.read_text(encoding="utf-8") == text
        print("perps-start.json is current" if ok else "perps-start.json is NOT current: run tools/perps_start.py")
        sys.exit(0 if ok else 1)
    target.write_text(text, encoding="utf-8", newline="\n")
    print("wrote", target)
