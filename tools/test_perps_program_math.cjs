const assert = require('node:assert/strict');
const test = require('node:test');
const { accountEV } = require('../perps-program-math.js');

const offer = (overrides = {}) => ({
  capital: 10_000, fee: 40, listFee: 50, split: .8, phases: [.10], staticLoss: .05,
  dailyMode: 'none', payoutGross: 50, ...overrides,
});
const near = (actual, expected) => assert.ok(Math.abs(actual - expected) < 1e-9, `${actual} ≠ ${expected}`);

test('first cash EV uses the fixed cash goal after the split and pre-fee passage probabilities', () => {
  const result = accountEV(offer(), 400);
  near(result.requiredProfit, 500);
  near(result.passProbability, 1 / 3);
  near(result.fundedProbability, 1 / 2);
  near(result.paidProbability, 1 / 6);
  near(result.breakEven, .10);
  near(result.ev, 400 / 6 - 40);
  assert.equal(result.cash, 400);
});

test('instant accounts bypass evaluation and a capped trail locks at starting balance', () => {
  const result = accountEV(offer({ phases: [], trailing: 'closed' }), 800);
  assert.equal(result.passProbability, 1);
  assert.equal(result.evalDays, 0);
  near(result.fundedProbability, Math.exp(-1) / 2);
});

test('reset phases multiply while cumulative checkpoints share their loss floor', () => {
  const plan = offer({ phases: [.04, .07, .10], minEvalDays: 2 });
  const reset = accountEV(plan, 400);
  const cumulative = accountEV({ ...plan, carryPhaseBalance: true }, 400);
  near(reset.passProbability, 5 / 9 * 5 / 12 * 5 / 15);
  near(cumulative.passProbability, 1 / 3);
  assert.equal(cumulative.evalDays, 6);
});

test('the half-profit rule, daily profit cap, payout eligibility and consistency remain distinct', () => {
  const plan = offer({
    payoutFraction: .5, payoutEligibilityPct: .01, dailyProfitCap: .02, fundedConsistency: .40, payoutWaitDays: 1,
  });
  const result = accountEV(plan, 560);
  assert.equal(result.requiredProfit, 1_400);
  assert.equal(result.evalDays, 5);
  assert.equal(result.fundedDays, 7);
  assert.equal(result.approvalDays, 1);
  assert.equal(result.minimumCash, 40);
  const fundedOnly = accountEV({ ...plan, dailyProfitCapStage: 'funded' }, 560);
  assert.equal(fundedOnly.evalDays, 1);
});

test('cash goals outside exact payout bounds are ineligible instead of changing the reward', () => {
  const plan = offer({ payoutGross: 125, payoutMaxGross: 2_000 });
  const below = accountEV(plan, 90);
  assert.equal(below.ev, null);
  assert.equal(below.minimumCash, 100);
  assert.equal(accountEV(plan, 100).requiredProfit, 125);
  const above = accountEV(plan, 1_600.01);
  assert.equal(above.ev, null);
  assert.equal(above.maximumCash, 1_600);
  assert.notEqual(accountEV(offer({ payoutGross: 111.12, split: .9 }), 100).ev, null);
});

test('checkout cases update applicable drawdown rules and the hard-limit sensitivity excludes soft pauses', () => {
  const plan = offer({
    promotion: { code: 'PROMO', firstTwoFee: 35 }, firstOrder: { code: 'FIRST', fee: 37 }, standardStaticLoss: .04,
    dailyLoss: .02, fundedDailyLoss: .015, dailyMode: 'hard',
  });
  assert.equal(accountEV(plan, 400).fee, 35);
  assert.equal(accountEV(plan, 400, 'repeat').fee, 40);
  assert.equal(accountEV(plan, 400, 'list').fee, 50);
  assert.equal(accountEV(plan, 400, 'list').fundedLossRoom, 400);
  const stress = accountEV(plan, 400, 'eligible', 'daily');
  assert.equal(stress.evalLossRoom, 200);
  assert.equal(stress.fundedLossRoom, 150);
  assert.equal(accountEV({ ...plan, dailyMode: 'soft' }, 400, 'eligible', 'daily').evalLossRoom, 500);
});

test('a fixed daily floor hands off to the original capped trail', () => {
  const result = accountEV(offer({
    trailing: 'closed', dailyMode: 'hard', dailyLoss: .02,
  }), 200, 'eligible', 'daily');
  near(result.passProbability, .4 * Math.exp(-.4) * .5);
  near(result.fundedProbability, 200 / 450);
});
