const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { BASE, STRESS, markets, phaseTradeView, replay, rules, sessionCalendar, tradeView } = require('./perps_system.cjs');
const { paths } = require('./perps_optimize.cjs');
const { actualMetrics, sampleMetrics, frozenPicks, forwardMatched } = require('./backtest_perps_math_picks.cjs');

const TRAIN_UNTIL = '2026-10-01';
const FORWARD_FROM = '2026-11-11';
const FIRST_CASH = 250;
const ENGINES = ['G1', 'V2'];
const MULTIPLES = [1.25, 1.5, 2, 2.5, 3, 4, 5, 6];
const RISKS = [.0025, .005, .0075, .01, .0125, .015, .02, .025];
const WINDOWS = [
  [[180, 480], '03:00–08:00'], [[480, 660], '08:00–11:00'],
  [[570, 690], '09:30–11:30'], [[480, 870], '08:00–14:30'],
];
const GUARDS = [{ guard: 0 }, { guard: .65, minRiskFraction: 0 }, { guard: .65, dailyPause: true }];
const HORIZON = 20;
const EARLY = 10;
const ORDERED = 15;
const TRIALS = 6000;
const TRAIN_TRIALS = 72;
const CALIBRATION_TRIALS = 384;
const SHORTLIST = 12;
const JOINT_SHORTLIST = 8;
const FORWARD_SEED = 20261211;
const DATA = path.join(__dirname, '../data');

function stageCandidates(engine, plan, funded) {
  const brackets = [
    { geometry: 'levels' }, { geometry: 'distances' },
    ...MULTIPLES.map((multiples) => ({ geometry: 'multiples', multiples })),
  ];
  if (engine === 'V2') brackets.push({ geometry: 'adaptive' });
  const reserves = funded && plan.payoutMode === 'partial' ? [0, .01, .02] : [0];
  const candidates = [];
  for (const [window, windowLabel] of WINDOWS) {
    for (const bracket of brackets) {
      for (const risk of RISKS) {
        for (const entries of [1, 2, 3]) {
          for (const control of GUARDS) {
            for (const reserve of reserves) {
              candidates.push({ engine, window, windowLabel, ...bracket, risk, entries, ...control, reserve });
            }
          }
        }
      }
    }
  }
  return candidates;
}

function partition(days, count, seed) {
  return {
    days, calendar: sessionCalendar(days), cache: new Map(),
    samples: paths(days.length, HORIZON, count, seed),
  };
}

function stageMetrics(fold, plan, policy, funded, samples = fold.samples) {
  const phases = funded ? [] : plan.phases;
  const ruleset = rules({ ...plan, phases });
  const setup = { evaluation: funded ? null : policy, funded: policy };
  const view = phaseTradeView(fold.days, setup, plan, BASE, fold.cache);
  if (!funded) view.funded = fold.days.map(() => []);
  let passed = 0;
  let remaining = 0;
  let breaches = 0;
  let paid = 0;
  let cash = 0;
  let earlyCash = 0;
  const scale = plan.capital * plan.split;
  for (const sequence of samples) {
    const result = replay(view, sequence, ruleset, setup, fold.calendar);
    if (funded) {
      cash += result.grossCash * scale;
      paid += Number(result.grossCash > 0);
      earlyCash += replay(view, sequence.slice(0, EARLY), ruleset, setup, fold.calendar).grossCash * scale;
    } else {
      passed += Number(result.evaluationPassed);
      if (result.evaluationPassedOn !== null) remaining += Math.max(0, sequence.length - result.evaluationPassedOn - 1);
      breaches += Number(result.status.startsWith('evaluation') && result.status.endsWith('breach'));
    }
  }
  return {
    policy, passed: passed / samples.length, remaining: remaining / samples.length,
    breach: breaches / samples.length, cash: cash / samples.length, earlyCash: earlyCash / samples.length, paid: paid / samples.length,
  };
}

function screenStage(fold, plan, engine, funded) {
  const candidates = stageCandidates(engine, plan, funded);
  const scored = candidates.map((policy) => stageMetrics(fold, plan, policy, funded));
  const cashScore = (row) => .6 * row.cash + .4 * row.earlyCash;
  const order = funded
    ? (a, b) => cashScore(b) - cashScore(a) || b.paid - a.paid
    : (a, b) => b.remaining - a.remaining || b.passed - a.passed || a.breach - b.breach;
  scored.sort((a, b) => order(a, b) || a.policy.risk - b.policy.risk || a.policy.entries - b.policy.entries);
  const bestByBracket = new Map();
  for (const item of scored) {
    const { geometry, multiples } = item.policy;
    const key = multiples ?? geometry;
    if (!bestByBracket.has(key)) bestByBracket.set(key, item);
  }
  const selected = [...new Set([...scored.slice(0, 4), ...bestByBracket.values(), ...scored])].slice(0, SHORTLIST);
  return { count: candidates.length, selected };
}

function scorePair(fold, plan, setup) {
  const view = phaseTradeView(fold.days, setup, plan, BASE, fold.cache);
  const ruleset = rules(plan);
  const scale = plan.capital * plan.split;
  let cash = 0;
  let paid = 0;
  let remaining = 0;
  for (const indices of fold.samples) {
    const result = replay(view, indices, ruleset, setup, fold.calendar);
    cash += result.grossCash * scale;
    paid += Number(result.grossCash > 0);
    if (result.evaluationPassedOn !== null) remaining += Math.max(0, indices.length - result.evaluationPassedOn - 1);
  }
  return { setup, ev: cash / fold.samples.length - plan.fee, paid, remaining };
}

const comparePair = (a, b) => b.ev - a.ev || b.paid - a.paid || b.remaining - a.remaining;

function freezeMatchup(train, calibration, plan, evalFinalists, fundedFinalists) {
  const setups = evalFinalists.flatMap((evaluation) => fundedFinalists.map((funded) => ({ evaluation, funded })));
  const trained = setups.map((setup) => scorePair(train, plan, setup)).sort(comparePair).slice(0, JOINT_SHORTLIST);
  return trained.map(({ setup }) => scorePair(calibration, plan, setup)).sort(comparePair)[0];
}

function replayReport(fold, plan, setup, buildView, extended = false) {
  const view = buildView(BASE);
  const ruleset = rules(plan);
  const actual = fold.days.map((_, index) => index);
  const run = (map, indices, dates = fold.calendar) => replay(map, indices, ruleset, setup, dates);
  const sampled = (map) => sampleMetrics(fold.samples.map((sequence) => run(map, sequence)), plan);
  const report = { sampled: sampled(view), actual: actualMetrics(run(view, actual), plan) };
  if (extended) {
    report.stress = sampled(buildView(STRESS));
    const windows = fold.days.slice(ORDERED - 1).map((_, start) => {
      const indices = actual.slice(start, start + ORDERED);
      return run(view, indices, fold.calendar.slice(start, start + ORDERED));
    });
    report.ordered = sampleMetrics(windows, plan);
  }
  return report;
}

function reportPhasePair(fold, plan, setup, extended) {
  return replayReport(fold, plan, setup, (scenario) => phaseTradeView(fold.days, setup, plan, scenario, fold.cache), extended);
}

function reportMatchup(fold, plan, { setup, ev }, matched) {
  const { evaluation, funded } = setup;
  const output = {
    evaluation, funded, calibratedEv: Number(ev.toFixed(2)),
    forward: reportPhasePair(fold, plan, setup, true),
    firstTarget: reportPhasePair(fold, { ...plan, firstPayoutCash: FIRST_CASH }, setup),
    fundedOnly: reportPhasePair(fold, { ...plan, phases: [], fee: 0 }, { evaluation: null, funded }),
  };
  if (matched) {
    output.matched = {
      venue: reportPhasePair(matched.venue, plan, setup), cme: reportPhasePair(matched.cme, plan, setup),
    };
  }
  return output;
}

function optimize(input) {
  const days = markets(input.sessions, [], MULTIPLES);
  const train = partition(days.filter(({ date }) => date < TRAIN_UNTIL), TRAIN_TRIALS, 20261201);
  const calibration = partition(days.filter(({ date }) => date >= TRAIN_UNTIL && date < FORWARD_FROM), CALIBRATION_TRIALS, 20261202);
  const forward = partition(days.filter(({ date }) => date >= FORWARD_FROM), TRIALS, FORWARD_SEED);
  assert.ok(input.fundedGeometry && forward.days.length >= HORIZON, 'Incomplete forward funded tape');
  assert.ok(forward.days.every(({ signals }) => signals.every(({ source }) => source === 'live')), 'Non-live alert in holdout');
  const prior = require(path.join(DATA, 'perps-math-pick-backtest.json'));
  const tape = input.matched?.vest && input.matched?.cme ? forwardMatched(input.matched, MULTIPLES) : null;
  let matched;
  if (tape?.venue.length >= 5) {
    const samples = paths(tape.venue.length, tape.venue.length, TRIALS, FORWARD_SEED);
    const fold = (days) => ({ days, samples, calendar: sessionCalendar(days), cache: new Map() });
    matched = { venue: fold(tape.venue), cme: fold(tape.cme) };
  }
  let standaloneCandidates = 0;
  let pairedCandidates = 0;
  const rows = frozenPicks().map(({ plan: original, name, id, math }) => {
    const plan = { ...original, phases: original.phases ?? [original.target] };
    const instant = plan.phases.length === 0;
    const scans = Object.fromEntries(ENGINES.map((engine) => [engine, {
      evaluation: instant ? null : screenStage(train, plan, engine, false),
      funded: screenStage(train, plan, engine, true),
    }]));
    const stageRows = (phase, funded) => ENGINES.flatMap((engine) => {
      const screen = scans[engine][phase];
      if (!screen) return [];
      standaloneCandidates += screen.count;
      const shortlist = screen.selected.map(({ policy }) => stageMetrics(calibration, plan, policy, funded));
      const [row] = shortlist.slice().sort((a, b) => funded
        ? b.cash - a.cash || b.earlyCash - a.earlyCash
        : b.passed - a.passed || b.remaining - a.remaining);
      return [{ policy: row.policy, calibratedPass: row.passed, calibratedCash: row.cash }];
    });
    const standalone = { evaluation: stageRows('evaluation', false), funded: stageRows('funded', true) };
    const frozen = (instant ? [null] : ENGINES).flatMap((evaluationEngine) => ENGINES.map((fundedEngine) => {
      const evaluation = evaluationEngine ? scans[evaluationEngine].evaluation.selected.map(({ policy }) => policy) : [null];
      const funded = scans[fundedEngine].funded.selected.map(({ policy }) => policy);
      pairedCandidates += evaluation.length * funded.length;
      return freezeMatchup(train, calibration, plan, evaluation, funded);
    })).sort(comparePair);
    const matchups = frozen.map((row) => reportMatchup(forward, plan, row, plan.firmId === 'vest' ? matched : undefined));
    const native = prior.rows.filter((row) => row.id === id).map(({ engine, policy }) => ({
      engine, forward: replayReport(forward, plan, policy, (scenario) => tradeView(forward.days, policy, plan, scenario, forward.cache)),
    }));
    return { firmId: plan.firmId, id, name, program: plan.plan, fee: plan.fee, code: math.code, chosen: matchups[0], matchups, standalone, native };
  });
  return {
    model: {
      days: forward.days.length, forwardStart: forward.days[0].date, forwardEnd: forward.days.at(-1).date,
      trainStart: train.days[0].date, trainEnd: train.days.at(-1).date,
      selectionStart: calibration.days[0].date, selectionEnd: calibration.days.at(-1).date,
      trials: TRIALS, horizon: HORIZON, orderedHorizon: ORDERED, standaloneCandidates, pairedCandidates,
      shortlistPerEngine: SHORTLIST, firstCash: FIRST_CASH, matchedDays: tape?.venue.length ?? 0,
      recordedAlerts: Object.fromEntries(ENGINES.map((engine) => [engine, forward.days.reduce((sum, day) =>
        sum + day.signals.filter((signal) => signal.engine === engine).length, 0)])),
    },
    rows,
  };
}

if (require.main === module) {
  const [input, output = path.join(DATA, 'perps-phase-optimization.json')] = process.argv.slice(2);
  assert.ok(input, 'Usage: node tools/optimize_perps_phases.cjs private-funded-replay-input.json [output.json]');
  const data = optimize(JSON.parse(fs.readFileSync(input, 'utf8')));
  fs.writeFileSync(output, `${JSON.stringify(data, null, 2)}\n`);
}

module.exports = { optimize };
