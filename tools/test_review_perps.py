"""Offline checks for the account mechanics, cash statistics and exported data."""
import json
import unittest
from dataclasses import replace
from datetime import date, datetime

import review_perps
from review_perps import (BEST, FIRMS, OUT, Book, OpenTape, aggregate, coin_stream, mfp_units, settlement_gaps,
                          transitions, worst21)

E8, PROPR, MFP = FIRMS


def target(entry, side, tp):
    return tp, "target", entry + 1


def keep(funded, profit, base, entry, side):
    return "keep", profit, base, 0, entry + 3


def bars(start, closes, spread=1.):
    """Minute bars from a UTC time: (timestamps, [open, high, low, close]) with each bar flat at its close."""
    first = int(datetime.fromisoformat(start).timestamp()) * 10**9
    ts = [first + 60 * 10**9 * i for i in range(len(closes))]
    return ts, [list(closes), [x + spread for x in closes], [x - spread for x in closes], list(closes)]


class TestOpenTrades(unittest.TestCase):
    """Perps trades with no clock exit."""

    def setUp(self):
        review_perps.HOLD = True
        self.addCleanup(setattr, review_perps, "HOLD", False)
        self.addCleanup(review_perps.SIGNAL_TAGS.clear)

    def test_no_close_at_1530_and_funding_moves_an_evaluation_target(self):
        # 15:20 to 17:19 New York on a Monday: past 15:30, still open; the target is reached at 16:50.
        ts, arr = bars("2026-10-05T19:20:00+00:00", [100.] * 90 + [131.] * 30)
        tape = OpenTape(ts, arr, ["NQZ6"] * 120)
        points, why, (ahead, minute), hours, ref = tape.walk("e8", 0, 1, 30, 25, True, 0.)
        self.assertEqual((points, why, ahead, minute, hours, ref), (30, "target", 0, 22 * 60 + 50, 1, 0.))
        # An evaluation has to clear the funding too: 31.6 points of price are needed at 1.6 an hour, the high gives 31.75.
        for carry, expected in ((1.6, "target"), (1.9, "flatten")):
            review_perps.CARRY, keep = carry, review_perps.CARRY
            self.assertEqual(tape.walk("e8", 0, 1, 30, 25, False, 0.)[1], expected)
            review_perps.CARRY = keep

    def test_contract_change_is_not_a_price_move(self):
        ts, arr = bars("2026-09-10T14:00:00+00:00", [100.] * 5 + [400.] * 5)
        tape = OpenTape(ts, arr, ["NQU6"] * 5 + ["NQZ6"] * 5)
        self.assertEqual(tape.walk("e8", 0, 1, 30, 25, True, 0.)[1], "flatten")
        self.assertEqual(tape.o, [400.] * 10)

    def test_daily_reset_lifts_the_stop_only_where_the_limit_is_set_from_equity(self):
        # 23:50 New York at 100, up to 120 before midnight, back to 98 after it: a stop 15 behind the reset price is hit.
        ts, arr = bars("2026-10-06T03:50:00+00:00", [100.] * 5 + [120.] * 5 + [98.] * 10)
        tape = OpenTape(ts, arr, ["NQZ6"] * 20)
        points, why, _, _, ref = tape.walk("mfp", 0, 1, 60, 25, True, 15.)
        self.assertEqual((why, ref), ("stop", 120. - 100.25))
        self.assertAlmostEqual(points, 98. - .25 - 100.25)  # the bar opened through the lifted stop
        for key in ("e8", "propr", "tradeify"):
            self.assertEqual(tape.walk(key, 0, 1, 60, 25, True, 15.)[1], "flatten")

    def test_tradeify_closes_before_the_weekend(self):
        ts, arr = bars("2026-10-09T20:30:00+00:00", [100.] * 30)  # Friday 16:30 to 16:59 New York
        tape = OpenTape(ts, arr, ["NQZ6"] * 30)
        self.assertEqual(tape.walk("tradeify", 0, 1, 60, 25, True, 15.)[1:3], ("flatten", (0, 22 * 60 + 44)))
        self.assertEqual(tape.walk("propr", 0, 1, 60, 25, True, 0.)[2], (1, 0))  # open at the end: closes in the next session

    def test_a_held_trade_keeps_its_seat_and_blocks_its_firm(self):
        firm = replace(BEST["propr"], evalSeats=2, fundedSeats=1)
        review_perps.SIGNAL_TAGS.update({1: (600, False), 2: (700, False), 3: (600, False), 4: (700, False)})
        # Entry 1 closes two sessions later at 10:30 New York; everything else at once.
        step = lambda funded, profit, base, entry, side: ("pass", 0, 0, 0, (2, 990)) if entry == 1 else ("keep", 5., 0, 0, (0, 961))
        book = Book(firm, step, 4, 1)
        book.open_day(1)
        book.trade_day(0, 1, [(1, 0, 1), (2, 0, 1)])
        self.assertEqual((book.trades, len(book.evals), book.passes), (1, 1, 0))
        self.assertEqual(book.open_day(2), 0)  # the account in the trade still fills its seat
        book.trade_day(1, 2, [(3, 0, 1)])
        self.assertEqual(book.trades, 1)
        self.assertEqual(book.open_day(3), 0)
        book.trade_day(2, 3, [(3, 0, 1), (4, 0, 1)])  # 10:00 is before the close, 11:40 is after it
        self.assertEqual((book.trades, book.passes, len(book.evals), len(book.queue)), (2, 1, 1, 1))

    def test_a_held_trade_can_close_on_a_date_without_entries(self):
        monday = date(2026, 10, 12).toordinal()
        firm = replace(BEST["propr"], evalSeats=1, fundedSeats=1)
        review_perps.SIGNAL_TAGS.update({1: (600, False)})
        book = Book(firm, lambda *_: ("pay", 0, 0, 300., (1, 900)), 2, 2, gaps=settlement_gaps([monday, monday + 4]))
        book.queue.append(0)
        book.open_day(monday)
        book.trade_day(0, monday, [(1, 0, 1)])
        self.assertEqual((book.payouts, len(book.funded), book.holding(True)), (0, 0, 1))
        book.open_day(monday + 4)  # closed on the 13th, paid on the 15th
        self.assertEqual((book.payouts, book.received, len(book.funded), book.holding(True)), (1, 300., 1, 0))

    def test_a_signal_against_another_firms_open_trade_is_skipped(self):
        # Signals at 10:00 long, 11:00, 12:00 and 13:00 short, 14:00 long. E8's trades last 30 minutes. Propr's first
        # one is open until 12:00, that minute included, so E8 may not go short at 11:00 and 12:00.
        review_perps.SIGNAL_TAGS.update({k: (540 + 60 * k, False) for k in range(1, 6)})
        self.addCleanup(setattr, review_perps, "CROSS", False)
        ends = {"e8": {1: 990, 2: 1050, 3: 1110, 4: 1170, 5: 1230}, "propr": {1: 1080, 4: 1185, 5: 1240}}
        for cross, expected in ((True, [3, 3]), (False, [5, 3])):
            review_perps.CROSS = cross
            books = []
            for key in ("e8", "propr"):
                step = lambda funded, profit, base, entry, side, key=key: ("keep", 0., 0, 0, (0, ends[key][entry]))
                books.append(Book(replace(BEST[key], evalSeats=9, fundedSeats=1), step, 2, 1))
                books[-1].open_day(1)
            review_perps.trade_together(books, 0, 1, [(1, 0, 1), (2, 0, -1), (3, 0, -1), (4, 0, -1), (5, 0, 1)])
            self.assertEqual([b.trades for b in books], expected)

    def test_a_trade_held_overnight_still_blocks_the_other_side(self):
        review_perps.SIGNAL_TAGS.update({1: (600, False), 2: (600, False), 3: (700, False)})
        review_perps.CROSS = True
        self.addCleanup(setattr, review_perps, "CROSS", False)
        held = Book(replace(BEST["propr"], evalSeats=2, fundedSeats=1), lambda *_: ("keep", 0., 0, 0, (1, 1000)), 3, 1)
        free = Book(replace(BEST["e8"], evalSeats=4, fundedSeats=1), lambda *_: ("keep", 0., 0, 0, (0, 961)), 3, 1)
        for i, day in enumerate(([(1, 0, 1)], [(2, 0, -1), (3, 0, -1)])):  # it closes on day two at 10:40, minute 1000
            for b in (held, free):
                b.open_day(i + 1)
            review_perps.trade_together([held, free], i, i + 1, day)
        self.assertEqual((held.trades, free.trades), (2, 2))

    def test_exports_say_so(self):
        for key in ("all", "e8", "propr", "mfp", "tradeify"):
            said = json.loads(OUT.with_name(f"review-perps-{key}.json").read_text(encoding="utf-8"))["assumptions"]
            self.assertTrue(said["hold"])
            self.assertEqual(said.get("cross", False), key == "all")
        for name in ("review-perps.json", "review-perps-5cfd.json"):
            self.assertNotIn("hold", json.loads(OUT.with_name(name).read_text(encoding="utf-8"))["assumptions"])


class TestAccounts(unittest.TestCase):
    def test_evaluation_slots_held_by_waiting_passes(self):
        for firm in (E8, PROPR):
            book = Book(firm, keep, 3, 2)
            book.funded.extend([(0., 0., 0)] * firm.fundedSeats)
            book.queue.extend([1] * 2)
            self.assertAlmostEqual(book.open_day(2), (firm.evalSeats - 2) * firm.fee)
            book.trade_day(0, 2, [])
            self.assertEqual(book.open_day(12), 0)
            self.assertEqual(len(book.queue), 2)
            book.funded.pop()
            self.assertEqual(book.open_day(13), firm.fee)
            self.assertEqual(len(book.queue), 1)
            self.assertEqual(len(book.funded), firm.fundedSeats)

    def test_settlement_calendar(self):
        days = [date(2026, 10, d).toordinal() for d in (9, 12, 16)]
        self.assertEqual(settlement_gaps(days), ((), (), tuple(days[1] + i for i in (1, 2, 3))))
        self.assertRaises(ValueError, settlement_gaps, days[::-1])
        self.assertRaises(ValueError, settlement_gaps, days + [date(2026, 12, 25).toordinal()])

    def test_open_dates_settle_before_purchases_and_release_seat(self):
        monday = date(2026, 10, 12).toordinal()
        gaps = settlement_gaps([monday, monday + 4])
        for original in FIRMS:
            firm = replace(original, evalSeats=1, fundedSeats=1, copies=1)
            def step(funded, profit, base, entry, side):
                return ("pay" if funded else "dead", 0, 0, 300, entry)
            book = Book(firm, step, 2, 2, gaps=gaps)
            book.queue.append(monday - 1)
            book.open_day(monday)
            book.trade_day(0, monday, [(1, 1, 1), (2, 2, 1)])
            self.assertEqual(book.summary(1)["pending"], 300)
            book.open_day(monday + 4)
            self.assertEqual(book.trades, 2)
            self.assertEqual(book.payouts, 1)
            self.assertAlmostEqual(book.cash, 300 - 2 * firm.fee)
            self.assertEqual(book.peak, firm.fee)
            self.assertEqual(book.summary(2)["pending"], 0)
            book.trade_day(1, monday + 4, [(3, 3, 1)])
            self.assertEqual(book.summary(2)["pending"], 300)
            self.assertEqual(book.summary(2)["betweenPaid"], 300)
            self.assertEqual(book.trades, 3)

    def test_settlement_only_dates_do_not_promote_or_buy_accounts(self):
        monday = date(2026, 10, 12).toordinal()
        gaps = settlement_gaps([monday, monday + 4])
        firm = replace(PROPR, evalSeats=1, fundedSeats=1, copies=1)
        book = Book(firm, lambda *_: ("pass", 0, 0, 0, 1), 2, 2, gaps=gaps)
        book.open_day(monday)
        book.trade_day(0, monday, [(1, 1, 1)])
        self.assertEqual((book.passes, book.buys, len(book.queue)), (1, 1, 1))
        book.open_day(monday + 4)
        self.assertEqual((book.skipped, book.trades, book.buys, len(book.funded)), (3, 1, 2, 1))

    def test_e8_payout_and_floor(self):
        step = transitions(E8, 1.5, target, [26400])
        first = step(True, 0, 0, 0, 1)
        self.assertAlmostEqual(first[1], 1000)
        self.assertEqual(first[0], "keep")
        payout = step(True, first[1], 0, 0, 1)
        self.assertEqual(payout[0], "pay")
        for amount in payout[1:4]:
            self.assertAlmostEqual(amount, 1000)
        flat = transitions(E8, 1.5, lambda *_: (6, "flatten", 10), [26400])
        self.assertEqual(flat(True, 1500, 1400, 0, 1)[0], "keep")
        stop = transitions(E8, 1.5, lambda *_: (-25.25, "stop", 10), [26400])
        self.assertEqual(stop(True, 500, 500, 0, 1)[0], "dead")
        self.assertEqual(stop(True, 500, 0, 0, 1)[0], "keep")

    def test_entry_cost(self):
        # A worse fill is a known cost, like the fee: sizes allow for it and it comes off every trade.
        fee = 2 * .1 * .0001 * 26400
        stop = lambda *_: (-25.25, "stop", 10)
        plain = transitions(PROPR, 1.5, stop, [26400])(False, 0, 0, 0, 1)
        worse = transitions(PROPR, 1.5, stop, [26400], 3)(False, 0, 0, 0, 1)
        self.assertEqual((plain[0], worse[0]), ("keep", "keep"))
        self.assertAlmostEqual(plain[1], -282)
        self.assertAlmostEqual(worse[1], -282)  # the same dollars at risk on fewer units
        seen = []
        def hit(entry, side, tp):
            seen.append(tp)
            return tp, "target", 10
        win = transitions(PROPR, 1.5, hit, [26400], 3)(True, 0, 0, 0, 1)
        self.assertAlmostEqual(seen[-1], 25)  # the 1:1 bracket stays where it is
        self.assertAlmostEqual(win[3], round(282 / (25 + 1.5 + fee + 3) * (25 - fee - 3 - .25) * .8, 2))
        e8 = transitions(E8, 1.5, hit, [26400], 2)(False, 0, 0, 0, 1)
        self.assertEqual(e8[0], "pass")  # a target set by profit moves out by the cost and still passes
        self.assertEqual(transitions(PROPR, 1.5, stop, [26400], 0)(False, 0, 0, 0, 1), plain)

    def test_mfp_sizing_and_minimum(self):
        self.assertEqual(MFP.minGross, 50)
        normal = mfp_units(MFP, 26400, 1.32, 0)
        self.assertAlmostEqual(normal, (300 - (291 / 25 * 1.32 + 1)) / 33)
        self.assertEqual(mfp_units(MFP, 26400, 1.32, -400), 0)
        self.assertAlmostEqual(mfp_units(MFP, 26400, 1.32, -250), (250 - (291 / 25 * 1.32 + 1)) / 25)
        book = Book(MFP, keep, 5, 2)
        book.queue.extend([1] * 12)
        book.open_day(2)
        self.assertEqual((len(book.evals), len(book.funded), len(book.queue)), (10, 10, 2))
        book.received = 100_000
        book.evals.clear()
        self.assertEqual(book.open_day(3), 0)

    def test_opposing_positions_and_mfp_single_position(self):
        signals = [(1, 1, 1), (2, 2, 1), (3, 3, -1), (5, 5, -1), (6, 6, -1)]
        for firm, count in [(MFP, 2), (PROPR, 15)]:
            book = Book(firm, keep, 5, 2)
            book.open_day(1)
            book.trade_day(0, 1, signals)
            self.assertEqual(book.trades, count)

    def test_purchases_before_receipt_and_pause(self):
        firm = replace(PROPR, evalSeats=1, fundedSeats=1, copies=1)
        book = Book(firm, lambda funded, *args: ("pay" if funded else "dead", 0, 0, 200, 1), 5, 2)
        book.queue.append(0)
        for i in range(3):
            book.open_day(i + 1)
            book.trade_day(i, i + 1, [(1, 1, 1), (3, 3, 1)])
        self.assertEqual(book.peak, 3 * firm.fee)
        self.assertEqual(book.cash, 200 - 3 * firm.fee)
        self.assertEqual(book.payouts, 1)
        self.assertEqual(book.trades, 4)
        self.assertEqual(book.funded[0][2], 3)

    def test_empirical_tail_and_pace(self):
        samples = [dict(cashPeak=i, net=100-i, pace=100-i, fullPace=i, firstPace=-i,
                        secondNet=100-i) for i in range(1, 101)]
        metrics = aggregate(samples)
        self.assertEqual(metrics["p99CashPeak"], 99)
        self.assertEqual(metrics["maxCashPeak"], 100)
        self.assertEqual(metrics["profitRate"], .99)
        self.assertEqual(metrics["secondProfitRate"], .99)
        self.assertEqual(metrics["meanFullPace"], 50.5)
        self.assertEqual(metrics["minFirstPace"], -100)
        self.assertEqual(worst21([10000] * 20 + [0] * 21 + [-42]), -42)
        source = [[(i, i, 1) for i in range(10)]]
        self.assertEqual(coin_stream(source, 42), coin_stream(source, 42))
        self.assertNotEqual(coin_stream(source, 42), coin_stream(source, 43))

    def test_export(self):
        data = json.loads(OUT.read_text(encoding="utf-8"))
        n = data["window"]["days"]
        self.assertEqual(data["window"]["signals"], data["inputs"]["counts"]["accepted"])
        self.assertEqual(data["assumptions"]["settlementOnlyDates"], [
            date(2026, month, day).isoformat() for month, first in ((9, 9), (10, 13), (12, 9))
            for day in range(first, first + 3)])
        for case in (data, data["stress"]):
            own = case["historical"]
            self.assertAlmostEqual(own["fullPace"], own["net"] * 21 / n, places=2)
            self.assertAlmostEqual(own["firstPace"], own["dailyNet"][n//2 - 1] * 21 / (n//2), places=2)
            self.assertAlmostEqual(own["secondNet"], own["net"] - own["dailyNet"][n//2 - 1])
            self.assertEqual(own["worst21"], worst21(own["dailyNet"]))
            self.assertEqual(own["net"], own["dailyNet"][-1])
            self.assertAlmostEqual(own["pace"], (own["net"] - own["dailyNet"][n//2 - 1]) * 21 / (n - n//2), places=2)
            self.assertGreaterEqual(own["cashPeak"], -min(own["dailyNet"]))
            self.assertEqual(own["cashPeak"], -min(own["dailyBeforeReceipts"]))
            self.assertEqual(len(own["dailyBeforeReceipts"]), n)
            self.assertAlmostEqual(sum(own["dailyBetweenReceipts"]), own["betweenPaid"])
            self.assertAlmostEqual(sum(own["dailyNet"]) - sum(own["dailyBeforeReceipts"]) + own["betweenPaid"],
                                   own["paid"])
            self.assertTrue(all(before <= after for before, after in zip(own["dailyBeforeReceipts"], own["dailyNet"])))
            self.assertEqual(set(own["byFirm"]), {"e8", "propr", "mfp"})
            for key in ("net", "paid", "pending", "payouts", "evals", "passes", "trades", "betweenPaid"):
                self.assertAlmostEqual(sum(f[key] for f in own["byFirm"].values()), own[key])
            for firm in FIRMS:
                row = own["byFirm"][firm.key]
                self.assertAlmostEqual(row["net"], row["paid"] - row["evals"] * firm.fee)
                self.assertGreaterEqual(row["pending"], 0)
            for kind in ("coin", "bootstrap"):
                self.assertGreaterEqual(case[kind]["maxCashPeak"], case[kind]["p99CashPeak"])
                self.assertEqual(case[kind]["meanNet"], case[kind]["dailyNet"][-1])
                self.assertAlmostEqual(case[kind]["meanFullPace"], case[kind]["meanNet"] * 21 / n, delta=.011)
                self.assertEqual(set(case[kind]["byFirm"]), set(own["byFirm"]))

    def test_three_firm_comparison(self):
        """Regress against the separate three-firm cash comparison for this tape."""
        report = json.loads(OUT.read_text(encoding="utf-8"))
        self.assertEqual(set(report["firms"]), {"e8", "propr", "mfp"})
        self.assertEqual(report["assumptions"]["buyFirstDay"], 4128.20)
        self.assertEqual(report["assumptions"]["seats"], 88)
        self.assertEqual(report["window"]["days"], 102)
        self.assertEqual(report["window"]["signals"], 993)
        for case, historical, bootstrap, coin in (
            (report, (14758.39, 43690.88, 8995.18, 17951.32, -13467.00),
             (21966.39, 29991.98, 51420.50, 10586.57, 14614.04, -9610.99, -18311.56, .989),
             (39367.40, 54832.36, 9116.95, 1877.02, 5128.48, -50646.49, -23774.63, .643)),
            (report["stress"], (18638.76, 27796.49, 5722.81, 15681.38, -16848.23),
             (27352.52, 33605.55, 34805.01, 7165.74, 12383.39, -23593.63, -20146.65, .948),
             (43336.57, 56112.15, 839.07, 172.75, 4294.80, -53888.83, -24274.85, .499)),
        ):
            keys = ("cashPeak", "net", "fullPace", "pace", "worst21All")
            self.assertEqual(tuple(case["historical"][k] for k in keys), historical)
            for name, reference in (("coin", coin), ("bootstrap", bootstrap)):
                row = case[name]
                self.assertEqual(row["runs"], 1000)
                keys = ("p99CashPeak", "maxCashPeak", "meanNet", "meanFullPace", "meanPace", "minNet",
                        "worst21All", "profitRate")
                self.assertEqual(tuple(row[k] for k in keys), reference)

    def test_sensitivity_ledger(self):
        data = json.loads(OUT.read_text(encoding="utf-8"))
        sensitivity = json.loads(OUT.with_name("review-sensitivity.json").read_text(encoding="utf-8"))
        checks = {r["key"]: r for r in sensitivity["checks"]}
        for case, row in ((data, sensitivity["bridge"][-1]), (data["stress"], checks["stress"])):
            for key in ("dailyBeforeReceipts", "dailyBetweenReceipts", "dailyNet", "cashPeak", "net", "paid"):
                self.assertEqual(case["historical"][key], row[key])
        for row in sensitivity["bridge"] + sensitivity["checks"]:
            closes = [0.] + row["dailyNet"][:-1]
            for prior, gap, fee, pre in zip(closes, row["dailyBetweenReceipts"], row["dailyFees"],
                                           row["dailyBeforeReceipts"], strict=True):
                self.assertAlmostEqual(prior + gap - fee, pre)


if __name__ == "__main__":
    unittest.main()
