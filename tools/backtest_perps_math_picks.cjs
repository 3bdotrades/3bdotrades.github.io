const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { accountEV } = require('../perps-program-math.js');
const { BASE, STRESS, markets, replay, rules, sessionCalendar, tradeView } = require('./perps_system.cjs');
const { catalog, customOffers, fit, fullMetrics, paths, policies, priceOffers } = require('./perps_optimize.cjs');

const TRAIN_UNTIL = '2026-10-01';
const FORWARD_FROM = '2026-11-11';
const FIRST_CASH = 250;
const TRIALS = 6000;
const SEED = 20261211;
const DATA = path.join(__dirname, '../data');
const read = (name) => require(path.join(DATA, name));
const money = (value) => Number(value.toFixed(2));
const probability = (value) => Number(value.toFixed(5));

const PICKS = [
  ['tradeify', 'tradeify-5k-3-cons-standard', { evalInactivity: 7, fundedInactivity: 7 }],
  ['mfp', 'mfp-select-10000-80-standard', { evalInactivity: 30, fundedInactivity: 7 }],
  ['e8', 'e8-pro-10k-10-80', { profitCapAtClose: true }],
  ['propr', 'propr-classic-5000'],
  ['vest', 'vest-instant-500'],
];

function frozenPicks() {
  const variants = ['tradeify-e8', 'mfp-propr', 'vest'].flatMap((file) => read(`perps-variants-${file}.json`));
  const custom = customOffers(variants, read('perps-e8-custom-prices.json'));
  const { included } = catalog(read('perps-plans.json'), custom);
  const raw = new Map(priceOffers(included).map((plan) => [plan.id, plan]));
  const { asOf, firms } = read('perps-programs.json');
  return PICKS.map(([firmId, id, overrides]) => {
    const plan = raw.get(id);
    const { name, programs } = firms.find((firm) => firm.id === firmId);
    const published = programs.find((program) => program.id === id);
    const math = accountEV(published, FIRST_CASH, 'eligible');
    assert.ok(plan && math.ev !== null, `Missing fixed math pick ${id}`);
    return { plan: { ...plan, ...overrides, fee: math.fee }, name, id, math, priceDate: asOf };
  });
}

function forwardMatched(matched, multiples = []) {
  const trim = (sessions) => sessions.filter(({ date }) => date >= FORWARD_FROM);
  const venue = trim(matched.vest);
  const cme = trim(matched.cme);
  const identities = (sessions) => sessions.map(({ date, signals }) => [
    date, signals.map(([engine, side, stamp, source]) => [engine, side, stamp, source].join(':')).sort(),
  ]);
  assert.deepEqual(identities(venue), identities(cme), 'The Vest venue check needs identical alert intents');
  return { venue: markets(venue, [], multiples), cme: markets(cme, [], multiples) };
}

function actualMetrics(result, plan) {
  const scale = plan.capital * plan.split;
  return {
    pass: plan.phases?.length === 0 ? null : result.evaluationPassed,
    fundedStarted: result.fundedStarted, evalTrades: result.evalTrades, fundedTrades: result.fundedTrades,
    cash: money(result.grossCash * scale), firstCash: money(result.firstCash * scale), pending: money(result.pending * scale),
    net: money(result.grossCash * scale - plan.fee - result.extraCost * plan.capital), status: result.status,
    softPauses: result.softPauses,
  };
}

function sampleMetrics(outcomes, plan) {
  const mean = (fn) => outcomes.reduce((sum, result) => sum + Number(fn(result)), 0) / outcomes.length;
  return {
    ...fullMetrics(outcomes, plan),
    fundedStarted: probability(mean((result) => result.fundedStarted)),
    evalTrades: money(mean((result) => result.evalTrades)),
    fundedTrades: money(mean((result) => result.fundedTrades)),
    firstCashAtLeast250: probability(mean(({ firstCash }) => firstCash * plan.capital * plan.split + 1e-7 >= FIRST_CASH)),
    inactivityBreach: probability(mean(({ status }) => status.includes('inactivity'))),
  };
}

function evaluate(days, plan, policy, samples, withStress = false) {
  const planRules = rules(plan);
  const view = tradeView(days, policy, plan, BASE);
  const indices = days.map((_, index) => index);
  const dates = sessionCalendar(days);
  const trials = (execution) => samples.map((sample) => replay(execution, sample, planRules, policy, dates));
  return {
    actual: actualMetrics(replay(view, indices, planRules, policy, dates), plan),
    sampled: sampleMetrics(trials(view), plan),
    stress: withStress ? sampleMetrics(trials(tradeView(days, policy, plan, STRESS)), plan) : undefined,
  };
}

function generate(input) {
  const days = markets(input.sessions, []);
  const train = days.filter(({ date }) => date < TRAIN_UNTIL);
  const selection = days.filter(({ date }) => date >= TRAIN_UNTIL && date < FORWARD_FROM);
  const forward = days.filter(({ date }) => date >= FORWARD_FROM);
  assert.ok(input.fundedGeometry && forward.length >= 15, 'Missing funded forward tape');
  assert.ok(forward.every((day) => day.signals.every(({ source }) => source === 'live')), 'Non-live alert in forward tape');
  const samples = paths(forward.length, forward.length, TRIALS, SEED);
  const picks = frozenPicks();
  const matched = input.matched?.vest && input.matched?.cme ? forwardMatched(input.matched) : null;
  const rows = ['G1', 'V2'].flatMap((engine) => {
    const geometry = engine === 'G1' ? 'levels' : 'adaptive';
    const candidates = policies(true, true, engine).filter((policy) => policy.geometry === geometry);
    return fit(picks.map(({ plan }) => plan), candidates, train, selection, forward.length, true)
      .map(({ plan, policy, selection: calibrated }, index) => {
        const { name, math, priceDate } = picks[index];
        const funded = { ...plan, phases: [], fee: 0 };
        const row = {
          firmId: plan.firmId, name, id: plan.id, program: plan.plan, fee: plan.fee, code: math.code, priceDate, mathEv: math.ev,
          engine, policy, calibratedEv: calibrated.ev,
          constraints: {
            capital: plan.capital,
            evalTarget: plan.phases?.length === 0 ? null : plan.target,
            daily: plan.dailyLoss, dailyMode: plan.dailyMode, static: plan.staticLoss,
            reset: plan.resetLabel,
            minGross: plan.payoutGross, payoutFraction: plan.payoutFraction ?? 1, split: plan.split,
            dailyProfitCap: plan.dailyProfitCap, payoutEligibility: plan.payoutEligibilityPct,
          },
          lifecycle: evaluate(forward, plan, policy, samples, true),
          firstTarget: evaluate(forward, { ...plan, firstPayoutCash: FIRST_CASH }, policy, samples),
          fundedOnly: evaluate(forward, funded, policy, samples),
        };
        if (plan.firmId === 'e8') {
          row.olderEvalCap = evaluate(forward, { ...plan, dailyProfitCapStage: 'all' }, policy, samples);
        }
        if (plan.firmId === 'vest' && matched && matched.venue.length >= 5) {
          const { venue, cme } = matched;
          const matchedPaths = paths(venue.length, venue.length, TRIALS, SEED);
          row.matched = {
            days: venue.length, start: venue[0].date, end: venue.at(-1).date,
            venue: evaluate(venue, plan, policy, matchedPaths), cme: evaluate(cme, plan, policy, matchedPaths),
          };
        }
        return row;
      });
  });
  return {
    model: {
      firstCash: FIRST_CASH, trials: TRIALS, forwardStart: forward[0].date, forwardEnd: forward.at(-1).date, days: forward.length,
      recordedAlerts: Object.fromEntries(['G1', 'V2'].map((engine) => [engine, forward.reduce((sum, day) =>
        sum + day.signals.filter((signal) => signal.engine === engine).length, 0)])),
      trainStart: train[0].date, trainEnd: train.at(-1).date, selectionStart: selection[0].date, selectionEnd: selection.at(-1).date,
    },
    rows,
  };
}

if (require.main === module) {
  const [input, output = path.join(DATA, 'perps-math-pick-backtest.json')] = process.argv.slice(2);
  assert.ok(input, 'Usage: node tools/backtest_perps_math_picks.cjs private-funded-replay-input.json [output.json]');
  const data = generate(JSON.parse(fs.readFileSync(input, 'utf8')));
  fs.writeFileSync(output, `${JSON.stringify(data, null, 2)}\n`);
}

module.exports = { generate, frozenPicks, forwardMatched, actualMetrics, sampleMetrics };
