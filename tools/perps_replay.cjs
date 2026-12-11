const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const MINUTE = 60_000;
const CAPITAL = 5000;
const HOLDOUT = '2026-11-02';
const SETTINGS = {
  horizon: 60, trials: 12000, blockSize: 5, riskPct: .01,
  stop: 25, evalTarget: 38.25, fundedTarget: 57,
  baseSlip: .25, stressSlip: 2, stressFundingBps: .05,
  maxEntries: 3, entryWindow: '08:00–11:00 New York time', cashBuffer: .02,
};
const BASE = { slip: 0, funding: 0 };
const STRESS = { slip: SETTINGS.stressSlip, funding: SETTINGS.stressFundingBps };
const NY = new Intl.DateTimeFormat('en-CA', {
  timeZone: 'America/New_York', year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
});
const localTimes = new Map();

function nyTime(nanos) {
  const stamp = Math.round(nanos / 1e6);
  if (!localTimes.has(stamp)) {
    const parts = Object.fromEntries(NY.formatToParts(stamp).map(({ type, value }) => [type, value]));
    localTimes.set(stamp, { stamp, day: `${parts.year}-${parts.month}-${parts.day}`, minute: 60 * parts.hour + +parts.minute });
  }
  return localTimes.get(stamp);
}

function entryTape(tape) {
  assert.ok(Array.isArray(tape.sessions) && tape.sessions.length > 0, 'Empty replay tape');
  return tape.sessions.map(({ date, signals }, index) => {
    if (index) assert.ok(date > tape.sessions[index - 1].date, 'Unsorted or duplicate session');
    const entries = signals.map(([engine, evalTrade, fundedTrade]) => {
      assert.ok(engine === 'G1' || engine === 'V2', 'Unexpected strategy');
      assert.equal(evalTrade[0], fundedTrade[0], 'Evaluation and funded entries must align');
      return [evalTrade, fundedTrade];
    }).filter(([trade]) => {
      const entry = nyTime(trade[0]);
      return entry.day === date && entry.minute >= 8 * 60 && entry.minute < 11 * 60;
    }).map((pair) => pair.map(([fillTime, exitTime, , , adverse, laterAdverse, net, , price]) => {
      const fill = nyTime(fillTime);
      const exit = nyTime(exitTime);
      assert.ok(exit.stamp >= fill.stamp && exit.day === date && exit.minute <= 15 * 60 + 30, `Cross-session trade on ${date}`);
      assert.ok([adverse, laterAdverse, net, price].every(Number.isFinite) && price > 0, 'Invalid outcome');
      return { fill: fill.stamp, exit: exit.stamp, adverse: Math.max(adverse, laterAdverse), net, price };
    })).sort((a, b) => a[0].fill - b[0].fill);
    return { date, entries };
  });
}

function costs(plan, trade, scenario) {
  const hours = (trade.exit - trade.fill) / (60 * MINUTE);
  const fundingHours = plan.id === 'tradeify' ? Math.floor(hours) : hours;
  const fees = 2 * trade.price * plan.feeBps / 10_000;
  const funding = (plan.hourlyBps * fundingHours + scenario.funding * hours) * trade.price / 10_000;
  // The tape already includes 0.25 bps a side. Reprice at entry notional for both fills.
  const originalFees = 2 * trade.price * .25 / 10_000;
  const extra = fees - originalFees + funding + scenario.slip;
  return {
    plannedLoss: SETTINGS.stop + SETTINGS.baseSlip + fees + scenario.slip,
    net: trade.net - extra,
    adverse: Math.max(0, trade.adverse + extra, -trade.net + extra),
  };
}

function costedTape(days, plan, scenario) {
  return days.map(({ entries }) => entries.map((pair) => pair.map((trade) => ({ ...trade, ...costs(plan, trade, scenario) }))));
}

function replay(days, plan) {
  const floor = CAPITAL * (1 - plan.staticLoss);
  const target = CAPITAL * (1 + plan.target);
  const risk = CAPITAL * SETTINGS.riskPct;
  const reserve = plan.payoutMode === 'all' ? 0 : CAPITAL * SETTINGS.cashBuffer;
  const fundingWait = Math.max(1, plan.payoutWaitDays);
  let balance = CAPITAL;
  let cash = 0;
  let pending = 0;
  let claimDay = Infinity;
  let fundedDay = Infinity;
  let trades = 0;
  let status = 'evaluation open';

  for (let day = 0; day < days.length; day++) {
    const funded = day >= fundedDay;
    if (day === fundedDay) {
      balance = CAPITAL;
      status = 'funded open';
    }
    if (day === claimDay) {
      cash += pending * plan.split;
      balance -= pending;
      pending = 0;
    }
    if (pending) continue;

    // All entries and exits in this window are in one risk day for the selected plans.
    const dailyAllowance = (plan.id === 'propr' ? balance : CAPITAL) * plan.dailyLoss;
    const dailyFloor = plan.dailyMode === 'none' ? -Infinity : balance - dailyAllowance;
    let free = -Infinity;
    let entries = 0;
    for (const pair of days[day]) {
      if (entries === SETTINGS.maxEntries) break;
      const trade = pair[funded ? 1 : 0];
      if (trade.fill < free) continue;
      const notional = Math.min(Math.max(0, balance) * plan.leverage, CAPITAL * plan.leverage);
      const units = Math.min(risk / trade.plannedLoss, notional / trade.price);
      const worst = Math.min(balance - units * trade.adverse, balance + units * trade.net);
      entries++;
      trades++;
      free = trade.exit + MINUTE;

      const staticBreach = plan.id === 'vest' ? worst < floor : worst <= floor;
      if (staticBreach || (plan.dailyMode === 'hard' && worst <= dailyFloor)) {
        status = funded ? 'funded breach' : 'evaluation breach';
        break;
      }
      if (plan.dailyMode === 'soft' && worst <= dailyFloor) {
        balance = dailyFloor;
        break;
      }
      balance += units * trade.net;
      if (!funded && balance >= target) {
        fundedDay = day + 1;
        status = 'passed, awaiting funding';
        break;
      }
    }

    if (status.endsWith('breach')) break;
    if (funded && balance - CAPITAL - reserve >= Math.max(.01, plan.payoutGross)) {
      pending = balance - CAPITAL - reserve;
      claimDay = day + fundingWait;
    }
  }

  return { passed: fundedDay !== Infinity, cash, net: cash - plan.fee, trades, status };
}

function sampledPaths(count, horizon) {
  assert.ok(count >= SETTINGS.blockSize, 'Insufficient sessions for block sampling');
  let seed = 20261211;
  return Array.from({ length: SETTINGS.trials }, () => {
    const days = [];
    while (days.length < horizon) {
      // Resample intact contiguous sessions using the same indices for each firm and scenario.
      seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
      const start = seed % (count - SETTINGS.blockSize + 1);
      for (let i = 0; i < SETTINGS.blockSize && days.length < horizon; i++) days.push(start + i);
    }
    return days;
  });
}

const cents = (number) => Number(number.toFixed(2));
const probability = (number) => Number(number.toFixed(5));
const signalCount = (days) => days.reduce((sum, day) => sum + day.entries.length, 0);

function estimate(days, paths, plan, scenario) {
  const costed = costedTape(days, plan, scenario);
  const runs = paths.map((indices) => replay(indices.map((i) => costed[i]), plan));
  const mean = (f) => runs.reduce((sum, run) => sum + Number(f(run)), 0) / runs.length;
  const outcomes = runs.map((run) => run.net).sort((a, b) => a - b);
  return {
    ev: cents(mean((run) => run.net)), cash: cents(mean((run) => run.cash)),
    pass: probability(mean((run) => run.passed)), payout: probability(mean((run) => run.cash > 0)),
    breach: probability(mean((run) => run.status.endsWith('breach'))),
    active: probability(mean((run) => !run.status.endsWith('breach'))),
    profit: probability(mean((run) => run.net > 0)),
    p10: cents(outcomes[Math.floor(.10 * (outcomes.length - 1))]),
    p90: cents(outcomes[Math.floor(.90 * (outcomes.length - 1))]),
  };
}

function generate(asOf, plans, cme, vest, matchedCme) {
  assert.match(asOf, /^\d{4}-\d{2}-\d{2}$/);
  assert.deepEqual(plans.map(({ id }) => id), ['tradeify', 'mfp', 'e8', 'propr', 'vest']);
  const days = entryTape(cme);
  const training = days.filter(({ date }) => date < HOLDOUT);
  const holdout = days.filter(({ date }) => date >= HOLDOUT);
  assert.ok(training.length >= SETTINGS.horizon && holdout.length > 0, 'Missing test or training history');
  const paths = sampledPaths(training.length, SETTINGS.horizon);
  const rows = plans.map((plan) => {
    const check = replay(costedTape(holdout, plan, BASE), plan);
    const row = {
      id: plan.id,
      base: estimate(training, paths, plan, BASE),
      stress: estimate(training, paths, plan, STRESS),
      holdout: { ...check, cash: cents(check.cash), net: cents(check.net) },
    };
    if (plan.publishedStaticLoss) row.publishedFloor = estimate(training, paths, { ...plan, staticLoss: plan.publishedStaticLoss }, BASE);
    return row;
  });

  assert.deepEqual(vest.sessions.map(({ date, signals }) => [date, signals.map(([, trade]) => trade[0])]),
    matchedCme.sessions.map(({ date, signals }) => [date, signals.map(([, trade]) => trade[0])]), 'Vest control must match exact dates and entries');
  const vestDays = entryTape(vest);
  const control = entryTape(matchedCme);
  const vestHorizon = 15;
  const vestPaths = sampledPaths(vestDays.length, vestHorizon);
  const vestPlan = plans.find(({ id }) => id === 'vest');
  return {
    asOf,
    model: {
      ...SETTINGS,
      trainingStart: training[0].date, trainingEnd: training.at(-1).date,
      holdoutStart: holdout[0].date, holdoutEnd: holdout.at(-1).date,
      trainingDays: training.length, holdoutDays: holdout.length,
      trainingSignals: signalCount(training), holdoutSignals: signalCount(holdout),
    },
    rows,
    vest: {
      start: vestDays[0].date, end: vestDays.at(-1).date, days: vestDays.length,
      signals: signalCount(vestDays), horizon: vestHorizon,
      base: estimate(vestDays, vestPaths, vestPlan, BASE),
      proxy: estimate(control, vestPaths, vestPlan, BASE),
    },
  };
}

if (require.main === module) {
  const [asOf, cmePath, vestPath, matchedPath] = process.argv.slice(2);
  assert.ok(matchedPath, 'Usage: node tools/perps_replay.cjs YYYY-MM-DD cme.json vest.json matched-cme.json');
  const read = (file) => JSON.parse(fs.readFileSync(file, 'utf8'));
  const plans = read(path.join(__dirname, '../data/perps-plans.json'));
  const results = generate(asOf, plans, read(cmePath), read(vestPath), read(matchedPath));
  fs.writeFileSync(path.join(__dirname, '../data/perps-results.json'), `${JSON.stringify(results, null, 2)}\n`);
}

module.exports = { entryTape, costs, costedTape, replay, estimate, generate };
