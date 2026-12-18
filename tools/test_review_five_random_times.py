"""Offline null-schedule and synthetic tape checks."""
import unittest

import review_five_random_times as random_times

M = random_times.MINUTE


class RandomTimesTests(unittest.TestCase):
    def setUp(self):
        self.pool = [(k//120, k*M, k, 10000*M) for k in range(120*101)]

    def test_count_sorted_unique_random_times_and_directions(self):
        def sample(index):
            return random_times.schedule(self.pool, 101, 0, index)
        first = sample(0)
        self.assertEqual(first, sample(0))
        second = sample(1)
        rows = [row for session in first for row in session]
        self.assertEqual(len(rows), 980)
        self.assertEqual([t[1] for t in rows], list(range(980)))
        self.assertEqual([t[0] for t in rows], sorted({t[0] for t in rows}))
        self.assertEqual({t[4] for t in rows}, {-1, 1})
        self.assertNotEqual(list(map(len, first)), list(map(len, second)))
        self.assertNotEqual([t[4] for t in rows], [t[4] for day in second for t in day])
        self.assertRaises(ValueError, random_times.schedule, self.pool[:900], 101, 0, 0)

    def test_delayed_cases_are_paired_before_routing(self):
        regular = random_times.schedule(self.pool, 101, 0, 27)
        later = random_times.schedule(self.pool, 101, 1, 27)
        for before, after in zip(regular, later, strict=True):
            self.assertEqual(after, [(t+M, i, k+1, flat, sign) for t, i, k, flat, sign in before])

    def test_missing_minutes_roll_and_early_cutoff(self):
        for day, gap in (("2026-11-26", 45), ("2026-11-30", 60)):
            flat = random_times.audit.base.RP.S.flat_ns(day)
            cut = flat - gap*M
            ts = [cut - i*M for i in (12, 11, 10, 8, 7, 6, 5, 4, 3, 2, 1)] + [flat]
            symbols = ["NQZ6"] * len(ts)
            symbols[4] = "NQU6"
            prices = [[25000.] * len(ts) for _ in range(4)]
            prices[0][7] = float("nan")
            pool = random_times.slots([day], symbols, ts, prices)
            self.assertEqual([x[1] for x in pool], [cut-11*M, cut-2*M])
            self.assertRaises(ValueError, random_times.slots, [day], symbols, ts[:-1], prices)

    def test_evaluations_do_not_enforce_funded_consistency(self):
        for case in random_times.CASES:
            rule = random_times.audit.model(random_times.audit.CASES[case])
            record = dict(rule.blank(), usd="3000", peak="3000", best="2360", cum="3000", days=5)
            self.assertEqual(rule.status("eval", 50, record), "passed")
            self.assertEqual(rule.status("funded", 50, record), "trade")


if __name__ == "__main__":
    unittest.main()
