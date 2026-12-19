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
ORDER = ("e8", "propr", "mfp", "tradeify")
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
              "The bot sends a limit order 5 points through the price, which fills like a market order; the tab's first figures assume a limit resting at the signal price. The first week on live accounts measures the real fill against the signal price."]),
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
              "Each trade is about 27 units of the index, and the bot enters at market: check the first fills against the signal price.",
              "Replace lost evaluations four at a time, when four seats are free, so every order takes MAX4. In the staged start waiting costs nothing; buying them one at a time at the $495 list price takes about a sixth off the coin-flip average (tested 19 December 2026)."]),
    "mfp": dict(
        page="perps-mfp.html", trades="Bot (mfp_bot.py, Engine 4 plan)",
        status="Ready: the bot is on the peak plan, 200 offline checks pass, and its Engine 4 plan was opened for live accounts on 19 December 2026. It has not placed a live order on this plan yet.",
        steps=["Buy {n} MyFundedPerps Elite 50K evaluations (3% daily limit, 80% split) at {fee} each: {buy}.",
               NEWS,
               "Start the signal relay: `python tools\\e4_relay.py`. This firm takes Engine 4 signals only, 09:30 to 16:00 New York.",
               "Dry run on your real accounts, nothing sent: `python tools\\mfp_bot.py run --mode dry --engine4-plan`.",
               "Sandbox run with a test key: `python tools\\mfp_bot.py run --mode sandbox --engine4-plan`.",
               "Live, yours to start: `python tools\\mfp_bot.py run --mode live --engine4-plan`. It asks for the word LIVE and trades Elite 50K accounts only."],
        open=["Your live account list has no Elite 50K account yet; the plan trades only those.",
              "The bot enters at market; the tab's first figures assume limit entries. With market entries the coin-flip result is about $15,200 instead of $18,500.",
              "The old G1 plan for this firm is unchanged and stopped since 29 November. Do not run it and this plan at the same time."]),
    "tradeify": dict(
        page="perps-tradeify.html", trades="By hand", status="No bot: Tradeify's rules prohibit automated trading, so you place these trades yourself.",
        steps=["Buy {n} Tradeify Limitless 50K evaluations (3% daily limit, no consistency rule, reduced fees) at {fee} each with code LAUNCH: {buy}. The code ends on 31 December 2026; after that the price is $708.40.",
               "Start the signal relay so the alerts arrive: `python tools\\e4_relay.py`.",
               "Take Engine 4 signals from 09:30 to 16:00 New York only, one account at a time, each account once a day, funded accounts first.",
               "Every trade: limit entry at the signal price, 25-point stop, risk 2.8% of the account ($1,410). Evaluations aim at the pass target; funded accounts aim at 100 points (1:4)."],
        open=["Whether Tradeify allows more than two evaluations at once is not checked.",
              "The staged start reaches Tradeify after the LAUNCH code has ended. At the $708.40 list price its coin-flip average is about 7% lower; without Tradeify at all it is about 3% lower (tested 19 December 2026).",
              "By hand you will miss signals the test took. Missed signals lower the result; they do not raise the risk."]),
}


# The staged start under one cash limit: the scaling ledger's steps (trade-alerts-wip tools\\perps_scale.py) and their
# test of 19 Dec 2026 (addfirm.py: 300 runs of 102 sessions, limit entries, each firm on its peak plan). Typed by hand.
LADDER = dict(
    limit=4000, runs=300, title="Start small and add firms from profit",
    intro=", all firms together. Start with E8 and add each next firm when total profit (payouts received less everything spent on evaluations) reaches its level.",
    note="limit entries unless a row says market, each firm on its own plan. The bots enter at market; the real entry cost is not measured at E8 or Propr.",
    steps=[dict(at=0, what="E8: 4 evaluations", reached=1.0, session=1),
           dict(at=3000, what="Add MyFundedPerps: 4 evaluations", reached=.80, session=33),
           dict(at=5000, what="E8 up to 8 evaluations", reached=.69, session=56),
           dict(at=8000, what="Add Propr: 8 evaluations", reached=.61, session=64),
           dict(at=12000, what="Add Tradeify: 2 evaluations, by hand", reached=.45, session=78)],
    results=[dict(label="These steps · coin flip · stress test", mean=22135, median=10224, win=.853, worst=-3999),
             # Market entries, as the bots trade (tools\\ladder_market.py 300, 19 Dec 2026, the same 300 runs; prices in tools\\ladder_prices.py).
             dict(label="These steps · coin flip · stress test, market entries costing 1.5 points", mean=19410, median=9258, win=.843, worst=-3993),
             dict(label="These steps · coin flip · stress test, market entries costing 2.5 points", mean=9916, median=4628, win=.740, worst=-3993),
             dict(label="These steps · coin flip · hard stress", mean=2983, median=1726, win=.667, worst=-3993),
             dict(label="These steps · coin flip · hard stress, market entries costing 1.5 points", mean=2520, median=1299, win=.610, worst=-3999),
             dict(label="These steps · coin flip · hard stress, market entries costing 2.5 points", mean=1121, median=579, win=.543, worst=-3991),
             dict(label="These steps · engines · stress test", mean=48194, median=43262, win=.967, worst=-3998),
             dict(label="E8 alone, 4 then 8 at +$4,000 · coin flip · stress test", mean=9273, median=8735, win=.877, worst=-3987)],
    command="python tools\\perps_scale.py status")


# The same for The5ers CFD (trade-alerts-wip tools\\cfd_scale.py; month_check.py, 19 Dec 2026, 300 runs, market entries).
CFD_LADDER = dict(
    limit=1000, runs=300, title="Start small and add accounts from profit",
    intro=". Start with the four 50K Summer and Winter accounts ($357.20) and add the rest of the 22 when total profit (payouts and refunds received less everything spent on evaluations) reaches each level.",
    note="market entries, each account size on its own day plan. No start is back to zero by session 21 in every run: 15% of coin-flip runs are, 72% by session 42, 92% by session 63.",
    steps=[dict(at=0, what="2 Summer 50K, 2 Winter 50K", reached=1.0, session=1),
           dict(at=300, what="Add 2 Summer 100K, 2 Winter 100K", reached=.99, session=29),
           dict(at=800, what="Add 3 High Stakes New 10K, 3 of 5K, 3 of 2.5K", reached=.977, session=32),
           dict(at=1500, what="Add High Stakes Classic 100K", reached=.977, session=42),
           dict(at=3000, what="Add High Stakes New 25K, Classic 25K, Classic 5K, Classic 2.5K", reached=.977, session=49)],
    results=[dict(label="These steps · coin flip · stress test", mean=48471, median=46168, win=.983, worst=-997),
             dict(label="These steps · coin flip · stress test with 1.5 points of entry cost", mean=39149, median=37413, win=.937, worst=-997),
             dict(label="These steps · coin flip · hard stress", mean=32492, median=31589, win=.937, worst=-998),
             dict(label="These steps · engines · stress test", mean=82285, median=81314, win=.987, worst=-987),
             dict(label="The earlier steps, eight accounts first, $2,000 limit · coin flip · stress test", mean=63768, median=64036, win=.970, worst=-1969)],
    command="python tools\\cfd_scale.py status")

# The5ers futures under a hard limit (month_check.py, 19 Dec 2026, 300 runs). The ledger is trade-alerts-wip tools\\five_scale.py.
FIVE_LADDER = dict(
    limit=2000, runs=300, title="Cap the cash at $2,000",
    intro=". Buy all 20 evaluations on day one ($1,320). After that, replace a lost evaluation only while the total out of pocket stays under the limit, 50K accounts first.",
    note="both profiles on this page's plan. Without the limit the worst run is $9,901 out of pocket at its lowest. No run is back to zero by session 21, because the first payouts take about a month: 29% are by session 42, 80% by session 63, 93% by session 102.",
    steps=[dict(at=0, what="All 20: 5 × 25K and 5 × 50K on each profile", reached=1.0, session=1)],
    results=[dict(label="This limit · coin flip · stress test", mean=15229, median=15656, win=.930, worst=-1999),
             dict(label="This limit · coin flip · payouts take 10 sessions", mean=11123, median=11318, win=.920, worst=-1999),
             dict(label="This limit · engines · stress test", mean=29872, median=30785, win=.993, worst=-1987),
             dict(label="No limit · coin flip · stress test (the rest of this page)", mean=20163, median=19780, win=.993, worst=-512)],
    command="python tools\\five_scale.py status")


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
        out[k] = dict(name=f["name"], page=t["page"], trades=t["trades"], status=t["status"], inSystem=True,
                      steps=[x.format(**fill) for x in t["steps"]], open=t["open"],
                      solo=dict(firstBuy=round(f["fee"] * f["evalSeats"], 2), cash=s["p99CashPeak"], net=s["meanNet"], win=s["profitRate"],
                                pace=s["meanPace"], worst=s["minNet"], hardNet=h["meanNet"], hardWin=h["profitRate"], hardCash=h["p99CashPeak"]),
                      inputHash=d["inputs"]["inputHash"])
    return dict(order=list(ORDER), firms=out, ladder=LADDER, cfdLadder=CFD_LADDER, fiveLadder=FIVE_LADDER)


if __name__ == "__main__":
    text = json.dumps(build(), indent=1) + "\n"
    target = DATA / "perps-start.json"
    if "--check" in sys.argv:
        ok = target.exists() and target.read_text(encoding="utf-8") == text
        print("perps-start.json is current" if ok else "perps-start.json is NOT current: run tools/perps_start.py")
        sys.exit(0 if ok else 1)
    target.write_text(text, encoding="utf-8", newline="\n")
    print("wrote", target)
