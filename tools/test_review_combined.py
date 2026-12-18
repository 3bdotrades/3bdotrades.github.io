"""Synthetic paired cash paths. No market files or live services required."""
from datetime import date, timedelta
import unittest

from review_combined import combine, five, perps, scenario
from review_inputs import block_indices


def book(before, closes):
    return {
        "dailyNet": closes, "cashPeak": max(0, -min(before)), "net": closes[-1],
        "paid": sum(c - b for c, b in zip(closes, before, strict=True)), "pending": 0,
        "evals": 0, "passes": 0, "payouts": 0, "trades": 0, "eligible": 0,
        "credits": 0, "missed": 0, "queued": 0, "expired": 0,
    }


class TestCombined(unittest.TestCase):
    def test_peak_precedes_receipts_and_uses_same_dates(self):
        a, b = [-100, -200, 200], [-50, -50, -300]
        f = book(a, [-100, 200, 200])
        p = book(b, b)
        result = combine(f, p, a, b)
        self.assertEqual(result["dailyBeforeReceipts"], [-150, -250, -100])
        self.assertEqual(result["dailyNet"], [-150, 150, -100])
        self.assertEqual(result["cashPeak"], 250)
        self.assertEqual(result["firstBuy"], 150)
        self.assertEqual(result["paid"], 400)
        self.assertEqual(result["fees"], 500)
        self.assertEqual(result["pace"], 525)

    def test_offsetting_cash_changes_preserve_rolling_dates(self):
        a = [0] * 22 + [-100] * 22
        b = [0] * 23 + [100] * 20 + [0]
        f = book(a, [0] * 22 + [-100] * 21 + [0])
        p = book(b, [0] * 22 + [100] * 21 + [0])
        result = combine(f, p, a, b)
        self.assertEqual(result["pace"], 0)
        self.assertEqual(result["worst21"], 0)
        self.assertEqual(result["cashPeak"], 100)

    def test_pre_receipt_validation(self):
        f = book([-10, -5], [-5, 0])
        with self.assertRaisesRegex(ValueError, "peak"):
            combine(f, f, [-10, -5], [-5, -5])
        with self.assertRaisesRegex(ValueError, "Missing cash dates"):
            combine(f, f, [-10, -5], [-10])
        with self.assertRaisesRegex(ValueError, "Purchases"):
            combine(f, f, [-10, 1], [-10, 1])

    def test_shared_directions_and_resampled_blocks_match_independent_runs(self):
        days = [(date(2026, 7, 13) + timedelta(days=i)).isoformat() for i in range(44)]
        samples = list(block_indices(len(days), 3))
        prices = [25000.0] * len(days)
        stream = [[(i, 0, 1 if i % 3 else -1)] for i in range(len(days))]
        gos = {d: [dict(e=i, fill=0, fl=10, side=stream[i][0][2])] for i, d in enumerate(days)}
        sim = five.Replay(days, gos, [], ())
        sim.walk = lambda e, fl, side, stop, tp: (tp, "target", 1) if side == 1 else (-stop - .25, "stop", 1)

        def walk(entry, side, target):
            return sim.walk(entry, 10, side, perps.STOP, target)

        ref_f = five.scenario(sim, 2, samples)
        ref_p = perps.scenario(days, stream, prices, walk, samples, 1.5, 2)
        combined = scenario(sim, stream, walk, prices, samples, ref_f, ref_p)
        self.assertEqual(combined["coin"]["runs"], 3)
        self.assertEqual(combined["bootstrap"]["runs"], 3)
        self.assertEqual(combined["historical"]["firstBuy"], 6784.2)
        ref_f["coin"]["minNet"] += 1
        with self.assertRaisesRegex(ValueError, "5ers coin minNet"):
            scenario(sim, stream, walk, prices, samples, ref_f, ref_p)


if __name__ == "__main__":
    unittest.main()
