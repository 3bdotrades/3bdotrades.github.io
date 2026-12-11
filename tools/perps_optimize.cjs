const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { STOP, BASE, STRESS, markets, tradeView, sessionCalendar, rules, replay } = require('./perps_system.cjs');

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
const CUSTOM_RISKS = [...RISKS, [.005, .015], [.01, .005], [.015, .015], [.025, .0075]];
const CUSTOM_TARGETS = [[1.25, 2], [1.55, 2.5], [2, 3], [3, 4]];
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
const E8_ONE_DAILY = { 4: .03, 6: .04, 8: .053, 10: .066, 14: .092 };
const ELITE_EXTENSIONS = {
  5000: [16, 10, 14], 10000: [30, 19, 30], 25000: [65, 40, 80], 50000: [170, 120, 170],
};
const E8_PROMO = 'https://e8markets.com/e8-markets-discount-code';
const PROPR_FIRST = 'https://evalsaver.com/propr-review/';
const VEST_LEVERAGE = 'https://docs.vestmarkets.com/trading/cross-margin-and-leverage';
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

function policies(fundedGeometry = false, custom = false, engine = 'Both') {
  const choices = [];
  const modes = fundedGeometry ? GEOMETRY.map((geometry) => ({ geometry })) : BRACKETS.map((targets) => ({ targets }));
  if (custom) modes.push(...CUSTOM_TARGETS.map((multiples) => ({ geometry: 'multiples', multiples })));
  const engines = fundedGeometry ? [engine] : ['Both', 'G1', 'V2'];
  for (const engine of engines) {
    for (const [window, windowLabel] of WINDOWS) {
      for (const mode of modes) {
        for (const risk of custom ? CUSTOM_RISKS : RISKS) {
          for (const entries of custom ? [1, 2, 3] : [1, 3]) {
            const limits = custom ? [[0, 0, false], [.65, .02, false], [.65, .01, true]] : [[.65, .02, false], [0, 0, false]];
            for (const [guard, reserve, dailyPause] of limits) {
              choices.push({
                id: choices.length, engine, window, windowLabel, ...mode, risk, entries, guard, reserve, dailyPause,
                minRiskFraction: custom && guard && !dailyPause ? 0 : undefined,
              });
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

function customOffers(variants, matrix) {
  const stock = variants.filter((plan) => !/^e8-(one|pro)-\d+k-/.test(plan.id));
  const byId = new Map(variants.map((plan) => [plan.id, plan]));
  for (const family of ['one', 'pro']) {
    const one = family === 'one';
    const drawdowns = one ? [4, 6, 8, 10, 14] : [6, 8, 10];
    const shares = one ? [80, 90, 100] : [80, 100];
    for (const drawdown of drawdowns) {
      for (const share of shares) {
        const row = matrix[family].find(([dd, split]) => dd === drawdown && split === share);
        matrix.sizes.forEach((capital, i) => {
          const size = capital / 1000;
          const standard = byId.get(`e8-${family}-${size}k-${one ? 6 : 8}-80`);
          assert.ok(standard, `Missing E8 ${family} template (${capital})`);
          const dailyLoss = one ? E8_ONE_DAILY[drawdown] : .025;
          const split = share / 100;
          const quoteOnly = !row || !Number.isFinite(row[2][i]);
          const affiliate = row?.[4] === 'affiliate';
          const url = affiliate
            ? 'https://propfirm.compare/propfirm/e8-perpetuals/e8-one'
            : `https://e8markets.com/compare-simfi-funded-accounts?a=${one ? 'P1' : '1V'}&b=${size}&dr=${drawdown}&market=perpetual&p=${share}&view=cards`;
          const listFee = row?.[2][i];
          const fee = quoteOnly ? null : cents(listFee * .50);
          stock.push({
            ...standard,
            id: `e8-${family}-${size}k-${drawdown}-${share}`,
            plan: `$${size}K ${one ? 'One' : 'Pro'} · ${drawdown}% ${one ? 'trailing' : 'static'} · ${share}% split`,
            fee: quoteOnly ? 0 : listFee, quoteOnly, dailyLoss, split, staticLoss: drawdown / 100,
            target: (one ? drawdown * 1.5 : drawdown) / 100,
            payoutGross: one ? Math.ceil((capital * dailyLoss / 2 + .01) / split * 100) / 100 : standard.payoutGross,
            customQuote: quoteOnly ? null : { fee, code: 'E8BF', rate: .5, source: E8_PROMO,
              terms: 'The official promotion specifies 50% for Perpetual One and Pro. Checkout can display whole-dollar rounding.' },
            notes: [
              one ? 'E8 One trails on closed equity, locks at starting balance, and requires 40% funded best-day consistency.'
                : 'E8 Pro uses a static floor, with a funded 2% daily profit cap and the published half-profit payout rule.',
              'The replay uses the Perpetuals fee schedule for Nasdaq. Variable funding and venue execution can differ from CME.',
            ],
            sources: [{ label: affiliate ? 'Public affiliate list-price matrix' : 'Public Perpetual configurator', url }],
          });
        });
      }
    }
  }
  if (matrix.classic90) {
    const { sizes, daily, noDaily, source } = matrix.classic90;
    for (const standard of stock.filter(({ id, exclusion }) => id.startsWith('e8-classic-') && !exclusion)) {
      const index = sizes.indexOf(standard.capital);
      const fee = (standard.dailyLoss ? daily : noDaily)[index];
      assert.ok(Number.isFinite(fee), `Missing E8 Classic 90% price for ${standard.id}`);
      stock.push({
        ...standard, id: `${standard.id}-90`, fee, split: .90, payoutGross: 112,
        plan: standard.plan + ' · 90% split',
        sources: [...(standard.sources ?? []), { label: 'Public Classic 90% list-price matrix', url: source }],
      });
    }
  }
  const expanded = stock.flatMap((plan) => {
    const fees = plan.id.startsWith('mfp-elite-') && ELITE_EXTENSIONS[plan.capital];
    if (!fees) return [plan];
    return [plan, {
      ...plan, id: `${plan.id}-extension`, plan: `${plan.plan} · optional loss extension`,
      extension: { daily: plan.dailyLoss ? fees[0] : 0, max: plan.dailyLoss ? fees[1] : fees[2] },
      notes: [...plan.notes, 'The optional extension is bought at most once while flat and eligible, assuming payment confirmation before the next order. Its fee is only charged on activation.'],
      sources: [...plan.sources, { label: 'Loss-limit extension terms and prices', url: 'https://docs.myfundedperpetuals.com/guides/loss-limit-extensions' }],
    }];
  });
  expanded.push({
    id: 'mfp-direct-1000-credit', firmId: 'mfp', plan: 'Direct $1K',
    exclusion: 'Code or giveaway tier with store-credit-only payouts and no public purchase price for cash EV.',
  }, {
    id: 'mfp-prestige', firmId: 'mfp', plan: 'Prestige',
    exclusion: 'The official configurator marks it Coming Soon and publishes no purchasable quote.',
  });
  return expanded.filter(({ id }) => !['e8-one-custom-pricing', 'e8-pro-split-upgrade', 'e8-classic-split-upgrades'].includes(id));
}

function priceOffers(included) {
  const byId = new Map(included.map((offer) => [offer.id, offer]));
  return included.map((plan) => {
    const { id, fee: listFee } = plan;
    let fee = listFee;
    let promotion = null;
    let firstOrder;
    let bundle;
    let termsOverride;
    const apply = (code, rate, source, terms, priced = listFee * (1 - rate)) => {
      fee = cents(priced);
      promotion = { code, rate, source, terms };
    };
    if (plan.quoteOnly) return { ...plan, listFee: null, promotion: null };
    if (plan.customQuote) {
      const { code, rate, source, terms, fee: quotedFee } = plan.customQuote;
      apply(code, rate, source, terms, quotedFee);
      return { ...plan, listFee, fee, promotion };
    }
    if (plan.firmId === 'tradeify') {
      const standard = byId.get(id.replace(/reduced$/, 'standard'))?.fee ?? listFee;
      apply('LAUNCH', .35, 'https://www.tradeifyperps.co/',
        'Provider advertises 35%. LAB advertises the same rate. The estimate discounts the evaluation and budgets the reduced-fee add-on at full price.',
        standard * .65 + listFee - standard);
    } else if (/^mfp-(elite|select)-/.test(id)) {
      const initialId = id.replace(/-extension$/, '');
      const standardId = initialId.replace(/reduced$/, 'standard');
      const standard = byId.get(standardId).fee;
      const plain = byId.get(standardId.replace(/-90-standard$/, '-80-standard')).fee;
      const price = (rate) => Math.floor(standard * (1 - rate) + 1e-8)
        + (initialId.endsWith('reduced') ? Math.max(10, Math.floor(plain * (1 - rate) + 1e-8) * .1) : 0);
      apply('SMART', .20, 'https://smartpropfirm.com/firms/myfundedperps',
        'Conservative repeat-purchase rate. Eligible orders can receive 25%. The fee add-on has a $10 minimum.', price(.20));
      promotion.firstTwoFee = cents(price(.25));
    } else if (id.startsWith('mfp-direct-')) {
      apply('SMART', .05, 'https://smartpropfirm.com/firms/myfundedperps',
        'The partner advertises a separate 5% Direct discount.');
    } else if (id.startsWith('e8-classic-')) {
      apply('E8BF', .15, E8_PROMO,
        'E8BF gives 15% off and adds one percentage point to the standard 4% maximum drawdown.');
      termsOverride = { staticLoss: .05, publishedStaticLoss: null, standardStaticLoss: .04 };
    } else if (/^e8-(one|pro)-/.test(id)) {
      const family = id.startsWith('e8-one-') ? 'one' : 'pro';
      apply('E8BF', .50, E8_PROMO,
        `The market-specific discount page lists 50% for Perpetual ${family === 'one' ? 'One' : 'Pro'}.`);
    } else if (/^propr-max-\d+-dll3$/.test(id)) {
      apply('LAB', .25, 'https://propfirm.compare/discount-codes/propr',
        'Affiliate offer for the four listed Max accounts with the 3% daily limit, scheduled through Dec 14.');
    } else if (plan.firmId === 'vest') {
      apply('LAB', plan.phases?.length === 0 ? .05 : .10, 'https://propfirm.compare/discount-codes/vest-markets',
        'Affiliate quote for this account type. Eligibility and the exact price depend on checkout.');
    }
    if (plan.firmId === 'propr' && !id.endsWith('no-dll')) {
      firstOrder = { code: 'EVALSAVER', fee: cents(listFee * .70), source: PROPR_FIRST };
    }
    if (id.startsWith('propr-max-')) {
      bundle = { code: 'MAX4', fee: cents(listFee * .75), total: cents(listFee * 3), source: 'https://www.propr.xyz/max' };
    }
    if (plan.firmId === 'vest' && plan.leverage === 5) {
      termsOverride = {
        marketLeverage: 50,
        sources: [...(plan.sources ?? []), { label: 'NAS100 market-wide 50× limit', url: VEST_LEVERAGE }],
      };
    }
    return { ...plan, ...termsOverride, listFee, fee, promotion, firstOrder, bundle };
  });
}

function fullMetrics(outcomes, plan) {
  const cashScale = plan.capital * plan.split;
  const mean = (get) => outcomes.reduce((sum, outcome) => sum + Number(get(outcome)), 0) / outcomes.length;
  const netValue = ({ grossCash, extraCost = 0 }) => grossCash * cashScale - extraCost * plan.capital - plan.fee;
  const net = outcomes.map(netValue).sort((a, b) => a - b);
  const cash = mean(({ grossCash }) => grossCash * cashScale);
  const extraFee = mean(({ extraCost = 0 }) => extraCost * plan.capital);
  const paid = outcomes.filter(({ grossCash }) => grossCash > 0);
  return {
    ev: cents(cash - plan.fee - extraFee), cash: cents(cash), extraFee: cents(extraFee),
    payoutCashIfPaid: cents(paid.length ? paid.reduce((sum, { grossCash }) => sum + grossCash * cashScale, 0) / paid.length : 0),
    pass: plan.phases?.length === 0 ? null : probability(mean(({ evaluationPassed }) => evaluationPassed)),
    payout: probability(paid.length / outcomes.length),
    breach: probability(mean(({ status }) => status.endsWith('breach'))),
    active: probability(mean(({ status }) => status.endsWith('open') || status.startsWith('phase') || status.startsWith('passed'))),
    profit: probability(mean((outcome) => netValue(outcome) > 0)),
    p10: cents(net[Math.floor(.10 * (net.length - 1))]),
    p90: cents(net[Math.floor(.90 * (net.length - 1))]),
  };
}

function forwardOne(view, plan, ruleset, policy) {
  const result = replay(view, view.map((_, day) => day), ruleset, policy);
  const cash = result.grossCash * plan.capital * plan.split;
  const extraFee = result.extraCost * plan.capital;
  return {
    passed: result.evaluationPassed, cash: cents(cash), net: cents(cash - plan.fee - extraFee), extraFee: cents(extraFee),
    trades: result.trades, status: result.status,
  };
}

function score(days, trialPaths, viewCache, plan, ruleset, policy, scenario = BASE, calendar) {
  const view = tradeView(days, policy, plan, scenario, viewCache);
  return trialPaths.map((indices) => replay(view, indices, ruleset, policy, calendar));
}

function meanCash(days, trials, views, plan, ruleset, policy, calendar) {
  const view = tradeView(days, policy, plan, BASE, views);
  let net = 0;
  for (const indices of trials) {
    const outcome = replay(view, indices, ruleset, policy, calendar);
    net += outcome.grossCash - outcome.extraCost / plan.split;
  }
  return net / trials.length;
}

function fit(plans, strategies, train, selection, horizon = HORIZON, useCalendar = false) {
  const views = { train: new Map(), selection: new Map() };
  const trainCalendar = useCalendar ? sessionCalendar(train.slice(0, horizon)) : undefined;
  const selectionCalendar = useCalendar ? sessionCalendar(selection.slice(0, horizon)) : undefined;
  const trials = {
    train: paths(train.length, horizon, TRAIN_TRIALS, 20261201),
    selection: paths(selection.length, horizon, SELECTION_TRIALS, 20261202),
  };
  const shared = new Map();
  const choose = (a, b) => b.ev - a.ev || a.policy.risk[0] - b.policy.risk[0] || b.policy.guard - a.policy.guard;
  return plans.map((plan) => {
    const ruleset = rules(plan);
    const signature = JSON.stringify([plan.feeBps, plan.hourlyBps, plan.firmId === 'tradeify', ruleset, plan.extension ? plan.split : null]);
    if (!shared.has(signature)) {
      const training = strategies.map((policy) => ({
        policy, ev: meanCash(train, trials.train, views.train, plan, ruleset, policy, trainCalendar),
      }));
      const finalists = training.sort(choose).slice(0, SHORTLIST);
      if (strategies.includes(ORIGINAL) && !finalists.some(({ policy }) => policy.id === ORIGINAL.id)) finalists.push({ policy: ORIGINAL });
      const picks = finalists.map(({ policy }) => ({
        policy, ev: meanCash(selection, trials.selection, views.selection, plan, ruleset, policy, selectionCalendar),
      })).sort(choose);
      shared.set(signature, picks[0].policy);
    }
    const policy = shared.get(signature);
    const outcomes = score(selection, trials.selection, views.selection, plan, ruleset, policy, BASE, selectionCalendar);
    return { plan, policy, selection: fullMetrics(outcomes, plan) };
  });
}

function series(days) {
  return {
    start: days[0]?.date, end: days.at(-1)?.date, days: days.length,
    signals: days.reduce((sum, day) => sum + day.signals.length, 0),
  };
}

function orderedPaths(length, horizon) {
  return Array.from({ length: length - horizon + 1 }, (_, start) =>
    Array.from({ length: horizon }, (__, offset) => start + offset));
}

function replaySignature(plan, ruleset) {
  return [plan.feeBps, plan.hourlyBps, plan.firmId === 'tradeify', ruleset];
}

function policyLabel(policy, detailed = false) {
  const bracket = policy.multiples?.map((multiple) => `${multiple}R`).join('/')
    ?? GEOMETRY_NAMES[policy.geometry] ?? (policy.targets?.join('/') + ' pt');
  if (detailed) {
    const risk = policy.risk.map((value) => probability(value * 100)).join('/');
    return `${policy.engine} · ${policy.windowLabel} · ${bracket} · ${risk}% risk · ${policy.entries}/session${policy.dailyPause ? ' · 1R daily pause' : ''}`;
  }
  return `${policy.engine} · ${policy.windowLabel} · ${bracket} · ${policy.risk.map((risk) => `${risk * 100}%`).join('/')} risk · ${policy.entries}/session`;
}

function simpleTradeMath(days) {
  const plan = { firmId: 'vest', feeBps: .25, hourlyBps: 0 };
  return [3, 4].map((multiple) => {
    const policy = { engine: 'Both', window: [570, 690], geometry: 'multiples', multiples: [multiple, multiple] };
    const nets = [];
    for (const day of tradeView(days, policy, plan, BASE)) {
      let count = 0;
      let free = -Infinity;
      for (const [trade] of day) {
        if (trade.fill < free) continue;
        nets.push(trade.net / trade.loss);
        free = trade.exit + 60_000;
        if (++count === 3) break;
      }
    }
    const mean = (values) => values.length ? values.reduce((sum, value) => sum + value, 0) / values.length : 0;
    const wins = nets.filter((net) => net > 0);
    const losses = nets.filter((net) => net < 0);
    const win = mean(wins);
    const loss = -mean(losses);
    const decisive = wins.length + losses.length;
    return {
      multiple, count: nets.length, wins: wins.length, winRate: probability(decisive ? wins.length / decisive : 0),
      winR: probability(win), lossR: probability(loss), breakeven: probability(win + loss ? loss / (win + loss) : 0),
      evR: probability(mean(nets)),
    };
  });
}

function streamAudit(base, variants, input, matrix, engine) {
  assert.ok(['G1', 'V2'].includes(engine));
  const { included } = catalog(base, customOffers(variants, matrix));
  const plans = priceOffers(included).filter(({ quoteOnly }) => !quoteOnly);
  const dates = markets(input.sessions, TARGETS, [...new Set(CUSTOM_TARGETS.flat())]);
  const train = dates.filter(({ date }) => date < SELECTION_FROM);
  const selection = dates.filter(({ date }) => date >= SELECTION_FROM && date < FORWARD_FROM);
  const forward = dates.filter(({ date }) => date >= FORWARD_FROM);
  assert.ok(forward.every((day) => day.signals.every(({ source }) => source === 'live')), 'Reconstructed signal in forward fold');
  const horizon = 15;
  const sampled = paths(forward.length, horizon, FORWARD_TRIALS, 20261203);
  const ordered = orderedPaths(forward.length, horizon);
  const ranked = fit(plans, policies(true, true, engine), train, selection, horizon)
    .sort((a, b) => b.selection.ev - a.selection.ev || a.plan.fee - b.plan.fee);
  const groups = new Map();
  for (const fitted of ranked) {
    const { plan, policy } = fitted;
    const ruleset = rules(plan);
    const key = JSON.stringify([...replaySignature(plan, ruleset), policy]);
    if (!groups.has(key)) groups.set(key, { ruleset, policy, offers: [] });
    groups.get(key).offers.push(fitted);
  }
  const cache = new Map();
  const summaries = new Map();
  for (const { ruleset, policy, offers } of groups.values()) {
    const [{ plan: representative }] = offers;
    const sampledResult = score(forward, sampled, cache, representative, ruleset, policy, BASE);
    const stressedResult = score(forward, sampled, cache, representative, ruleset, policy, STRESS);
    const orderedResult = score(forward, ordered, cache, representative, ruleset, policy, BASE);
    const view = tradeView(forward, policy, representative, BASE, cache);
    for (const { plan, selection: calibrated } of offers) {
      const forwardMetrics = fullMetrics(sampledResult, plan);
      summaries.set(plan.id, {
        id: plan.id, firmId: plan.firmId, name: plan.plan, fee: plan.fee, code: plan.promotion?.code,
        policy, calibrated: calibrated.ev, forward: forwardMetrics, stress: fullMetrics(stressedResult, plan),
        ordered: fullMetrics(orderedResult, plan), actual: forwardOne(view, plan, ruleset, policy),
        firstOrderEv: plan.firstOrder ? cents(forwardMetrics.ev + plan.fee - plan.firstOrder.fee) : undefined,
      });
    }
  }
  const observed = [...summaries.values()].sort((a, b) => b.forward.ev - a.forward.ev || b.stress.ev - a.stress.ev);
  const anchors = ['propr-max-50000-dll3', 'mfp-elite-50000-dll3-90-reduced-extension', 'vest-instant-500'];
  return {
    engine, configurations: plans.length, orderedWindows: ordered.length,
    winners: base.map(({ id }) => summaries.get(ranked.find(({ plan }) => plan.firmId === id).plan.id)),
    anchors: anchors.map((id) => summaries.get(id)).filter(Boolean),
    bestObserved: base.map(({ id }) => observed.find(({ firmId }) => firmId === id)),
    variants: Object.fromEntries(observed.map(({ id, policy, forward, stress, ordered, actual, firstOrderEv }) => [
      id, {
        forwardEv: forward.ev, stressEv: stress.ev, orderedEv: ordered.ev, actualNet: actual.net,
        policyLabel: policyLabel(policy, true), firstOrderEv,
      },
    ])),
  };
}

function pairedVest(matched, plan, policy) {
  const multiples = policy.multiples ?? [];
  const cme = markets(matched?.cme ?? [], TARGETS, multiples);
  const vest = markets(matched?.vest ?? [], TARGETS, multiples);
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

function generate(asOf, base, variants, input, matrix) {
  const fundedGeometry = input.fundedGeometry === true;
  const custom = fundedGeometry && !!matrix;
  const { included: atList, disabled } = catalog(base, custom ? customOffers(variants, matrix) : variants);
  const included = fundedGeometry ? priceOffers(atList) : atList;
  const horizon = fundedGeometry ? 15 : HORIZON;
  const dates = markets(input.sessions, TARGETS, custom ? [...new Set(CUSTOM_TARGETS.flat())] : []);
  const train = dates.filter(({ date }) => date < SELECTION_FROM);
  const selection = dates.filter(({ date }) => date >= SELECTION_FROM && date < FORWARD_FROM);
  const forward = dates.filter(({ date }) => date >= FORWARD_FROM);
  assert.ok(forward.every((day) => day.signals.every(({ source }) => source === 'live')), 'Reconstructed signal in forward fold');
  assert.ok(train.length > HORIZON && selection.length > BLOCK && forward.length >= 15, 'Incomplete replay input');
  const fresh = forward.filter(({ date }) => date > '2026-12-01');
  const strategies = fundedGeometry ? policies(true, custom) : [...policies(), ORIGINAL];
  const ranked = fit(included, strategies, train, selection, horizon).sort((a, b) => (
    b.selection.ev - a.selection.ev || b.selection.profit - a.selection.profit || a.plan.fee - b.plan.fee
  ));
  const holdoutPaths = paths(forward.length, horizon, FORWARD_TRIALS, 20261203);
  const ordered = orderedPaths(forward.length, horizon);
  const views = new Map();
  const forwardOutcomes = new Map();
  function full(offer, strategy, scenario) {
    const ruleset = rules(offer);
    const key = JSON.stringify([...replaySignature(offer, ruleset), strategy, scenario]);
    if (!forwardOutcomes.has(key)) {
      forwardOutcomes.set(key, score(forward, holdoutPaths, views, offer, ruleset, strategy, scenario));
    }
    return fullMetrics(forwardOutcomes.get(key), offer);
  }
  const priced = ranked.filter(({ plan }) => !plan.quoteOnly);
  const quotes = ranked.filter(({ plan }) => plan.quoteOnly);
  const rows = base.map((original) => {
    const options = priced.filter(({ plan }) => plan.firmId === original.id);
    const [{ plan, policy, selection }] = options;
    const ruleset = rules(plan);
    const originalPlan = { ...original, firmId: original.id, capital: 5000 };
    const id = plan.id;
    const counterparts = new Set();
    if (/(?:standard|reduced)$/.test(id)) {
      counterparts.add(id.endsWith('reduced') ? id.replace(/reduced$/, 'standard') : id.replace(/standard$/, 'reduced'));
    }
    if (id.endsWith('-extension')) counterparts.add(id.replace(/-extension$/, ''));
    else if (included.some((offer) => offer.id === `${id}-extension`)) counterparts.add(`${id}-extension`);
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
    if (plan.standardStaticLoss) {
      const standard = { ...plan, staticLoss: plan.standardStaticLoss, fee: plan.listFee, promotion: null };
      alternatives.push({ plan: 'List price and standard 4% floor', fee: standard.fee, ev: full(standard, policy, BASE).ev, stressEv: full(standard, policy, STRESS).ev });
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
    const evaluated = options.map(({ plan, policy, selection }) => {
      const result = custom ? full(plan, policy, BASE) : null;
      return {
        id: plan.id, plan: plan.plan, capital: plan.capital, fee: plan.fee, selectionEv: selection.ev,
        listFee: plan.listFee, code: plan.promotion?.code, policyLabel: policyLabel(policy),
        forwardEv: result?.ev, stressEv: custom ? full(plan, policy, STRESS).ev : undefined,
        payout: result?.payout, payoutCashIfPaid: result?.payoutCashIfPaid, cash: result?.cash, extraFee: result?.extraFee,
        firstOrder: plan.firstOrder, firstOrderEv: plan.firstOrder && result ? cents(result.ev + plan.fee - plan.firstOrder.fee) : undefined,
        eligibleFee: plan.promotion?.firstTwoFee, bundle: plan.bundle,
      };
    });
    const bestObserved = custom ? [...evaluated].sort((a, b) => b.forwardEv - a.forwardEv || b.stressEv - a.stressEv)[0] : undefined;
    const bestDetails = bestObserved && options.find(({ plan }) => plan.id === bestObserved.id);
    if (bestDetails) {
      const { plan: offer, policy: style } = bestDetails;
      const rule = rules(offer);
      bestObserved.ordered = fullMetrics(score(forward, ordered, views, offer, rule, style), offer);
      bestObserved.actual = forwardOne(tradeView(forward, style, offer, BASE, views), offer, rule, style);
      if (offer.marketLeverage) {
        const upper = { ...offer, leverage: offer.marketLeverage };
        bestObserved.marketLeverage = { limit: upper.leverage, ev: full(upper, style, BASE).ev };
      }
    }
    return {
      id: original.id, plan, policy, selection, alternatives, comparisons,
      base: measured, stress: full(plan, policy, STRESS),
      baseline: fixed,
      listEv: plan.standardStaticLoss ? full({ ...plan, fee: plan.listFee, staticLoss: plan.standardStaticLoss }, policy, BASE).ev
        : fundedGeometry ? cents(measured.ev - (plan.listFee - plan.fee)) : undefined,
      holdout: forwardOne(tradeView(forward, policy, plan, BASE, views), plan, ruleset, policy),
      recent: fresh.length ? forwardOne(tradeView(fresh, policy, plan, BASE), plan, ruleset, policy) : undefined,
      variants: evaluated, bestObserved,
      coverage: { prices: evaluated.length, recurringCodes: evaluated.filter(({ code }) => code).length,
        firstOrderQuotes: evaluated.filter(({ firstOrder }) => firstOrder).length },
      quotes: quotes.filter(({ plan }) => plan.firmId === original.id).map(({ plan, policy }) => ({
        name: plan.plan, url: plan.sources.at(-1).url, policyLabel: policyLabel(policy),
        maxFee: full(plan, policy, BASE).ev, stressMaxFee: full(plan, policy, STRESS).ev,
      })).sort((a, b) => b.maxFee - a.maxFee),
    };
  }).sort((a, b) => b.base.ev - a.base.ev || b.stress.ev - a.stress.ev);
  const vest = rows.find(({ id }) => id === 'vest');
  const a = series(train);
  const b = series(selection);
  const c = series(forward);
  const d = series(fresh);
  return {
    asOf,
    model: {
      fundedGeometry, custom, horizon, stop: STOP, policies: strategies.length, variants: priced.length,
      quoteVariants: quotes.length, extensionVariants: priced.filter(({ plan }) => plan.extension).length,
      trials: FORWARD_TRIALS, trainTrials: TRAIN_TRIALS, selectionTrials: SELECTION_TRIALS,
      shortlist: SHORTLIST, blockSize: BLOCK, stressSlip: STRESS.slip, stressFundingBps: STRESS.hourlyBps,
      trainingStart: a.start, trainingEnd: a.end, trainingDays: a.days, trainingSignals: a.signals,
      selectionStart: b.start, selectionEnd: b.end, selectionDays: b.days, selectionSignals: b.signals,
      holdoutStart: c.start, holdoutEnd: c.end, holdoutDays: c.days, holdoutSignals: c.signals,
      holdoutV2Only: forward.filter(({ signals }) => signals.length && signals.every(({ engine }) => engine === 'V2')).length,
      forwardG1: forward.reduce((n, { signals }) => n + signals.filter(({ engine }) => engine === 'G1').length, 0),
      forwardV2: forward.reduce((n, { signals }) => n + signals.filter(({ engine }) => engine === 'V2').length, 0),
      recentStart: d.start, recentEnd: d.end, recentDays: d.days, recentSignals: d.signals,
      audit: fundedGeometry ? input.audit : undefined,
    },
    rows, vest: pairedVest(input.matched, vest.plan, vest.policy),
    basic: custom ? { trade: simpleTradeMath(forward), orderedWindows: ordered.length } : undefined,
    excluded: disabled.map(({ firmId, plan, exclusion }) => ({ firmId, plan, exclusion })),
  };
}

if (require.main === module) {
  const [asOf, inputPath, engine, auditPath] = process.argv.slice(2);
  assert.ok(inputPath, 'Usage: node tools/perps_optimize.cjs YYYY-MM-DD private-replay-input.json [G1|V2 audit-output.json]');
  assert.match(asOf, /^\d{4}-\d{2}-\d{2}$/);
  const data = path.join(__dirname, '../data');
  const base = read(path.join(data, 'perps-plans.json'));
  const variants = CATALOG_FILES.flatMap((file) => read(path.join(data, file)));
  const input = read(inputPath);
  const matrix = input.fundedGeometry ? read(path.join(data, 'perps-e8-custom-prices.json')) : null;
  if (engine) {
    assert.ok(auditPath, 'Audit output path is required');
    fs.writeFileSync(auditPath, `${JSON.stringify(streamAudit(base, variants, input, matrix, engine), null, 2)}\n`);
  } else {
    const result = generate(asOf, base, variants, input, matrix);
    if (matrix) result.streamAudits = ['G1', 'V2'].map((signal) => streamAudit(base, variants, input, matrix, signal));
    const file = result.model.fundedGeometry ? 'perps-funded-geometry.json' : 'perps-optimized.json';
    fs.writeFileSync(path.join(data, file), `${JSON.stringify(result, null, 2)}\n`);
  }
}

module.exports = { catalog, customOffers, priceOffers, fit, fullMetrics, generate, paths, policies };
