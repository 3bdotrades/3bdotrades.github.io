const assert = require('node:assert/strict');
const test = require('node:test');
const { liveTrade, replay, rules, walk, withinConsistency } = require('./perps_system.cjs');
const { catalog, paths, policies } = require('./perps_optimize.cjs');

const policy = { risk: [.01, .01], entries: 3, guard: 0, reserve: 0 };
const session = (...trades) => trades.map(([net, worst = Math.max(0, -net), best = Math.max(0, net)], i) => {
  const outcome = {
    net, adverse: worst, peakGain: best, marks: [[best, worst, 0]],
    fill: i * 60_000, exit: i * 60_000, price: 10, loss: 25, drag: 0,
  };
  return [outcome, outcome];
});
const offer = (overrides = {}) => ({
  firmId: 'test', capital: 10_000, staticLoss: .05, phases: [.1], dailyLoss: 0,
  dailyMode: 'none', leverage: 40, payoutGross: 0, payoutMode: 'all', ...overrides,
});
const run = (view, plan) => replay(view, view.map((_, index) => index), rules(plan), policy);

test('one-minute bars that hit both brackets take the stop, including a gap through it', () => {
  const both = walk([[0, 600, 100, 150, 70, 119]], 0, 1, 25, 600);
  assert.equal(both.gross, -25.25);
  assert.equal(both.peakGain, 0);
  const gap = walk([[0, 600, 100, 102, 90, 99], [60_000, 601, 60, 65, 55, 59]], 0, 1, 25, 601);
  assert.equal(gap.gross, -40.5);
});

test('Tradeify pauses at the earlier daily floor unless the open gaps through both limits', () => {
  const account = { balance: 1, units: .001, floor: .95, dailyFloor: .97, dailyMode: 'soft', peak: 1, target: Infinity };
  const regular = { adverse: 80, peakGain: 0, net: -80, drag: 0, marks: [[0, 35, 0], [0, 80, 35]] };
  const gap = { ...regular, marks: [[0, 80, 80]] };
  assert.equal(liveTrade(regular, account).balance, .97);
  assert.equal(liveTrade(regular, account).failed, false);
  assert.equal(liveTrade(gap, account).failed, true);
});

test('an equity target can pass before the trade reverses, subject to same-bar loss precedence', () => {
  const testDays = [session([-20, 20, 200])];
  assert.equal(run(testDays, offer({ phases: [.05], targetBasis: 'equity' })).evaluationPassed, true);
  assert.equal(run(testDays, offer({ phases: [.05] })).evaluationPassed, false);
  assert.equal(run([session([-20, 150, 200])], offer({ phases: [.05], targetBasis: 'equity' })).status, 'evaluation breach');
});

test('multi-phase cumulative targets carry realized gains into the next evaluation stage', () => {
  const days = [session([150]), session([115])];
  assert.equal(run(days, offer({ phases: [.05, .10], carryPhaseBalance: true })).evaluationPassed, true);
  assert.equal(run(days, offer({ phases: [.05, .10] })).evaluationPassed, false);
});

test('intraday trailing plans honor the high-water floor even when the trade recovers', () => {
  const account = { balance: 1, units: .001, floor: .95, dailyFloor: -Infinity, dailyMode: 'none', peak: 1, loss: .05, trailing: 'intraday-capped', target: Infinity };
  const trade = { adverse: 30, peakGain: 40, net: 10, drag: 0, marks: [[40, 1, 0], [0, 30, 0]] };
  assert.equal(liveTrade(trade, account).failed, true);
});

test('one account pays only settled cash with the payout fraction and post-claim floor', () => {
  const plan = offer({ phases: [], payoutFraction: .5, payoutEligibilityPct: .001, raiseFloorAfterPayout: true });
  const days = [session([100]), session([-120])];
  assert.equal(run(days.slice(0, 1), plan).grossCash, 0);
  assert.ok(Math.abs(run(days, plan).grossCash - .02) < 1e-9);
  assert.equal(run(days, plan).status, 'funded breach');
});

test('best-day rules use total cycle profit including losing days', () => {
  assert.equal(withinConsistency(.02, .039, .5), false);
  assert.equal(withinConsistency(.02, .04, .5), true);
});

test('strategy grid and seeded five-session sampling are reproducible', () => {
  assert.equal(new Set(policies().map(({ id }) => id)).size, policies().length);
  const samples = paths(20, 30, 8, 19);
  assert.deepEqual(samples, paths(20, 30, 8, 19));
  assert.ok(samples.every(outcome => outcome.length === 30 && outcome.every(day => day >= 0 && day < 20)));
});

test('published optimization ranks every firm and excludes unavailable prices', () => {
  const base = require('../data/perps-plans.json');
  const allVariants = [
    ...require('../data/perps-variants-tradeify-e8.json'), ...require('../data/perps-variants-mfp-propr.json'),
    ...require('../data/perps-variants-vest.json'),
  ];
  const { included, disabled } = catalog(base, allVariants);
  const { rows, model, excluded } = require('../data/perps-optimized.json');
  assert.equal(model.variants, included.length);
  assert.equal(excluded.length, disabled.length);
  assert.equal(new Set(rows.map(({ id }) => id)).size, base.length);
  for (const [i, row] of rows.entries()) {
    if (i) assert.ok(row.base.ev <= rows[i - 1].base.ev);
    assert.equal(row.plan.id, row.variants[0].id);
    assert.ok(Math.abs(row.base.ev - (row.base.cash - row.plan.fee)) < .011);
    assert.ok(Math.abs(row.holdout.net - (row.holdout.cash - row.plan.fee)) < .011);
    assert.ok(row.base.pass === null || row.base.pass >= row.base.payout);
  }
});
