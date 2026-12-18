"""Offline regression tests for the 5ers cash ledger and signal routing."""
import unittest
from datetime import date, datetime, timedelta

from review_five import GAP_NS, NEW_YORK, Replay, SIZES, buy_batch, sale_batch, pace_metrics, summarize, with_backup, worst_month


def fixture(length, sizes=(25,), entries=1, *, start=date(2026, 7, 13), skip=(), calendar=True):
    days = []
    day = start
    while len(days) < length:
        if day.weekday() < 5 and day not in skip:
            days.append(day.isoformat())
        day += timedelta(days=1)
    gos = {
        d: [{"fill": k * GAP_NS, "e": i * entries + k, "fl": 1, "side": 1}
            for k in range(entries)]
        for i, d in enumerate(days)
    }
    sim = Replay(days, gos, [], (), sizes, settlement_calendar=calendar)
    sim.walk = lambda e, fl, side, stop, target: (target, "target", (e % entries) * GAP_NS)
    return sim


class TestFive(unittest.TestCase):
    def test_funding_starts_in_gap_and_sets_real_payout_clock(self):
        # Evaluation passes Oct 12. Funding starts Oct 14. Its first trade
        # is Oct 16, but the 14-day wait ends Oct 28, not Oct 30.
        skip = [date(2026, 10, d) for d in (13, 14, 15)]
        options = dict(start=date(2026, 10, 6), skip=skip)
        self.assertEqual(fixture(6, **options).run(2)["trades"], 6)
        self.assertEqual(fixture(6, **options, calendar=False).run(2)["trades"], 5)
        sim = fixture(14, **options)
        self.assertEqual(sim.dates[-1], date(2026, 10, 28))
        self.assertEqual(sim.run(2)["pendingCash"], 579)
        self.assertEqual(fixture(13, **options).run(2)["pendingCash"], 0)

    def test_gap_receipt_precedes_observed_purchase_and_same_day_payment_blocks(self):
        # First request Oct 12. A lag of 2 settles inside the gap on Oct 14.
        # A lag of 4 settles on the next observed day, Oct 16.
        gap = [date(2026, 10, d) for d in (13, 14, 15)]
        sim = fixture(18, (25, 50), 2, start=date(2026, 9, 18), skip=gap)
        self.assertEqual(sim.dates[-2:], [date(2026, 10, 12), date(2026, 10, 16)])

        def walk(e, fl, side, stop, target):
            if target == 59.25:
                return -stop - .25, "stop", (e % 2) * GAP_NS
            return target, "target", (e % 2) * GAP_NS

        sim.walk = walk
        early, same = sim.run(2), sim.run(4)
        self.assertEqual(early["dailyGapReceipts"][-1], 579)
        self.assertEqual(same["dailyGapReceipts"][-1], 0)
        self.assertGreater(early["dailyFees"][-1], 0)
        self.assertAlmostEqual(early["dailyBeforeReceipts"][-1] - same["dailyBeforeReceipts"][-1], 579)
        self.assertEqual(early["trades"], same["trades"] + 1)
        self.assertEqual(early["net"], same["net"])
        for row in (early, same):
            self.assertAlmostEqual(sum(row["dailyFees"]), row["fees"])
            self.assertEqual(-min(row["dailyBeforeReceipts"]), row["cashPeak"])

    def test_purchase_uses_only_opening_credits(self):
        self.assertEqual(buy_batch(SIZES, 0), (61600, 75))
        self.assertEqual(buy_batch([25], 75), (0, 23))
        self.assertEqual(buy_batch([50], 23), (5920, 10))

    def test_pass_request_receipt_and_replacement(self):
        # Pass Fri (i=4), fund Tue (6), request Tue (16), receive Thu (18).
        self.assertEqual(fixture(6).run(2)["trades"], 5)
        self.assertEqual(fixture(7).run(2)["trades"], 6)
        self.assertEqual(fixture(16).run(2)["pendingCount"], 0)
        pending = fixture(18).run(2)
        self.assertEqual(pending["pendingCash"], 579)
        self.assertEqual(pending["net"], -45.6)
        paid = fixture(19).run(2)
        self.assertEqual(paid["net"], 533.4)
        self.assertEqual(paid["trades"], pending["trades"])
        self.assertEqual(fixture(20).run(2)["trades"], paid["trades"] + 1)
        self.assertEqual(fixture(21).run(5)["payouts"], 0)
        self.assertEqual(fixture(22).run(5)["payouts"], 1)
        fifth = fixture(67).run(2)
        self.assertEqual((fifth["payouts"], fifth["evals"]), (5, 1))
        new = fixture(68).run(2)
        self.assertEqual((new["payouts"], new["evals"]), (5, 2))
        self.assertEqual(new["fees"], 83.2)

    def test_instant_payout_keeps_the_account_trading(self):
        # Pass i=4, fund i=6, 8 funded days reach the goal, request Tue i=16.
        def instant(n, lag):
            sim = fixture(n)
            sim.instant = sim.sale = True
            return sim.run(lag)
        before, asked = instant(16, 0), instant(17, 0)
        self.assertEqual(asked["trades"], before["trades"] + 1)      # it trades on the day of the request
        self.assertEqual((before["payouts"], asked["payouts"], asked["net"]), (0, 1, 530))      # 579 - 49
        late = instant(21, 5)
        self.assertEqual((late["payouts"], late["pendingCash"], late["pendingCount"]), (0, 579, 1))
        self.assertEqual(late["trades"], instant(21, 0)["trades"])   # only the cash waits, never the account
        self.assertEqual(instant(22, 5)["payouts"], 1)
        self.assertEqual(late["credits"], 0)

    def test_sale_prices_have_no_credits(self):
        self.assertEqual(sale_batch(SIZES), 66000)
        sim = fixture(1, SIZES)
        sim.sale = True
        self.assertEqual(sim.run(0)["firstBuy"], 660)

    def test_priority_and_peak_before_same_day_receipt(self):
        sim = fixture(19, (50, 25), 2)
        targets = {}

        def walk(e, fl, side, stop, target):
            targets[e] = target
            # The 25K fails each evaluation. A 50K passes and receives $965.
            if target == 53.25:
                return -stop - .25, "stop", (e % 2) * GAP_NS
            return target, "target", (e % 2) * GAP_NS

        sim.walk = walk
        result = sim.run(2)
        self.assertEqual(targets[0], 53.25)
        self.assertEqual(targets[12], 40.25)
        self.assertEqual(result["payoutCash"], 965)
        self.assertEqual(result["cashPeak"], result["fees"])
        self.assertGreater(result["cashPeak"], -min(result["dailyNet"]))

    def test_overlap_and_one_trade_per_seat(self):
        sim = fixture(1, (25, 25, 25), 3)
        sim.walk = lambda e, fl, side, stop, target: (target, "target", (e + 1) * GAP_NS)
        result = sim.run(2)
        self.assertEqual((result["trades"], result["missed"]), (2, 1))
        self.assertEqual(fixture(1, (25,), 3).run(2)["trades"], 1)

    def test_larger_evaluations_go_first(self):
        # One signal, lost: the account that took it is bought again next morning.
        for large_first, price in ((False, 49), (True, 83)):
            sim = fixture(2, (25, 50), 1)
            sim.sale, sim.large_evals_first = True, large_first
            sim.walk = lambda e, fl, side, stop, target: (-stop, "stop", 0)
            self.assertEqual(sim.run(0)["dailyFees"], [132, price])

    def test_backup_window_priority_and_conflicts(self):
        day = "2026-07-13"

        def at(h, m):
            return int(datetime(2026, 7, 13, h, m, tzinfo=NEW_YORK).timestamp()) * 10**9

        flat = at(15, 30)
        bars = [at(h, m) for h in range(9, 15) for m in range(60)]
        main = {day: [{"fill": at(10, 0), "e": bars.index(at(10, 0)), "fl": flat, "side": 1}]}
        g1 = {day: [{"fill": at(h, m), "fl": flat, "side": side} for h, m, side in (
            (9, 29, 1), (9, 30, 1), (10, 0, -1), (10, 5, 1), (10, 5, -1), (14, 30, -1), (14, 31, 1))]}
        rows, audit = with_backup([day], main, bars, g1)
        self.assertEqual([g["fill"] for g in rows[day]], [at(9, 30), at(10, 0), at(14, 30)])
        self.assertEqual([bool(g.get("backup")) for g in rows[day]], [True, False, True])
        self.assertEqual([bars[g["e"]] for g in rows[day]], [g["fill"] for g in rows[day]])
        self.assertEqual(audit["signals"], 2)
        self.assertEqual(len(main[day]), 1)

    def test_rolling_window_excludes_first_half(self):
        self.assertIsNone(worst_month([0] * 40))
        daily = [-1000] * 21 + [0] + list(range(100, 79, -1)) + [79]
        self.assertEqual(worst_month(daily), -21)

    def test_first_and_full_pace_use_distinct_cash_intervals(self):
        self.assertEqual(pace_metrics([-51] * 51 + [102] * 51),
                         dict(fullPace=21, firstPace=-21, pace=63))
        self.assertEqual(pace_metrics([-1, 0, 1]), dict(fullPace=7, firstPace=-21, pace=21))
        self.assertEqual(pace_metrics([5]), dict(fullPace=105, firstPace=None, pace=105))

    def test_second_profit_uses_cash_change_even_below_rounding(self):
        sample = fixture(102).run(2)
        rows = []
        for mid, end in ((-51, -50.99), (51, 1), (0, 0), (-51, 102)):
            daily = [mid] * 51 + [end] * 51
            rows.append(dict(sample, net=end, dailyNet=daily, **pace_metrics(daily)))
        result = summarize(rows)
        self.assertEqual(result["meanFirstPace"], -5.25)
        self.assertEqual(result["minFirstPace"], -21)
        self.assertEqual(result["minFullPace"], -10.5)
        self.assertEqual(result["meanFullPace"], 2.68)
        self.assertEqual(result["secondProfitRate"], .5)


if __name__ == "__main__":
    unittest.main()
