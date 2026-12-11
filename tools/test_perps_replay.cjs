const assert = require('node:assert/strict');
const test = require('node:test');
const { replay, costs } = require('./perps_replay.cjs');
const plans = require('../data/perps-plans.json');
const results = require('../data/perps-results.json');

const plan = (id) => plans.find((entry) => entry.id === id);
const trade = (net, adverse = Math.max(0, -net), fill = 0) => {
  const outcome = { net, adverse, fill, exit: fill, plannedLoss: 25, price: 10_000 };
  return [outcome, outcome];
};

test('hard daily rules evaluate open equity and Tradeify pauses only for that day', () => {
  const days = [[trade(30, 76), trade(100, 0, 60_000)], [trade(1)]];
  assert.equal(replay(days, plan('mfp')).status, 'evaluation breach');
  const soft = replay(days, plan('tradeify'));
  assert.equal(soft.trades, 2);
  assert.equal(soft.status, 'evaluation open');
});

test('Propr uses the new starting balance for each daily allowance', () => {
  const days = [[trade(-30)], [trade(1, 74.5)]];
  assert.equal(replay(days, plan('propr')).status, 'evaluation breach');
});

test('Vest permits equity at its static limit and fails below it', () => {
  assert.equal(replay([[trade(-150)]], plan('vest')).status, 'evaluation open');
  assert.equal(replay([[trade(-150.01)]], plan('vest')).status, 'evaluation breach');
});

test('payout math counts only settled trader cash and deducts the purchase fee once', () => {
  const days = [[trade(260)], [trade(80)], []];
  assert.deepEqual(replay(days.slice(0, 2), plan('propr')), {
    status: 'funded open', passed: true, cash: 0, net: -49, trades: 2,
  });
  assert.deepEqual(replay(days, plan('propr')), {
    status: 'funded open', passed: true, cash: 128, net: 79, trades: 2,
  });
});

test('fee repricing replaces the embedded fee instead of adding it twice', () => {
  const tapeTrade = { price: 20_000, net: 20, adverse: 5, fill: 0, exit: 3_600_000 };
  const base = costs(plan('vest'), tapeTrade, { slip: 0, funding: 0 });
  assert.equal(base.net, 20);
  assert.equal(costs(plan('propr'), tapeTrade, { slip: 0, funding: 0 }).net, 20.6);
  assert.equal(costs(plan('vest'), tapeTrade, { slip: 2, funding: .05 }).net, 17.9);
});

test('published summaries cover all plans and preserve accounting identities', () => {
  assert.deepEqual(results.rows.map(({ id }) => id), plans.map(({ id }) => id));
  for (const { id, base, stress, holdout } of results.rows) {
    for (const sample of [base, stress]) {
      assert.ok(Math.abs(sample.ev - (sample.cash - plan(id).fee)) < .011);
      assert.ok(sample.payout <= sample.pass && sample.profit <= sample.payout);
      assert.ok(sample.p10 <= sample.p90 && Math.abs(sample.breach + sample.active - 1) < .0001);
    }
    assert.ok(Math.abs(holdout.net - (holdout.cash - plan(id).fee)) < .011);
  }
});
