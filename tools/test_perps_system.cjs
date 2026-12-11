const assert = require('node:assert/strict');
const test = require('node:test');
const { liveTrade, replay, rules, walk, withinConsistency } = require('./perps_system.cjs');
const { catalog, customOffers, paths, policies, priceOffers } = require('./perps_optimize.cjs');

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

test('native prices preserve the signal bracket and reject an entry past its stop', () => {
  const geometry = { ref: 100, stop: 10, target: 30 };
  const bars = [[0, 600, 105, 131, 100, 123]];
  const anchored = walk(bars, 0, 1, null, 600, geometry, true);
  assert.equal(anchored.stopDistance, 15.25);
  assert.equal(anchored.gross, 24.75);
  const distances = walk(bars, 0, 1, null, 600, geometry);
  assert.equal(distances.stopDistance, 10);
  assert.equal(distances.gross, 17.5);
  assert.equal(walk([[0, 600, 89, 92, 88, 90]], 0, 1, null, 600, geometry, true), null);
});

test('adaptive bracket uses the recovery target after a realized loss in either phase', () => {
  const opening = session([-25])[0];
  const [regular, recovery] = [session([25])[0][0], session([160])[0][0]];
  const tape = [[opening], [[regular, regular, recovery]]];
  const result = replay(tape, [0, 1], rules(offer({ phases: [.05] })), { ...policy, geometry: 'adaptive' });
  assert.equal(result.evaluationPassed, true);
});

test('discount computation keeps add-ons and eligibility plan-specific', () => {
  const priced = priceOffers([
    { id: 'tradeify-50k-3-none-standard', firmId: 'tradeify', fee: 644 },
    { id: 'tradeify-50k-3-none-reduced', firmId: 'tradeify', fee: 708.4 },
    { id: 'mfp-elite-50000-dll3-80-standard', firmId: 'mfp', fee: 545 },
    { id: 'mfp-elite-50000-dll3-90-standard', firmId: 'mfp', fee: 654 },
    { id: 'mfp-elite-50000-dll3-90-reduced', firmId: 'mfp', fee: 708.5 },
    { id: 'propr-classic-2step-100000', firmId: 'propr', fee: 749 },
  ]);
  assert.equal(priced[1].fee, 483);
  assert.equal(priced[4].fee, 566.6);
  assert.equal(priced[4].promotion.firstTwoFee, 530.8);
  assert.equal(priced[5].fee, 749);
});

test('an eligible MFP extension activates before an order and charges only once', () => {
  const days = [session([-112.5], [-22.5], [2.5])];
  assert.equal(run(days, offer()).status, 'evaluation breach');
  const extended = run(days, offer({ extension: { daily: 0, max: 100 } }));
  assert.equal(extended.status, 'evaluation open');
  assert.equal(extended.trades, 3);
  assert.equal(extended.extraCost, .01);
  assert.equal(run([session([2.5])], offer({ extension: { daily: 0, max: 100 } })).extraCost, 0);
});

test('custom prices and unquoted configurations stay distinct', () => {
  const base = require('../data/perps-plans.json');
  const variants = [
    ...require('../data/perps-variants-tradeify-e8.json'), ...require('../data/perps-variants-mfp-propr.json'),
    ...require('../data/perps-variants-vest.json'),
  ];
  const matrix = require('../data/perps-e8-custom-prices.json');
  const expanded = catalog(base, customOffers(variants, matrix)).included;
  const repriced = priceOffers(expanded);
  const one = repriced.find(({ id }) => id === 'e8-one-500k-14-100');
  assert.equal(one.staticLoss, .14);
  assert.equal(one.target, .21);
  assert.equal(one.dailyLoss, .092);
  assert.equal(one.fee, 2230);
  assert.equal(one.listFee, 4460);
  assert.equal(repriced.find(({ id }) => id === 'e8-one-500k-10-90').quoteOnly, true);
  assert.equal(repriced.filter(({ extension }) => extension).length, 32);
});

test('published geometry uses both funded streams and deducts the quoted fee from EV', () => {
  const { model, rows } = require('../data/perps-funded-geometry.json');
  assert.equal(model.fundedGeometry, true);
  assert.ok(model.forwardG1 > 0 && model.forwardV2 > 0);
  assert.equal(rows.length, 5);
  for (const { policy, plan, base, listEv, comparisons } of rows) {
    assert.equal(policy.engine, 'Both');
    assert.ok(['levels', 'distances', 'adaptive', 'multiples'].includes(policy.geometry));
    assert.ok(plan.fee <= plan.listFee);
    assert.ok(Math.abs(listEv - (base.cash - (base.extraFee ?? 0) - plan.listFee)) < .016);
    assert.ok(comparisons.some(({ label }) => label === 'G1 funded signals alone'));
    assert.ok(comparisons.some(({ label }) => label === 'V2 funded signals alone'));
  }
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
