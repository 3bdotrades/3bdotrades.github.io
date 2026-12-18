"""In-memory paper fixtures only. No access to signals, archives or accounts."""
import unittest
import review_five_forward as paper


def signal(t, **kw):
    return dict(dict(type="OPEN", ts_utc=t.isoformat(), side="long", late_s=1, contract=paper.CONTRACT), **kw)


class TestForward(unittest.TestCase):
    def setUp(self):
        self.a, self.b = [paper.session(d)[0].astimezone(paper.timezone.utc) for d in paper.DAYS]
        self.indices = {self.a: 0, self.b: 1}
        self.pair = [signal(self.a), signal(self.b)]
        self.win = (26000, 26080, 25995, 26040)
        self.loss = (26000, 26001, 25900, 25990)

    def test_trading_date_cutoff_and_deduplication(self):
        cutoff = paper.session(paper.DAYS[1])[1] - paper.timedelta(hours=1)
        gos, counts = paper.select(self.pair + [signal(self.a), signal(cutoff), signal(self.b, late_s=21)],
                                   self.indices)
        self.assertEqual([len(gos[d]) for d in paper.DAYS], [1, 1])
        self.assertEqual(counts, dict(open=5, duplicates=1, cutoff=1, staleOrEarly=1, eligible=2))

    def test_direction_or_contract_conflict_blocks(self):
        for extra in [signal(self.a, side="short"), signal(self.b, contract="NQ 12-26")]:
            self.assertRaises(ValueError, paper.select, self.pair + [extra], self.indices)

    def test_missing_conflicting_and_stale_bars(self):
        bar = dict(bar=self.a.isoformat(), instrument=paper.CONTRACT, o=26000, h=26001, l=25999, c=26000,
                   written_at=(self.a + 2*paper.MINUTE).isoformat())
        self.assertRaises(ValueError, paper.read_bars, [bar], set(self.indices))
        self.assertRaises(ValueError, paper.read_bars, [bar, dict(bar, h=26002)], {self.a})
        self.assertEqual(paper.read_bars([bar], {self.a})[1][0]["writeLagSec"], 60)

    def test_fresh_progress_and_list_only_replacement(self):
        gos, _ = paper.select(self.pair, self.indices)
        original = paper.model.buy_batch
        carry = paper.replay(gos, {self.a: self.win, self.b: self.win}, 1)
        self.assertEqual((carry["fees"], carry["passes"]), (154, 0))
        self.assertEqual([t["days"] for t in carry["trades"]], [1, 2])
        retry = paper.replay(gos, {self.a: self.loss, self.b: self.win}, 4)
        self.assertEqual((retry["opening"], retry["replacements"], retry["netCash"]), (616, 1, -673))
        self.assertEqual(retry["trades"][1]["days"], 1)
        self.assertIs(paper.model.buy_batch, original)

    def test_ambiguous_bracket_blocks_and_restores_prices(self):
        gos, _ = paper.select(self.pair, self.indices)
        original = paper.model.buy_batch
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            paper.replay(gos, {self.a: (26000, 26500, 25500, 26000), self.b: self.win}, 1)
        self.assertIs(paper.model.buy_batch, original)


if __name__ == "__main__":
    unittest.main()
