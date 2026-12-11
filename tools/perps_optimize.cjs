const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { STOP, BASE, STRESS, markets, tradeView, rules, replay } = require('./perps_system.cjs');

const SELECTION_FROM = '2026-10-01';
const FORWARD_FROM = '2026-11-11';
const HORIZON = 30;
const BLOCK = 5;
const TRAIN_TRIALS = 72;
const SELECTION_TRIALS = 384;
const FORWARD_TRIALS = 6000;
const SHORTLIST = 8;
const BRACKETS = [[25, 38.25], [38.25, 38.25], [38.25, 57], [57, 75]];
const RISKS = [[.005, .005], [.01, .01], [.015, .0075], [.02, .0125]];
const WINDOWS = [
  [[180, 480], '03:00–08:00'], [[480, 660], '08:00–11:00'],
  [[570, 690], '09:30–11:30'], [[480, 870], '08:00–14:30'],
];
const TARGETS = [...new Set(BRACKETS.flat())];
const GEOMETRY = ['levels', 'distances', 'adaptive'];
const GEOMETRY_NAMES = {
  levels: 'Signal stop and target prices',
  distances: 'Signal distances from fill',
  adaptive: 'G1 native, V2 4R / 5R',
};
const ORIGINAL = {
  id: 'original', engine: 'Both', window: [480, 660], windowLabel: '08:00–11:00',
  targets: [38.25, 57], risk: [.01, .01], entries: 3, guard: 0, reserve: .02,
};
const CATALOG_FILES = [
  'perps-variants-tradeify-e8.json', 'perps-variants-mfp-propr.json', 'perps-variants-vest.json',
];
const read = (file) => JSON.parse(fs.readFileSync(file, 'utf8'));
const cents = (number) => Number(number.toFixed(2));
const probability = (number) => Number(number.toFixed(5));

function policies(fundedGeometry = false) {
  const choices = [];
  const modes = fundedGeometry ? GEOMETRY.map((geometry) => ({ geometry })) : BRACKETS.map((targets) => ({ targets }));
  const engines = fundedGeometry ? ['Both'] : ['Both', 'G1', 'V2'];
  for (const engine of engines) {
    for (const [window, windowLabel] of WINDOWS) {
      for (const mode of modes) {
        for (const risk of RISKS) {
          for (const entries of [1, 3]) {
            for (const guard of [.65, 0]) {
              const reserve = guard ? .02 : 0;
              choices.push({ id: choices.length, engine, window, windowLabel, ...mode, risk, entries, guard, reserve });
            }
          }
        }
      }
    }
  }
  return choices;
}

function paths(count, horizon, trials, seed) {
  assert.ok(count >= BLOCK, 'Not enough market sessions for a replay fold');
  return Array.from({ length: trials }, () => {
    const selected = [];
    while (selected.length < horizon) {
      seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
      const start = Math.floor((seed / 2 ** 32) * (count - BLOCK + 1));
      for (let day = 0; day < BLOCK && selected.length < horizon; day++) selected.push(start + day);
    }
    return selected;
  });
}

function normalize(plan) {
  const included = { ...plan };
  delete included.replaceNotes;
  assert.ok(included.id && included.firmId && included.plan);
  for (const field of ['capital', 'fee', 'staticLoss', 'dailyLoss', 'split', 'leverage', 'payoutGross', 'feeBps', 'hourlyBps']) {
    assert.ok(Number.isFinite(included[field]) && included[field] >= 0, `Missing ${field} on ${plan.id}`);
  }
  assert.ok(included.capital > 0 && included.staticLoss > 0 && included.split > 0);
  return included;
}

function catalog(base, variants) {
  const basePlans = new Map(base.map((plan) => [plan.id, plan]));
  const disabled = variants.filter(({ exclusion }) => exclusion);
  const included = variants.filter(({ exclusion }) => !exclusion).map((variant) => {
    const original = basePlans.get(variant.firmId);
    assert.ok(original, `Unknown firm for ${variant.id}`);
    const sources = [...new Map([...original.sources, ...(variant.sources ?? [])].map((source) => [source.url, source])).values()];
    return normalize({ ...original, ...variant, sources });
  });
  assert.equal(new Set(included.map(({ id }) => id)).size, included.length, 'Duplicate catalog variant');
  assert.ok(base.every(({ id }) => included.some(({ firmId }) => firmId === id)), 'Missing firm');
  return { included, disabled };
}

function priceOffers(included) {
  const byId = new Map(included.map((offer) => [offer.id, offer]));
  return included.map((plan) => {
    const { id, fee: listFee } = plan;
    let fee = listFee;
    let promotion = null;
    const apply = (code, rate, source, terms, priced = listFee * (1 - rate)) => {
      fee = cents(priced);
      promotion = { code, rate, source, terms };
    };
    if (plan.firmId === 'tradeify') {
      const standard = byId.get(id.replace(/reduced$/, 'standard'))?.fee ?? listFee;
      apply('LAUNCH', .35, 'https://www.tradeifyperps.co/',
        'Provider advertises 35%. LAB advertises the same rate. The estimate discounts the evaluation and budgets the reduced-fee add-on at full price.',
        standard * .65 + listFee - standard);
    } else if (/^mfp-(elite|select)-/.test(id)) {
      const standardId = id.replace(/reduced$/, 'standard');
      const standard = byId.get(standardId).fee;
      const plain = byId.get(standardId.replace(/-90-standard$/, '-80-standard')).fee;
      const price = (rate) => standard * (1 - rate) + (id.endsWith('reduced') ? Math.max(10, plain * (1 - rate) * .1) : 0);
      apply('SMART', .20, 'https://smartpropfirm.com/firms/myfundedperps',
        'Conservative repeat-purchase rate. Eligible orders can receive 25%. The fee add-on has a $10 minimum.', price(.20));
      promotion.firstTwoFee = cents(price(.25));
    } else if (id.startsWith('mfp-direct-')) {
      apply('SMART', .05, 'https://smartpropfirm.com/firms/myfundedperps',
        'The partner advertises a separate 5% Direct discount.');
    } else if (id.startsWith('e8-classic-')) {
      apply('E8BF', .15, 'https://e8markets.com/perpetual-futures',
        'Provider advertises 15% for Classic.');
    } else if (/^e8-(one|pro)-/.test(id)) {
      const family = id.startsWith('e8-one-') ? 'one' : 'pro';
      apply('E8BF', .30, `https://e8markets.com/e8-${family}`,
        'Provider configurator advertises 30% on the modeled default settings. Confirm the Perpetual market at checkout.');
    } else if (/^propr-max-\d+-dll3$/.test(id)) {
      apply('LAB', .25, 'https://propfirm.compare/discount-codes/propr',
        'Affiliate offer for the four listed Max accounts with the 3% daily limit, scheduled through Dec 14.');
    } else if (plan.firmId === 'vest') {
      apply('LAB', plan.phases?.length === 0 ? .05 : .10, 'https://propfirm.compare/discount-codes/vest-markets',
        'Affiliate quote for this account type. Eligibility and the exact price depend on checkout.');
    }
    return { ...plan, listFee, fee, promotion };
  });
}

function fullMetrics(outcomes, plan) {
  const cashScale = plan.capital * plan.split;
  const mean = (get) => outcomes.reduce((sum, outcome) => sum + Number(get(outcome)), 0) / outcomes.length;
  const net = outcomes.map(({ grossCash }) => grossCash * cashScale - plan.fee).sort((a, b) => a - b);
  const cash = mean(({ grossCash }) => grossCash * cashScale);
  return {
    ev: cents(cash - plan.fee), cash: cents(cash),
    pass: plan.phases?.length === 0 ? null : probability(mean(({ evaluationPassed }) => evaluationPassed)),
    payout: probability(mean(({ grossCash }) => grossCash > 0)),
    breach: probability(mean(({ status }) => status.endsWith('breach'))),
    active: probability(mean(({ status }) => status.endsWith('open') || status.startsWith('phase') || status.startsWith('passed'))),
    profit: probability(mean(({ grossCash }) => grossCash * cashScale > plan.fee)),
    p10: cents(net[Math.floor(.10 * (net.length - 1))]),
    p90: cents(net[Math.floor(.90 * (net.length - 1))]),
  };
}

function forwardOne(view, plan, ruleset, policy) {
  const result = replay(view, view.map((_, day) => day), ruleset, policy);
  const cash = result.grossCash * plan.capital * plan.split;
  return {
    passed: result.evaluationPassed, cash: cents(cash), net: cents(cash - plan.fee),
    trades: result.trades, status: result.status,
  };
}

function score(days, trialPaths, viewCache, plan, ruleset, policy, scenario = BASE) {
  const view = tradeView(days, policy, plan, scenario, viewCache);
  return trialPaths.map((indices) => replay(view, indices, ruleset, policy));
}

function meanGross(days, trials, views, plan, ruleset, policy) {
  const view = tradeView(days, policy, plan, BASE, views);
  let gross = 0;
  for (const indices of trials) gross += replay(view, indices, ruleset, policy).grossCash;
  return gross / trials.length;
}

function fit(plans, strategies, train, selection, horizon = HORIZON) {
  const views = { train: new Map(), selection: new Map() };
  const trials = {
    train: paths(train.length, horizon, TRAIN_TRIALS, 20261201),
    selection: paths(selection.length, horizon, SELECTION_TRIALS, 20261202),
  };
  const shared = new Map();
  const choose = (a, b) => b.ev - a.ev || a.policy.risk[0] - b.policy.risk[0] || b.policy.guard - a.policy.guard;
  return plans.map((plan) => {
    const ruleset = rules(plan);
    const signature = JSON.stringify([plan.feeBps, plan.hourlyBps, plan.firmId === 'tradeify', ruleset]);
    if (!shared.has(signature)) {
      const training = strategies.map((policy) => ({
        policy, ev: meanGross(train, trials.train, views.train, plan, ruleset, policy),
      }));
      const finalists = training.sort(choose).slice(0, SHORTLIST);
      if (strategies.includes(ORIGINAL) && !finalists.some(({ policy }) => policy.id === ORIGINAL.id)) finalists.push({ policy: ORIGINAL });
      const picks = finalists.map(({ policy }) => ({
        policy, ev: meanGross(selection, trials.selection, views.selection, plan, ruleset, policy),
      })).sort(choose);
      shared.set(signature, picks[0].policy);
    }
    const policy = shared.get(signature);
    const outcomes = score(selection, trials.selection, views.selection, plan, ruleset, policy);
    return { plan, policy, selection: fullMetrics(outcomes, plan) };
  });
}

function series(days) {
  return {
    start: days[0]?.date, end: days.at(-1)?.date, days: days.length,
    signals: days.reduce((sum, day) => sum + day.signals.length, 0),
  };
}

function pairedVest(matched, plan, policy) {
  const cme = markets(matched?.cme ?? [], TARGETS);
  const vest = markets(matched?.vest ?? [], TARGETS);
  const signature = ({ engine, side, source, outcomes }) => `${engine}:${side}:${source}:${outcomes[25].fill}`;
  const matchedDays = [];
  for (const control of cme) {
    const venue = vest.find(({ date }) => date === control.date);
    if (!venue) continue;
    const a = new Set(control.signals.map(signature));
    const b = new Set(venue.signals.map(signature));
    const proxy = { ...control, signals: control.signals.filter((signal) => b.has(signature(signal))) };
    const observed = { ...venue, signals: venue.signals.filter((signal) => a.has(signature(signal))) };
    assert.equal(proxy.signals.length, observed.signals.length, 'Unpaired Vest alerts');
    matchedDays.push({ proxy, observed });
  }
  if (matchedDays.length < BLOCK) return null;
  const from = matchedDays.filter(({ proxy }) => proxy.date >= FORWARD_FROM);
  const chosen = from.length >= BLOCK ? from : matchedDays;
  const observed = chosen.map(({ observed }) => observed);
  const proxy = chosen.map(({ proxy }) => proxy);
  const horizon = chosen.length;
  const runs = paths(chosen.length, horizon, FORWARD_TRIALS, 20261204);
  return {
    ...series(observed), horizon,
    base: fullMetrics(score(observed, runs, new Map(), plan, rules(plan), policy), plan),
    proxy: fullMetrics(score(proxy, runs, new Map(), plan, rules(plan), policy), plan),
  };
}

function generate(asOf, base, variants, input) {
  const { included: atList, disabled } = catalog(base, variants);
  const fundedGeometry = input.fundedGeometry === true;
  const included = fundedGeometry ? priceOffers(atList) : atList;
  const horizon = fundedGeometry ? 15 : HORIZON;
  const dates = markets(input.sessions, TARGETS);
  const train = dates.filter(({ date }) => date < SELECTION_FROM);
  const selection = dates.filter(({ date }) => date >= SELECTION_FROM && date < FORWARD_FROM);
  const forward = dates.filter(({ date }) => date >= FORWARD_FROM);
  assert.ok(forward.every((day) => day.signals.every(({ source }) => source === 'live')), 'Reconstructed signal in forward fold');
  assert.ok(train.length > HORIZON && selection.length > BLOCK && forward.length >= 15, 'Incomplete replay input');
  const strategies = fundedGeometry ? policies(true) : [...policies(), ORIGINAL];
  const ranked = fit(included, strategies, train, selection, horizon).sort((a, b) => (
    b.selection.ev - a.selection.ev || b.selection.profit - a.selection.profit || a.plan.fee - b.plan.fee
  ));
  const holdoutPaths = paths(forward.length, horizon, FORWARD_TRIALS, 20261203);
  const views = new Map();
  const rows = base.map((original) => {
    const options = ranked.filter(({ plan }) => plan.firmId === original.id);
    const [{ plan, policy, selection }] = options;
    const ruleset = rules(plan);
    const originalPlan = { ...original, firmId: original.id, capital: 5000 };
    const full = (offer, strategy, scenario) => fullMetrics(score(forward, holdoutPaths, views, offer, rules(offer), strategy, scenario), offer);
    const id = plan.id;
    const counterparts = new Set();
    if (/(?:standard|reduced)$/.test(id)) {
      counterparts.add(id.endsWith('reduced') ? id.replace(/reduced$/, 'standard') : id.replace(/standard$/, 'reduced'));
    }
    if (/-(?:80|90)-(?:standard|reduced)$/.test(id)) {
      counterparts.add(id.replace(/-(80|90)-/, (_, split) => split === '90' ? '-80-' : '-90-'));
    }
    if (/-s(?:70|80|90|95)$/.test(id)) {
      for (const split of [70, 80, 90, 95]) counterparts.add(id.replace(/-s\d+$/, `-s${split}`));
    }
    counterparts.delete(id);
    const alternatives = included.filter((offer) => counterparts.has(offer.id)).map((offer) => ({
      plan: offer.plan, fee: offer.fee, ev: full(offer, policy, BASE).ev, stressEv: full(offer, policy, STRESS).ev,
    }));
    if (plan.publishedStaticLoss) {
      const alternate = { ...plan, staticLoss: plan.publishedStaticLoss };
      alternatives.push({ plan: `Published ${100 * plan.publishedStaticLoss}% drawdown`, fee: plan.fee, ev: full(alternate, policy, BASE).ev, stressEv: full(alternate, policy, STRESS).ev });
    }
    const measured = full(plan, policy, BASE);
    const fixed = fundedGeometry
      ? full(plan, { ...policy, geometry: undefined, targets: ORIGINAL.targets }, BASE)
      : full(originalPlan, ORIGINAL, BASE);
    const comparisons = fundedGeometry ? [
      ...GEOMETRY.filter((geometry) => geometry !== policy.geometry).map((geometry) => ({
        label: GEOMETRY_NAMES[geometry], ev: full(plan, { ...policy, geometry }, BASE).ev,
      })),
      ...['G1', 'V2'].map((engine) => ({
        label: `${engine} funded signals alone`, ev: full(plan, { ...policy, engine }, BASE).ev,
      })),
    ] : undefined;
    return {
      id: original.id, plan, policy, selection, alternatives, comparisons,
      base: measured, stress: full(plan, policy, STRESS),
      baseline: fixed,
      listEv: fundedGeometry ? cents(measured.ev - (plan.listFee - plan.fee)) : undefined,
      holdout: forwardOne(tradeView(forward, policy, plan, BASE, views), plan, ruleset, policy),
      variants: options.map(({ plan, policy, selection }) => ({
        id: plan.id, plan: plan.plan, capital: plan.capital, fee: plan.fee, selectionEv: selection.ev,
        listFee: plan.listFee, code: plan.promotion?.code,
        policyLabel: `${policy.engine} · ${policy.windowLabel} · ${GEOMETRY_NAMES[policy.geometry] ?? (policy.targets?.join('/') + ' pt')} · ${policy.risk.map((risk) => `${risk * 100}%`).join('/')} risk · ${policy.entries}/session`,
      })),
    };
  }).sort((a, b) => b.base.ev - a.base.ev || b.stress.ev - a.stress.ev);
  const vest = rows.find(({ id }) => id === 'vest');
  const a = series(train);
  const b = series(selection);
  const c = series(forward);
  return {
    asOf,
    model: {
      fundedGeometry, horizon, stop: STOP, policies: strategies.length, variants: included.length,
      trials: FORWARD_TRIALS, trainTrials: TRAIN_TRIALS, selectionTrials: SELECTION_TRIALS,
      shortlist: SHORTLIST, blockSize: BLOCK, stressSlip: STRESS.slip, stressFundingBps: STRESS.hourlyBps,
      trainingStart: a.start, trainingEnd: a.end, trainingDays: a.days, trainingSignals: a.signals,
      selectionStart: b.start, selectionEnd: b.end, selectionDays: b.days, selectionSignals: b.signals,
      holdoutStart: c.start, holdoutEnd: c.end, holdoutDays: c.days, holdoutSignals: c.signals,
      holdoutV2Only: forward.filter(({ signals }) => signals.length && signals.every(({ engine }) => engine === 'V2')).length,
      forwardG1: forward.reduce((n, { signals }) => n + signals.filter(({ engine }) => engine === 'G1').length, 0),
      forwardV2: forward.reduce((n, { signals }) => n + signals.filter(({ engine }) => engine === 'V2').length, 0),
      audit: fundedGeometry ? input.audit : undefined,
    },
    rows, vest: pairedVest(input.matched, vest.plan, vest.policy),
    excluded: disabled.map(({ firmId, plan, exclusion }) => ({ firmId, plan, exclusion })),
  };
}

if (require.main === module) {
  const [asOf, inputPath] = process.argv.slice(2);
  assert.ok(inputPath, 'Usage: node tools/perps_optimize.cjs YYYY-MM-DD private-replay-input.json');
  assert.match(asOf, /^\d{4}-\d{2}-\d{2}$/);
  const data = path.join(__dirname, '../data');
  const base = read(path.join(data, 'perps-plans.json'));
  const variants = CATALOG_FILES.flatMap((file) => read(path.join(data, file)));
  const result = generate(asOf, base, variants, read(inputPath));
  const file = result.model.fundedGeometry ? 'perps-funded-geometry.json' : 'perps-optimized.json';
  fs.writeFileSync(path.join(data, file), `${JSON.stringify(result, null, 2)}\n`);
}

module.exports = { catalog, priceOffers, fit, fullMetrics, generate, paths, policies };
