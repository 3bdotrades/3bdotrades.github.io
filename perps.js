'use strict';

const usd = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 2, minimumFractionDigits: 0 });
const signedUsd = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', signDisplay: 'exceptZero', maximumFractionDigits: 2, minimumFractionDigits: 0 });
const percentage = new Intl.NumberFormat('en-US', { style: 'percent', maximumFractionDigits: 2 });
const number = new Intl.NumberFormat('en-US', { maximumFractionDigits: 3 });
const date = new Intl.DateTimeFormat('en-US', { dateStyle: 'medium', timeZone: 'UTC' });
const cash = value => Number.isFinite(value) ? usd.format(value) : '—';
const signedCash = value => Number.isFinite(value) ? signedUsd.format(Math.abs(value) < .005 ? 0 : value) : '—';
const percent = value => Number.isFinite(value) ? percentage.format(value) : '—';
const quantity = value => Number.isFinite(value) ? number.format(value) : '—';
const trend = value => value >= .005 ? 'positive' : value <= -.005 ? 'negative' : '';
const dateText = value => {
  const timestamp = Date.parse(value);
  return Number.isFinite(timestamp) ? date.format(timestamp) : '—';
};
const byId = id => document.getElementById(id);
const geometryNames = {
  levels: 'Original stop and target prices',
  distances: 'Native stop and target distances from actual fill',
  adaptive: 'G1 native distances. V2 uses 4R at or above starting balance and 5R below it',
};

function element(tag, content, className) {
  const node = document.createElement(tag);
  if (content !== undefined) node.textContent = content;
  if (className) node.className = className;
  return node;
}

function field(list, label, value, className) {
  list.append(element('dt', label), element('dd', value, className));
}

function fact(list, label, value, className) {
  const pair = element('div');
  field(pair, label, value, className);
  list.append(pair);
}

function tableSection(caption, headings) {
  const wrapper = element('div', undefined, 'table-scroll');
  wrapper.tabIndex = 0;
  wrapper.setAttribute('role', 'region');
  wrapper.setAttribute('aria-label', caption);
  const table = element('table');
  table.append(element('caption', caption, 'visually-hidden'));
  const header = table.createTHead().insertRow();
  for (const label of headings) {
    const column = element('th', label);
    column.scope = 'col';
    header.append(column);
  }
  wrapper.append(table);
  return { wrapper, body: table.createTBody() };
}

function comparison(caption, headings, values) {
  const { wrapper, body } = tableSection(caption, ['Metric', ...headings]);
  for (const [label, ...entries] of values) {
    const row = body.insertRow();
    const heading = element('th', label);
    heading.scope = 'row';
    row.append(heading);
    for (const cell of entries) row.insertCell().textContent = cell;
  }
  return wrapper;
}

function scenarioRows(scenarios) {
  const metrics = [
    ['Net EV', row => signedCash(row.ev)],
    ['Average cash received', row => cash(row.cash)],
    ['Evaluation pass rate', row => percent(row.pass)],
    ['Received a payout', row => percent(row.payout)],
    ['Account breached', row => percent(row.breach)],
    ['Account still active', row => percent(row.active)],
    ['Trials net profitable', row => percent(row.profit)],
    ['10th–90th percentile net', row => `${signedCash(row.p10)} to ${signedCash(row.p90)}`]
  ];
  return metrics.map(([label, read]) => [label, ...scenarios.map(read)]);
}

function renderCards(rows, fundedGeometry) {
  const maxEv = Math.max(1, ...rows.map(row => Math.abs(row.bestObserved?.forwardEv ?? row.base.ev)));
  byId('firms').replaceChildren(...rows.map(({ id, plan, base, stress, baseline, bestObserved }) => {
    const ev = bestObserved?.forwardEv ?? base.ev;
    const card = element('article', undefined, 'card');
    const header = element('div');
    const heading = element('h3');
    const link = element('a', plan.firm);
    link.href = `#firm-${id}`;
    link.dataset.firm = id;
    heading.append(link);
    header.append(heading, element('p', `${bestObserved?.plan ?? plan.plan} · ${plan.instrument}`));

    const headline = element('dl', undefined, 'metric');
    field(headline, bestObserved ? 'Best observed forward EV' : 'Forward net EV', signedCash(ev), trend(ev));

    const bar = element('div', undefined, 'bar');
    const fill = element('span', undefined, trend(ev));
    const width = Number.isFinite(ev) ? 50 * Math.abs(ev) / maxEv : 0;
    fill.style.setProperty('--start', `${ev < 0 ? 50 - width : 50}%`);
    fill.style.setProperty('--width', `${width}%`);
    bar.setAttribute('aria-hidden', 'true');
    bar.append(fill);

    const metrics = element('dl');
    if (bestObserved) {
      field(metrics, 'Stress EV', signedCash(bestObserved.stressEv), trend(bestObserved.stressEv));
      field(metrics, bestObserved.code ? `Est. fee · ${bestObserved.code}` : 'List fee', cash(bestObserved.fee));
      field(metrics, 'Calibration pick’s forward EV', signedCash(base.ev), trend(base.ev));
    } else {
      field(metrics, 'Stress EV', signedCash(stress.ev), trend(stress.ev));
      field(metrics, fundedGeometry ? 'Fixed bracket EV' : 'Original $5K', signedCash(baseline.ev), trend(baseline.ev));
      field(metrics, 'Payout rate', percent(base.payout));
      field(metrics, 'Breach rate', percent(base.breach));
    }
    card.append(header, headline, bar, metrics);
    return card;
  }));
}

function renderRules(plan, policy) {
  const rules = element('div', undefined, 'panel');
  rules.append(element('h3', 'Plan rules'));
  const facts = element('dl', undefined, 'facts');
  fact(facts, 'Account size', cash(plan.capital));
  fact(facts, plan.promotion ? `Estimated fee · ${plan.promotion.code}` : 'Purchase fee', cash(plan.fee));
  if (plan.promotion) {
    fact(facts, 'List price', cash(plan.listFee));
    if (Number.isFinite(plan.promotion.firstTwoFee)) fact(facts, 'Eligible 25% order estimate', cash(plan.promotion.firstTwoFee));
  }
  if (plan.firstOrder) fact(facts, `First-order estimate · ${plan.firstOrder.code}`, cash(plan.firstOrder.fee));
  if (plan.bundle) fact(facts, `Four-account bundle · ${plan.bundle.code}`, `${cash(plan.bundle.total)} total · ${cash(plan.bundle.fee)} each`);
  if (plan.marketLeverage) fact(facts, 'NAS100 market sensitivity', `${quantity(plan.marketLeverage)}× · 5× checkout case for the ranking`);
  if (plan.extension) {
    if (plan.extension.daily) fact(facts, 'One-time daily extension', cash(plan.extension.daily));
    fact(facts, 'One-time max-loss extension', cash(plan.extension.max));
  }
  const phases = plan.phases ?? [plan.target];
  fact(facts, phases.length > 1 ? 'Targets by phase' : 'Evaluation target', phases.length ? phases.map(percent).join(' → ') : 'Instant funding');
  const lossLabel = { closed: 'Closed-balance trailing loss limit', eod: 'End-of-day trailing loss limit', intraday: 'Intraday trailing loss limit' }[plan.trailing] || 'Static loss limit';
  fact(facts, lossLabel, percent(plan.staticLoss));
  const fundedLoss = plan.fundedStaticLoss ?? plan.fundedFloor;
  if (Number.isFinite(fundedLoss) && fundedLoss !== plan.staticLoss) fact(facts, 'Funded loss limit', percent(fundedLoss));
  if (plan.publishedStaticLoss) fact(facts, 'Published alternative loss limit', percent(plan.publishedStaticLoss));
  const dailyMode = { soft: 'daily pause', hard: 'account breach' }[plan.dailyMode] || plan.dailyMode;
  fact(facts, 'Daily loss limit', plan.dailyLoss ? `${percent(plan.dailyLoss)}${dailyMode ? ` · ${dailyMode}` : ''}` : 'None');
  if (Number.isFinite(plan.fundedDailyLoss) && plan.fundedDailyLoss !== plan.dailyLoss) fact(facts, 'Funded daily loss limit', percent(plan.fundedDailyLoss));
  if (plan.dailyLoss && plan.resetLabel) fact(facts, 'Daily reset', plan.resetLabel);
  fact(facts, 'Trader’s payout split', percent(plan.split));
  const gross = Math.max(plan.payoutGross ?? 0, (plan.payoutMinPct ?? 0) * plan.capital);
  if (gross > 0) fact(facts, 'Minimum gross payout', cash(gross));
  if (plan.payoutEligibilityPct) fact(facts, 'New profit for payout eligibility', percent(plan.payoutEligibilityPct));
  if (plan.consistency) fact(facts, 'Evaluation best day limit', percent(plan.consistency));
  if (plan.fundedConsistency) fact(facts, 'Funded best day limit', percent(plan.fundedConsistency));
  fact(facts, 'Commission per side', Number.isFinite(plan.feeBps) ? `${quantity(plan.feeBps)} bps` : '—');
  if (Number.isFinite(plan.hourlyBps) && plan.hourlyBps > 0) fact(facts, 'Fixed carry per hour', `${quantity(plan.hourlyBps)} bps`);
  if (Number.isFinite(plan.leverage)) fact(facts, 'Modeled leverage ceiling', `${quantity(plan.leverage)}×`);
  if (Number.isFinite(plan.fundedLeverage) && plan.fundedLeverage !== plan.leverage) fact(facts, 'Funded leverage ceiling', `${quantity(plan.fundedLeverage)}×`);
  if (plan.payoutMode) {
    const payout = plan.payoutFraction && plan.payoutFraction !== 1 ? `${percent(plan.payoutFraction)} of eligible profit before the split`
      : plan.payoutMode === 'all' ? 'Full eligible profit' : `Partial, retaining up to ${percent(policy.reserve)} of starting balance in profit`;
    fact(facts, 'Modeled withdrawal', payout);
  }
  if (plan.dailyProfitCap) fact(facts, 'Daily profit cap', `${percent(plan.dailyProfitCap)} · ${plan.dailyProfitCapStage === 'funded' ? 'funded' : 'all stages'}`);
  if (plan.raiseFloorAfterPayout || plan.postPayoutFloor !== undefined) fact(facts, 'Floor after first payout', percent(1 + (plan.postPayoutFloor ?? 0)) + ' of starting balance');
  if (plan.payoutWaitDays > 0) fact(facts, 'Modeled payout wait', `${quantity(plan.payoutWaitDays)} trading day${plan.payoutWaitDays === 1 ? '' : 's'}`);
  rules.append(facts);

  const notes = Array.isArray(plan.notes) ? plan.notes : [plan.notes];
  const noteList = element('ul', undefined, 'notes');
  if (plan.promotion) noteList.append(element('li', plan.promotion.terms));
  for (const note of notes.filter(Boolean)) noteList.append(element('li', note));
  if (noteList.childElementCount) rules.append(noteList);
  const sources = element('ul', undefined, 'sources');
  sources.setAttribute('aria-label', 'Provider rule sources');
  const links = [...(plan.sources || [])];
  if (plan.promotion) links.push({ label: `${plan.promotion.code} offer`, url: plan.promotion.source });
  if (plan.firstOrder) links.push({ label: `${plan.firstOrder.code} first-order quote`, url: plan.firstOrder.source });
  if (plan.bundle) links.push({ label: 'MAX4 bundle terms', url: plan.bundle.source });
  for (const source of links) {
    if (!/^https:\/\//i.test(source.url)) continue;
    const item = element('li');
    const link = element('a', source.label);
    link.href = source.url;
    item.append(link);
    sources.append(item);
  }
  if (sources.childElementCount) rules.append(sources);
  return rules;
}

function renderSystem(policy, plan, model) {
  const system = element('div', undefined, 'panel system');
  system.append(element('h3', 'Selected trading settings'));
  const facts = element('dl', undefined, 'facts');
  fact(facts, 'Alert engine', policy.engine === 'Both' ? 'Both alert engines' : policy.engine);
  fact(facts, 'Entry window (New York)', policy.windowLabel);
  fact(facts, 'Entries per session', quantity(policy.entries));
  const instant = plan.phases?.length === 0;
  const risk = instant ? policy.risk.slice(1) : policy.risk;
  if (policy.geometry === 'multiples') {
    const targets = instant ? policy.multiples.slice(1) : policy.multiples;
    fact(facts, 'Stop', 'Funded signal stop distance');
    fact(facts, instant ? 'Funded target' : 'Eval / funded targets', targets.map((multiple) => `${multiple}R`).join(' / '));
  } else if (policy.geometry) {
    fact(facts, 'Stop and target in both phases', geometryNames[policy.geometry]);
  } else {
    fact(facts, 'Stop', `${quantity(model.stop)} points`);
    const targets = instant ? policy.targets.slice(1) : policy.targets;
    fact(facts, instant ? 'Funded profit target per trade' : 'Eval / funded profit targets per trade', targets.map(target => `${quantity(target)} pts`).join(' / '));
  }
  fact(facts, instant ? 'Funded risk per entry' : 'Eval / funded risk per entry', risk.map(percent).join(' / '));
  fact(facts, 'Risk cap vs room to breach', policy.guard ? percent(policy.guard) : 'No guard');
  if (policy.dailyPause) fact(facts, 'Voluntary session stop', 'Pause entries after a closed loss of 1R');
  if (plan.payoutMode !== 'all') fact(facts, 'Payout cushion target', percent(policy.reserve));
  system.append(facts);
  return system;
}

function renderVariants(row, streamAudits) {
  const showForward = Number.isFinite(row.variants?.[0]?.forwardEv);
  const audits = new Map((streamAudits ?? []).filter(audit => audit.variants).map(audit => [audit.engine, audit]));
  const section = element('details', undefined, 'extra panel variants');
  section.append(element('summary', `Results for ${quantity(row.variants.length)} priced configurations`));
  section.append(element('p', showForward
    ? 'Each strategy was frozen before the forward test. The table sorts by observed forward EV. The highlighted build was the selection-window winner.'
    : 'Each row shows that configuration’s best calibration settings. Forward results for the selected build appear above.', 'note'));
  const engine = element('select');
  const engineLabel = element('label', 'Signal fit ');
  engineLabel.hidden = !audits.size;
  engine.append(new Option('Mixed G1/V2', 'Both'), ...[...audits.keys()].map(value => new Option(`${value} only`, value)));
  engineLabel.append(engine);
  const search = element('input');
  search.type = 'search';
  search.placeholder = 'Filter plans, sizes or codes';
  search.setAttribute('aria-label', `Filter ${row.plan.firm} configurations`);
  const controls = element('div', undefined, 'variant-controls');
  const container = element('div');
  controls.append(engineLabel, search);
  section.append(controls, container);
  function fillTable() {
    const audit = audits.get(engine.value);
    const selected = audit?.winners.find(item => item.firmId === row.id)?.id ?? row.plan.id;
    const variants = row.variants.map(variant => ({ variant, result: audit?.variants[variant.id] ?? variant }));
    const ranking = entry => showForward ? entry.result.forwardEv : entry.result.selectionEv;
    variants.sort((a, b) => ranking(b) - ranking(a) || a.variant.plan.localeCompare(b.variant.plan));
    const metrics = audit ? ['Forward EV', 'Stress EV', 'Ordered mean', 'Full ordered net']
      : showForward ? ['Calibration EV', 'Forward EV', 'Stress EV'] : ['Calibration EV'];
    const { wrapper, body } = tableSection('Configuration replay results', ['Plan', 'Account size', 'Fee', ...metrics, 'Selected style']);
    for (const { variant, result } of variants) {
      const line = body.insertRow();
      const heading = element('th', variant.plan);
      heading.scope = 'row';
      line.append(heading);
      if (variant.id === selected) {
        line.className = 'winner';
        heading.append(element('span', ' (selected)', 'visually-hidden'));
      }
      line.insertCell().textContent = cash(variant.capital);
      const fee = line.insertCell();
      fee.textContent = variant.code ? `${cash(variant.fee)} with ${variant.code} · ${cash(variant.listFee)} list` : cash(variant.fee);
      const alternate = (amount) => signedCash(result.forwardEv + variant.fee - amount);
      if (variant.firstOrder) fee.append(element('p', `${cash(variant.firstOrder.fee)} with ${variant.firstOrder.code} on first order · ${alternate(variant.firstOrder.fee)} EV`, 'note'));
      if (Number.isFinite(variant.eligibleFee)) fee.append(element('p', `${cash(variant.eligibleFee)} with SMART on eligible 25% orders · ${alternate(variant.eligibleFee)} EV`, 'note'));
      if (variant.bundle) fee.append(element('p', `${cash(variant.bundle.fee)} each with MAX4 · ${alternate(variant.bundle.fee)} EV each`, 'note'));
      const outcomes = audit ? [result.forwardEv, result.stressEv, result.orderedEv, result.actualNet]
        : showForward ? [result.selectionEv, result.forwardEv, result.stressEv] : [result.selectionEv];
      for (const outcome of outcomes) {
        const cell = line.insertCell();
        cell.textContent = signedCash(outcome);
        cell.className = trend(outcome);
      }
      line.insertCell().textContent = result.policyLabel;
    }
    container.replaceChildren(wrapper);
    filterTable();
  }
  function filterTable() {
    const filter = search.value.trim().toLowerCase();
    for (const line of container.querySelectorAll('tbody tr')) line.hidden = !line.textContent.toLowerCase().includes(filter);
  }
  engine.addEventListener('change', fillTable);
  search.addEventListener('input', filterTable);
  fillTable();
  return section;
}

function renderDetail(row, model, streamAudits) {
  const { plan, policy } = row;
  const header = element('header', undefined, 'detail-head');
  const heading = element('h2', plan.firm);
  heading.id = 'firm-title';
  heading.tabIndex = -1;
  header.append(heading, element('p', `${model.custom ? 'Calibration pick · ' : ''}${plan.plan} · ${plan.instrument}`));
  const deck = element('div', undefined, 'deck');
  deck.append(renderRules(plan, policy));
  const replay = element('div', undefined, 'panel');
  replay.append(element('h3', 'Forward replay comparison'));
  replay.append(comparison('Forward simulated account results', ['Selected build', 'Cost stress', model.fundedGeometry ? 'Fixed funded-signal bracket' : 'Original $5K'], scenarioRows([row.base, row.stress, row.baseline])));
  if (model.fundedGeometry) replay.append(element('p', `Same build at list price ${signedCash(row.listEv)} EV per purchase.`, 'note'));
  if (row.base.extraFee > 0) replay.append(element('p', `Average conditional extension cost ${cash(row.base.extraFee)} per purchase.`, 'note'));
  replay.append(element('p', `Selected build’s calibration EV ${signedCash(row.selection.ev)} per purchase.`, 'note'));
  if (row.bestObserved?.id && row.bestObserved.id !== plan.id) {
    replay.append(element('p', `Best observed across all this firm’s builds: ${row.bestObserved.plan}, ${signedCash(row.bestObserved.forwardEv)} forward EV and ${signedCash(row.bestObserved.stressEv)} with cost stress.`, 'note'));
    replay.append(element('p', row.bestObserved.policyLabel, 'note'));
  }
  if (row.bestObserved?.ordered) {
    const {
      ordered, actual, cash: averageCash, payout, payoutCashIfPaid, fee, extraFee, forwardEv, firstOrder, firstOrderEv, marketLeverage,
    } = row.bestObserved;
    replay.append(element('p', `Best observed build cash math per purchase: ${percent(payout)} payout rate × ${cash(payoutCashIfPaid)} cash when paid ≈ ${cash(averageCash)} average cash. After ${cash(fee)} entry fee and ${cash(extraFee)} average extra fees, EV is ${signedCash(forwardEv)}.`, 'note'));
    replay.append(element('p', `The overlapping ordered windows averaged ${signedCash(ordered.ev)}. One purchase on the full ordered period netted ${signedCash(actual.net)}.`, 'note'));
    if (firstOrder) replay.append(element('p', `First-order quote: ${cash(firstOrder.fee)} with ${firstOrder.code} changes the modeled EV to ${signedCash(firstOrderEv)}.`, 'note'));
    if (marketLeverage) replay.append(element('p', `At the published NAS100 market maximum of ${marketLeverage.limit}×, the same build and settings returned ${signedCash(marketLeverage.ev)} EV. The ranking uses the checkout catalog’s 5× field.`, 'note'));
  }
  deck.append(replay);
  const details = byId('firm-details');
  details.replaceChildren(header, renderSystem(policy, plan, model), deck);

  if (row.comparisons?.length) {
    const panel = element('div', undefined, 'panel holdout');
    panel.append(element('h3', 'Geometry and signal comparisons'));
    panel.append(comparison('Same plan and risk settings', ['Forward EV'], row.comparisons.map(entry => [entry.label, signedCash(entry.ev)])));
    details.append(panel);
  }

  if (row.alternatives?.length) {
    const options = element('div', undefined, 'panel holdout');
    options.append(element('h3', 'Same system with different terms'));
    const comparisons = [
      [`${plan.plan} (selected)`, cash(plan.fee), signedCash(row.base.ev), signedCash(row.stress.ev)],
      ...row.alternatives.map(offer => [offer.plan, cash(offer.fee), signedCash(offer.ev), signedCash(offer.stressEv)]),
    ];
    options.append(comparison('Same trading system under alternate terms', ['Purchase fee', 'Forward EV', 'Stress EV'], comparisons));
    details.append(options);
  }

  if (row?.holdout) {
    const holdout = element('div', undefined, 'panel holdout');
    holdout.append(element('h3', 'Chronological replay'), element('p', `${dateText(model.holdoutStart)} to ${dateText(model.holdoutEnd)} · One purchase, original session order`, 'muted note'));
    const facts = element('dl', undefined, 'facts');
    const status = String(row.holdout.status ?? '—').replace(/[-_]/g, ' ');
    fact(facts, 'Outcome', status.charAt(0).toUpperCase() + status.slice(1));
    if (plan.phases?.length !== 0) fact(facts, 'Evaluation passed', row.holdout.passed ? 'Yes' : 'No');
    fact(facts, 'Trades', quantity(row.holdout.trades));
    fact(facts, 'Cash received', cash(row.holdout.cash));
    fact(facts, 'Net after fees', signedCash(row.holdout.net), trend(row.holdout.net));
    if (row.recent) fact(facts, `Fresh start ${dateText(model.recentStart)} to ${dateText(model.recentEnd)}`, `${signedCash(row.recent.net)} · ${quantity(row.recent.trades)} trades`, trend(row.recent.net));
    holdout.append(facts);
    details.append(holdout);
  }
  if (row.variants?.length) details.append(renderVariants(row, streamAudits));
  if (row.quotes?.length) {
    const panel = element('details', undefined, 'extra panel variants');
    panel.append(element('summary', `${quantity(row.quotes.length)} custom setups awaiting a price`));
    panel.append(element('p', 'Each row uses its own calibrated strategy. The forward fee ceiling is the largest checkout price the replay would support before EV falls below zero.', 'note'));
    const { wrapper, body } = tableSection('Setup break-even fees', ['Plan', 'Base fee ceiling', 'Stress fee ceiling', 'Best settings']);
    for (const quote of row.quotes) {
      const line = body.insertRow();
      const title = element('th');
      title.scope = 'row';
      const link = element('a', quote.name);
      link.href = quote.url;
      title.append(link);
      line.append(title);
      line.insertCell().textContent = cash(Math.max(0, quote.maxFee));
      line.insertCell().textContent = cash(Math.max(0, quote.stressMaxFee));
      line.insertCell().textContent = quote.policyLabel;
    }
    panel.append(wrapper);
    details.append(panel);
  }
}

function renderVest(vest) {
  byId('tape').hidden = true;
  if (!vest?.base || !vest?.proxy) return;
  byId('tape').hidden = false;
  byId('vest').replaceChildren(
    element('p', `${dateText(vest.start)} to ${dateText(vest.end)} · ${quantity(vest.signals)} matched signals over ${quantity(vest.days)} shared sessions`, 'note'),
    element('p', `${quantity(vest.horizon)} sessions per trial. Both replays apply the same Vest rules to the same signals. This matched-date comparison is separate from the forward ranking.`, 'note'),
    comparison('Vest exchange tape and CME execution proxy', ['Vest tape', 'CME proxy'], scenarioRows([vest.base, vest.proxy]))
  );
}

function renderMethods(asOf, model) {
  const snapshot = byId('snapshot');
  snapshot.replaceChildren();
  fact(snapshot, 'Rules checked', dateText(asOf));
  fact(snapshot, 'Forward alert sample', `${quantity(model.holdoutDays)} sessions · ${quantity(model.holdoutSignals)} signals`);
  fact(snapshot, 'Configurations screened', model.quoteVariants ? `${quantity(model.variants)} priced · ${quantity(model.quoteVariants)} fee ceilings` : quantity(model.variants));
  fact(snapshot, 'Sessions per forward trial', quantity(model.horizon));
  byId('strategy').textContent = model.fundedGeometry
    ? `Both evaluation and funded phases take G1 funded NF and ONF rows and V2 funded-book signals inside the tested daytime entry windows. The optimizer screens ${quantity(model.policies)} combinations across native stop and target prices, native distances from the fill, and V2's adaptive 4R/5R geometry. G1 keeps its native distances in the adaptive model. The fixed control uses a 25-point stop and 38.25/57-point targets on the same funded alerts, entry window, risk and plan. Entries are priced at the first complete minute available after the signal.`
    : `The system screens ${quantity(model.policies)} combinations of alert engines, entry windows, targets, risk, session entry limits, drawdown guards and payout cushions. Each trade uses a ${quantity(model.stop)}-point stop. Position size is limited by modeled leverage and the build’s risk settings.`;
  byId('calibration').textContent = `The historical screen uses ${dateText(model.trainingStart)} to ${dateText(model.trainingEnd)} (${quantity(model.trainingDays)} sessions). Each firm’s build is selected by net cash EV on the later calibration window, ${dateText(model.selectionStart)} to ${dateText(model.selectionEnd)} (${quantity(model.selectionDays)} sessions). Those builds stay fixed for the forward test on ${dateText(model.holdoutStart)} to ${dateText(model.holdoutEnd)} (${quantity(model.holdoutDays)} sessions, including ${quantity(model.holdoutV2Only)} with V2 alerts only). The forward ranking resamples ${quantity(model.blockSize)}-session blocks from these same observed days into ${quantity(model.trials)} hypothetical paths. The chronological replay runs the tape once in its original order.`;
  byId('stress').textContent = `Net EV is average simulated trader cash settled within the trial minus the purchase fee. Each comparison uses the same forward paths and horizon. Cost stress adds ${quantity(model.stressSlip)} points per completed trade and ${quantity(model.stressFundingBps)} bps/hour of funding cost.`;
  if (model.fundedGeometry) {
    if (model.custom) byId('calibration').append(` The screen carries the top ${model.shortlist} training styles per account into calibration and freezes one before forward testing.`);
    byId('calibration').append(` The forward tape contains ${model.forwardG1} G1 funded records and ${model.forwardV2} V2 logged alerts matched to funded geometry using available bars.`);
    if (model.recentDays) byId('calibration').append(` The ${model.recentDays} newer sessions from ${dateText(model.recentStart)} to ${dateText(model.recentEnd)} also have their own chronological check. Later contract-roll days are outside this sample.`);
    if (model.custom) byId('strategy').append(' The expanded grid also tests independent evaluation and funded reward-to-risk targets, position risk, and a voluntary daily pause.');
    byId('stress').append(` Discount estimates use publicly advertised or affiliate-quoted rates checked ${dateText(asOf)}. Sign-in, plan eligibility and the final checkout total can change the amount.`);
  }
}

function renderExclusions(excluded, rows) {
  byId('exclusions').hidden = true;
  const list = byId('excluded-plans');
  list.replaceChildren();
  if (!excluded?.length) return;
  byId('exclusions').hidden = false;
  const names = new Map(rows.map(({ id, plan }) => [id, plan.firm]));
  for (const item of excluded) {
    const line = element('li');
    line.append(element('strong', `${names.get(item.firmId) || item.firmId} · ${item.plan}. `), document.createTextNode(item.exclusion));
    list.append(line);
  }
}

function renderAudit(result, rows) {
  const { basic, streamAudits } = result;
  const math = byId('ev-math');
  math.hidden = !basic;
  byId('signal-audit').hidden = !streamAudits?.length;
  byId('code-audit').hidden = !basic;
  if (!basic) return;
  const heading = element('h2', 'Basic EV math');
  heading.id = 'ev-math-title';
  math.replaceChildren(
    heading,
    element('p', 'Cash EV = payout probability × average total cash when paid − purchase fee − average extra fees.', 'note'),
    element('p', 'Trade EV = win rate × average net win − loss rate × average net loss. R is the planned risk per trade.', 'note'),
    comparison('Basic forward trade expectancy', ['Trades', 'Wins', 'Break-even win rate', 'Net R per trade'], basic.trade.map(sample => [
      `${sample.multiple}R target`, quantity(sample.count), percent(sample.winRate), percent(sample.breakeven), quantity(sample.evR),
    ])),
    element('p', 'Mixed G1/V2 funded signals, 09:30–11:30 New York time, up to three sequential trades per session, after a 0.25-bps-per-side reference commission. This checks the signals before firm rules and purchase fees.', 'note'),
  );
  const covered = byId('code-audit-body');
  covered.replaceChildren(
    element('p', 'A priced configuration can have a list price, a recurring code, or a first-order offer. Code eligibility and the amount actually charged depend on checkout.', 'note'),
    comparison('Public code coverage', ['Priced', 'Recurring-code estimate', 'First-order quote', 'Other eligible offer'], rows.map(({ plan, coverage, variants }) => [
      plan.firm, quantity(coverage.prices), quantity(coverage.recurringCodes), quantity(coverage.firstOrderQuotes),
      quantity(variants.filter(variant => variant.eligibleFee || variant.bundle).length),
    ])),
  );
  if (streamAudits?.length) {
    const target = byId('signal-audit-body');
    const columns = ['Selection', 'Selected style', '15-session sampled EV', 'Cost stress', 'Ordered-window mean', 'Full chronological net'];
    const firms = new Map(rows.map(({ id, plan }) => [id, plan.firm]));
    const counts = streamAudits.map(({ engine, variants }) => {
      const scores = Object.values(variants);
      const positive = key => quantity(scores.filter(score => score[key] > 0).length);
      return [engine, quantity(scores.length), positive('forwardEv'), positive('orderedEv'), positive('actualNet')];
    });
    const lines = streamAudits.flatMap(({ engine, winners, anchors, bestObserved = [] }) => {
      const shown = new Map();
      for (const [source, group] of [['Calibration pick', winners], ['Highest sampled EV', bestObserved], ['Reference build', anchors]]) {
        for (const item of group) if (!shown.has(item.id)) shown.set(item.id, { item, source });
      }
      return [...shown.values()].map(({ item, source }) => {
        const { windowLabel, geometry, multiples, risk, entries, dailyPause } = item.policy;
        const targets = multiples ? multiples.map(value => `${value}R`).join(' / ') : geometryNames[geometry];
        const style = `${windowLabel} ET · ${targets} · ${risk.map(percent).join(' / ')} risk · ${entries} max${dailyPause ? ' · pause after 1R loss' : ''}`;
        return [
          `${engine} · ${firms.get(item.firmId)} ${item.name}`, source, style, signedCash(item.forward.ev), signedCash(item.stress.ev),
          signedCash(item.ordered.ev), signedCash(item.actual.net),
        ];
      });
    });
    target.replaceChildren(
      element('p', `Each engine has one historically selected style per account. Calibration picks were chosen before the forward dates. Highest sampled EV is identified after the forward replay. The full results are in each firm's configuration table.`, 'note'),
      comparison('Configurations above break-even', ['Tested', 'Positive sampled EV', 'Positive ordered mean', 'Positive full replay'], counts),
      element('p', `Paired targets and risks are evaluation / funded. Instant accounts use funded settings. Sampled EV draws 5-day blocks. The ordered mean uses ${basic.orderedWindows} overlapping 15-session windows. Full chronological net replays all forward sessions once.`, 'note'),
      comparison('Independent funded signal fits', columns, lines),
    );
  }
}

async function readJson(path) {
  const response = await fetch(path);
  if (!response.ok) throw new Error(`Could not load ${path} (${response.status})`);
  return response.json();
}

function rankPrograms(data) {
  const goal = byId('cash-goal').valueAsNumber;
  const pricing = byId('program-pricing').value;
  const { accountEV } = globalThis.PerpsProgramMath;
  const order = (left, right) => (right.score.ev ?? -Infinity) - (left.score.ev ?? -Infinity)
    || (right.daily.ev ?? -Infinity) - (left.daily.ev ?? -Infinity)
    || left.score.fee - right.score.fee || left.plan.plan.localeCompare(right.plan.plan);
  const rows = data.firms.map(firm => {
    const programs = firm.programs.map(plan => ({
      plan, score: accountEV(plan, goal, pricing), daily: accountEV(plan, goal, pricing, 'daily'),
    })).sort(order);
    return { ...firm, programs, leader: programs.find(({ score }) => score.ev !== null) };
  });
  return { ...data, rows, goal };
}

function renderProgramLeaders(data) {
  byId('program-leaders').replaceChildren(...data.rows.map(({ id, name, leader }) => {
    const card = element('article', undefined, 'card');
    const title = element('h3');
    const link = element('a', name);
    link.href = `#firm-${id}`;
    link.dataset.firm = id;
    title.append(link);
    card.append(title, element('p', leader?.plan.plan ?? 'No plan at this cash goal'));
    if (leader) {
      const { score } = leader;
      const headline = element('dl', undefined, 'metric');
      field(headline, 'First-payout EV', signedCash(score.ev), trend(score.ev));
      const facts = element('dl');
      field(facts, 'Checkout', cash(score.fee));
      field(facts, 'Payout odds', percent(score.paidProbability));
      field(facts, 'Break-even odds', percent(score.breakEven));
      card.append(headline, facts);
    }
    return card;
  }));
  const total = data.rows.reduce((count, row) => count + row.programs.length, 0);
  byId('program-summary').textContent = `${quantity(total)} configurations across ${quantity(data.rows.length)} firms. One ${cash(data.goal)} payout in trader cash per attempt.`;
  byId('program-coverage').textContent = `Public quotes checked ${dateText(data.asOf)}. Code eligibility can vary at checkout. ${quantity(data.extensionVariants)} optional MyFundedPerps extension policies and ${quantity(data.excluded.length)} unavailable plans sit outside the first-purchase ranking.`;
}

function renderProgramDetail({ name, programs, leader }, goal) {
  const header = element('div', undefined, 'detail-head');
  const title = element('h2', name);
  title.id = 'program-firm-title';
  title.tabIndex = -1;
  header.append(title, element('p', `${quantity(programs.length)} checkout configurations`));
  const detail = byId('program-details');
  detail.replaceChildren(header);
  if (leader) {
    const { plan, score } = leader;
    const math = `${percent(score.paidProbability)} × ${cash(goal)} − ${cash(score.fee)} = ${signedCash(score.ev)}.`;
    detail.append(element('p', `${plan.plan}. ${math}`, 'note'));
  }
  const search = element('input');
  search.type = 'search';
  search.placeholder = 'Filter plans, rules or codes';
  search.setAttribute('aria-label', `Filter ${name} programs`);
  const controls = element('div', undefined, 'variant-controls');
  controls.append(search);
  detail.append(controls);
  const { wrapper, body } = tableSection(`${name} program EV`, [
    'Program', 'Targets and rules', 'Checkout', 'Pass odds', 'Payout odds', 'Break-even', 'EV', 'Daily-floor EV',
  ]);
  for (const { plan, score, daily } of programs) {
    const row = body.insertRow();
    const label = element('th', plan.plan);
    label.scope = 'row';
    row.append(label);
    if (leader?.plan.id === plan.id) row.className = 'winner';
    const rules = row.insertCell();
    const targets = plan.phases ?? [plan.target];
    const terms = [targets.length ? `Eval ${targets.map(percent).join(' → ')}` : 'Instant', `${cash(score.fundedLossRoom)} funded loss room`];
    if (score.fundedHardDaily) terms.push(`${cash(score.fundedHardDaily)} hard daily room`);
    if (plan.dailyMode === 'soft') terms.push('Daily pause');
    if (plan.trailing || plan.fundedTrailing) terms.push('Trailing loss');
    terms.push(`${percent(plan.split)} cash split`);
    rules.textContent = terms.join(' · ');
    const more = [];
    if (score.minimumCash) more.push(`Min. cash ${cash(score.minimumCash)}`);
    if (score.evalDays > 1) more.push(`Eval ≥ ${quantity(score.evalDays)} days`);
    if (score.fundedDays > 1) more.push(`Funded ≥ ${quantity(score.fundedDays)} days`);
    if (score.approvalDays) more.push(`Modeled payout wait ${quantity(score.approvalDays)}d`);
    if (Number.isFinite(score.requiredProfit)) more.push(`Funded profit needed ${cash(score.requiredProfit)}`);
    if (more.length) rules.append(element('p', more.join(' · '), 'note'));
    if (plan.url?.startsWith('https://')) {
      const link = element('a', 'Rules');
      link.href = plan.url;
      rules.append(link);
    }
    const fee = row.insertCell();
    fee.textContent = score.code ? `${cash(score.fee)} · ${score.code}` : cash(score.fee);
    if (plan.bundle) fee.append(element('p', `${plan.bundle.code} ${cash(plan.bundle.total)} for four · ${cash(plan.bundle.fee)} each`, 'note'));
    row.insertCell().textContent = percent(score.passProbability);
    row.insertCell().textContent = percent(score.paidProbability);
    row.insertCell().textContent = percent(score.breakEven);
    const ev = row.insertCell();
    ev.textContent = score.ev === null
      ? goal < score.minimumCash ? 'Cash goal below minimum' : 'Cash goal above cap'
      : signedCash(score.ev);
    ev.className = trend(score.ev);
    row.insertCell().textContent = signedCash(daily.ev);
  }
  search.addEventListener('input', () => {
    const query = search.value.trim().toLowerCase();
    for (const row of body.rows) row.hidden = !row.textContent.toLowerCase().includes(query);
  });
  detail.append(wrapper);
}

function renderMathPickBacktest({ model, rows }) {
  const body = byId('math-pick-backtest-body');
  const title = ({ name, engine }) => `${name} · ${engine}`;
  const stage = ({ status }) => status.charAt(0).toUpperCase() + status.slice(1);
  const settings = ({ policy }) => {
    const geometry = policy.engine === 'G1' ? 'Posted bracket' : '4R / 5R recovery';
    const guard = policy.guard ? ` · ${percent(policy.guard)} guard` : '';
    const pause = policy.dailyPause ? ' · 1R pause' : '';
    return `${policy.windowLabel} ET · ${geometry} · ${policy.risk.map(percent).join(' / ')} risk · ${policy.entries} max${guard}${pause}`;
  };
  const pairs = [...rows].sort((a, b) => a.firmId.localeCompare(b.firmId) || a.engine.localeCompare(b.engine));
  const ruleLinks = [
    ['Tradeify Limitless', 'https://help.tradeifyperps.co/en/articles/18320034-the-limitless-plan-guide'],
    ['MyFundedPerps Select', 'https://myfundedperpetuals.com/faq'],
    ['E8 Pro Perpetual v2', 'https://e8markets.com/e8-pro?market=perpetual'],
    ['Propr Classic', 'https://www.propr.xyz/rules'],
    ['Vest Instant', 'https://docs.vestmarkets.com/vest-capital/claiming-profit'],
  ];
  body.replaceChildren(
    element('p', `Frozen picks at the ${cash(model.firstCash)} cash goal. The ${quantity(model.days)} forward sessions from ${dateText(model.forwardStart)} to ${dateText(model.forwardEnd)} use ${model.recordedAlerts.G1} logged G1 and ${model.recordedAlerts.V2} matched V2 funded alerts. Each account uses one engine in both phases.`, 'note'),
    comparison('Full account backtest', ['Fixed program', 'Checkout', 'Chronological outcome', 'Paid cash', 'Chronological net', 'Sampled pass rate', 'Sampled payout rate', 'Sampled net EV', `First ${cash(model.firstCash)} EV`], pairs.map(row => [
      title(row), row.program, `${cash(row.fee)} · ${row.code}`, stage(row.lifecycle.actual), cash(row.lifecycle.actual.cash), signedCash(row.lifecycle.actual.net),
      row.constraints.evalTarget === null ? 'Instant' : percent(row.lifecycle.sampled.pass), percent(row.lifecycle.sampled.payout),
      signedCash(row.lifecycle.sampled.ev), signedCash(row.firstTarget.sampled.ev),
    ])),
    element('p', `Sampled EV uses ${quantity(model.trials)} five-session block resamples, each ${model.days} sessions long. Net deducts the checkout fee. The first-payout column waits for one settled claim of at least ${cash(model.firstCash)} and stops there. Other results apply each program’s eligible payout policy.`, 'note'),
    element('h3', 'Starting already funded', 'holdout'),
    element('p', 'These runs start on a fresh funded account with the same frozen settings. Cash here measures the funded phase on its own.', 'note'),
    comparison('Funded-phase check', ['Chronological trades', 'Chronological cash', 'Mean cash', 'Payout rate'], pairs.map(row => [
      title(row), quantity(row.fundedOnly.actual.fundedTrades), cash(row.fundedOnly.actual.cash), cash(row.fundedOnly.sampled.cash), percent(row.fundedOnly.sampled.payout),
    ])),
    element('h3', 'Frozen trading settings', 'holdout'),
    element('p', `Training ended ${dateText(model.trainEnd)}. Sizing and windows were selected through ${dateText(model.selectionEnd)} and held fixed. Paired risk values apply to evaluation / funded. Partial payouts can retain a voluntary buffer.`, 'note'),
    comparison('Signal geometry and sizing', ['Policy', 'Eval trades', 'Funded trades', 'Cost-stress EV'], pairs.map(row => [
      title(row), settings(row), quantity(row.lifecycle.actual.evalTrades), quantity(row.lifecycle.actual.fundedTrades), signedCash(row.lifecycle.stress.ev),
    ])),
    element('h3', 'Loss limits and first-claim rules', 'holdout'),
    comparison('Provider rules used in the backtest', ['Static loss room', 'Daily loss room', 'Reset', 'First-claim rules'], pairs.filter(({ engine }) => engine === 'G1').map(({ name, constraints }) => {
      const { capital, static: overall, daily, dailyMode, reset, minGross, payoutFraction, split, dailyProfitCap, payoutEligibility } = constraints;
      const terms = [`${percent(split)} cash split`];
      if (minGross) terms.push(`${cash(minGross)} minimum gross`);
      if (payoutFraction !== 1) terms.push(`${percent(payoutFraction)} of eligible profit requestable`);
      if (payoutEligibility) terms.push(`${cash(payoutEligibility * capital)} new profit gate`);
      if (dailyProfitCap) terms.push(`${cash(dailyProfitCap * capital)} funded daily profit cap`);
      return [
        name, cash(overall * capital), daily ? `${cash(daily * capital)} · ${dailyMode === 'soft' ? 'pause' : 'breach'}` : 'None',
        daily ? reset : '—', terms.join(' · '),
      ];
    })),
    element('p', 'Fills use one-minute CME Nasdaq futures as the venue price proxy. Funding activation and approved payouts are booked at the next observed trading session. Discretionary news review and exact venue fills are outside this replay.', 'note'),
  );
  const sources = element('ul', undefined, 'sources');
  for (const [name, url] of ruleLinks) {
    const item = element('li');
    const link = element('a', name);
    link.href = url;
    item.append(link);
    sources.append(item);
  }
  body.append(sources);
  const matched = pairs.filter(({ matched }) => matched);
  if (matched.length) {
    const tape = matched[0].matched;
    body.append(
      element('h3', 'Vest matched-price check', 'holdout'),
      element('p', `${tape.days} forward sessions from ${dateText(tape.start)} to ${dateText(tape.end)} have both feeds. The exact $500 checkout uses its posted 5× leverage.`, 'note'),
      comparison('Vest chronological cash on matched feeds', ['Cash at Vest', 'Cash on CME proxy'], matched.map(row => [
        row.engine, cash(row.matched.venue.actual.cash), cash(row.matched.cme.actual.cash),
      ])),
    );
  }
}

function phaseSettings(policy) {
  if (!policy) return 'Instant funding';
  const target = policy.multiples ?? policy.multiple;
  const bracket = {
    levels: 'posted bracket',
    distances: 'native distances',
    adaptive: '4R / 5R recovery',
  };
  const settings = [
    policy.engine,
    Number.isFinite(target) ? `${quantity(target)}R target` : bracket[policy.geometry],
    `${percent(policy.risk)} risk`,
    policy.windowLabel && `${policy.windowLabel} ET`,
    Number.isFinite(policy.entries) && `max ${quantity(policy.entries)} ${policy.entries === 1 ? 'entry' : 'entries'}`,
    policy.guard && `${percent(policy.guard)} drawdown guard`,
    policy.reserve && `${percent(policy.reserve)} payout reserve`,
    policy.dailyPause && '1R daily pause',
  ];
  return settings.filter(Boolean).join(' · ');
}

function phaseMatchup({ evaluation, funded }) {
  return `${evaluation?.engine ?? 'Instant'} → ${funded.engine}`;
}

function renderPhaseOptimization({ model, rows }) {
  const body = byId('phase-optimization-body');
  const selectedSettings = comparison('Calibration-selected phase settings', ['Evaluation', 'Funded', 'Checkout'], rows.map(row => [
    [row.name, row.program].filter(Boolean).join(' · '), phaseSettings(row.chosen.evaluation), phaseSettings(row.chosen.funded),
    row.code ? `${cash(row.fee)} · ${row.code}` : cash(row.fee),
  ]));
  selectedSettings.classList.add('phase-settings');
  const frozenResults = rows.map(({ name, chosen, native = [] }) => {
    const { sampled, actual, stress, ordered } = chosen.forward;
    const nativeEv = ['G1', 'V2'].map(engine => signedCash(native.find(run => run.engine === engine)?.forward.sampled.ev));
    return [
      name, phaseMatchup(chosen), signedCash(sampled.ev), cash(sampled.cash), signedCash(actual.net),
      signedCash(ordered?.ev), percent(sampled.pass), percent(sampled.payout), signedCash(stress?.ev), nativeEv.join(' / '),
    ];
  });
  const matchups = rows.flatMap(({ name, chosen, matchups }) => {
    const selected = phaseMatchup(chosen);
    const bestForward = matchups.reduce((best, pairing) => Math.max(best, pairing.forward.sampled.ev), -Infinity);
    return matchups.map(pairing => {
      const { sampled, actual } = pairing.forward;
      const label = phaseMatchup(pairing);
      const pick = label === selected ? 'Calibration pick'
        : sampled.ev === bestForward && bestForward > chosen.forward.sampled.ev ? 'Top forward result' : '—';
      return [
        `${name} · ${label}`, pick, phaseSettings(pairing.evaluation), phaseSettings(pairing.funded),
        signedCash(pairing.calibratedEv), signedCash(sampled.ev), signedCash(actual.net), percent(sampled.pass), percent(sampled.payout),
      ];
    });
  });
  const matchupTable = comparison('All tested engine pairings',
    ['Selection', 'Evaluation settings', 'Funded settings', 'Calibration EV', 'Sampled net EV', 'Chronological net', 'Eval pass rate', 'Payout rate'], matchups);
  matchupTable.classList.add('phase-matchups');
  const payoutGoal = model.firstCash ?? 250;
  const fundedNotes = rows.map(({ name, chosen }) => {
    const { sampled, actual } = chosen.fundedOnly;
    return [name, cash(sampled.cash), percent(sampled.payout), cash(actual.cash), percent(chosen.firstTarget.sampled.payout), signedCash(chosen.firstTarget.sampled.ev)];
  });
  body.replaceChildren(
    element('p', `The same five programs use separate settings for evaluation and funding. Settings were chosen using data through ${dateText(model.selectionEnd)} and frozen before the ${quantity(model.days)} forward sessions from ${dateText(model.forwardStart)} to ${dateText(model.forwardEnd)}.`, 'note'),
    element('p', 'Training and calibration used reconstructed alerts. The forward test used recorded or matched live alerts.', 'note'),
    element('p', `The search screened ${quantity(model.standaloneCandidates)} phase settings across the five firms and tested ${quantity(model.pairedCandidates)} combinations of shortlisted settings.`, 'note'),
    selectedSettings,
    element('h3', 'Forward results for the calibration picks', 'holdout'),
    element('p', `Sampled EV averages net cash across ${quantity(model.trials)} forward block resamples. Chronological net uses the original session order. The ${model.orderedHorizon ?? 15}-session mean uses overlapping chronological windows. Net figures count settled cash and deduct the checkout fee.`, 'note'),
    comparison('Forward results for the calibration picks', ['Eval → Funded', 'Sampled net EV', 'Mean cash paid', 'Chronological net', 'Ordered-window mean EV', 'Eval pass rate', 'Payout rate', 'Cost-stress EV', 'Original G1 / V2 EV'], frozenResults),
    element('h3', 'All tested engine pairings', 'holdout'),
    element('p', 'Each pairing was tuned before the forward period. The top forward result was identified after testing on the same period shown.', 'note'),
    matchupTable,
    element('h3', 'Funded phase and first-payout checks', 'holdout'),
    element('p', `Funded-only runs start with a fresh funded account and exclude the fee. The first ${cash(payoutGoal)} columns are full lifecycles that stop after a single settled payout reaches that amount.`, 'note'),
    comparison('Funded phase and first-payout checks', ['Funded-only mean cash', 'Funded-only payout rate', 'Funded-only chronological cash', `First ${cash(payoutGoal)} rate`, `First ${cash(payoutGoal)} EV`], fundedNotes),
    element('p', 'The replay uses each program’s daily-loss and payout rules. Fills use one-minute CME Nasdaq futures as a price proxy. Activation and approved payouts are booked at the next observed session.', 'note'),
  );
  const vest = rows.find(({ firmId }) => firmId === 'vest')?.chosen.matched;
  if (vest) {
    body.append(element('p', `Vest’s frozen funded setup received ${cash(vest.venue.actual.cash)} on Vest prices and ${cash(vest.cme.actual.cash)} on the CME proxy across ${quantity(model.matchedDays)} matched chronological sessions.`, 'note'));
  }
}

function setupMathReport(id, file, render) {
  const panel = byId(id);
  const body = byId(`${id}-body`);
  let pending;
  panel.addEventListener('toggle', async () => {
    if (!panel.open || pending) return;
    body.textContent = 'Loading the backtest…';
    pending = readJson(file);
    try {
      render(await pending);
    } catch (error) {
      pending = null;
      body.textContent = 'The backtest failed to load. Reopen this section to try again.';
      console.error(error);
    }
  });
  return panel;
}

const mathReports = {
  '#phase-optimization': setupMathReport('phase-optimization', 'data/perps-phase-optimization.json', renderPhaseOptimization),
  '#math-pick-backtest': setupMathReport('math-pick-backtest', 'data/perps-math-pick-backtest.json', renderMathPickBacktest),
};

const modeTabs = { math: 'math-mode', funded: 'funded-mode', go: 'go-mode' };
const dataFiles = { math: 'data/perps-programs.json', funded: 'data/perps-funded-geometry.json', go: 'data/perps-optimized.json' };
const pageCache = new Map();
const modeOf = (search) => {
  const signals = new URLSearchParams(search).get('signals');
  return signals === 'go' || signals === 'funded' ? signals : 'math';
};
let visibleMode;
let visibleFirm;
let view;
let navigation = 0;

function selectFirm(scroll) {
  if (!view) return;
  const math = visibleMode === 'math';
  const report = mathReports[location.hash];
  if (math && report) {
    report.open = true;
    if (scroll) report.scrollIntoView();
  }
  const selected = view.rows.find(row => `#firm-${row.id}` === location.hash);
  const row = selected || view.rows[0];
  if (row.id !== visibleFirm) {
    visibleFirm = row.id;
    for (const link of byId(math ? 'program-leaders' : 'firms').querySelectorAll('a')) {
      if (link.dataset.firm === row.id) link.setAttribute('aria-current', 'true');
      else link.removeAttribute('aria-current');
    }
    if (math) renderProgramDetail(row, view.goal);
    else renderDetail(row, view.model, view.streamAudits);
  }
  if (selected && scroll) {
    byId(math ? 'program-firm-title' : 'firm-title').focus({ preventScroll: true });
    byId(math ? 'program-details' : 'firm-details').scrollIntoView();
  }
}

async function showPage(scroll = false) {
  const request = ++navigation;
  const mode = modeOf(location.search);
  if (mode === visibleMode) {
    selectFirm(scroll);
    return;
  }
  try {
    if (!pageCache.has(mode)) {
      pageCache.set(mode, readJson(dataFiles[mode]).catch(error => {
        pageCache.delete(mode);
        throw error;
      }));
    }
    const result = await pageCache.get(mode);
    if (request !== navigation) return;
    for (const id of Object.values(modeTabs)) byId(id).removeAttribute('aria-current');
    byId(modeTabs[mode]).setAttribute('aria-current', 'page');
    const math = mode === 'math';
    byId('program-math').hidden = !math;
    byId('replay-dashboard').hidden = math;
    if (math) {
      view = rankPrograms(result);
      byId('page-description').textContent = 'Choose a program at each firm using fees, drawdown, and payout rules.';
      renderProgramLeaders(view);
    } else {
      const rank = row => row.bestObserved?.forwardEv ?? row.base.ev;
      const rows = [...result.rows].sort((a, b) => rank(b) - rank(a) || a.plan.firm.localeCompare(b.plan.firm));
      view = { ...result, rows };
      const old = mode === 'go';
      byId('page-description').textContent = old
        ? 'Previous comparison using the general G1 and V2 GO stream.'
        : 'Five firms tested with mixed, G1-only, and V2-only funded signals.';
      byId('comparison-title').textContent = old ? 'Forward EV ranking' : 'Mixed G1/V2 forward EV ranking';
      renderCards(rows, result.model.fundedGeometry);
      byId('ranking-summary').textContent = rows.every(row => rank(row) <= 0)
        ? `${result.model.custom ? 'Every historically selected mixed G1/V2 build' : 'Every selected build'} was below break-even in the sampled forward replay.`
        : rows.every(row => row.stress.ev <= 0) ? 'Every selected build had negative EV under the modeled cost stress.' : '';
      renderMethods(result.asOf, result.model);
      renderVest(result.vest);
      renderExclusions(result.excluded, rows);
      renderAudit(result, rows);
    }
    visibleMode = mode;
    visibleFirm = null;
    byId('dashboard').hidden = false;
    byId('status').textContent = '';
    selectFirm(scroll);
  } catch (error) {
    if (request !== navigation) return;
    console.error(error);
    byId('status').textContent = 'The comparison data failed to load. Select a tab to try again.';
  }
}

function plainClick(event) {
  return event.button === 0 && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey;
}

for (const id of Object.values(modeTabs)) {
  byId(id).addEventListener('click', event => {
    if (!plainClick(event)) return;
    event.preventDefault();
    const url = new URL(event.currentTarget.href);
    url.hash = location.hash;
    if (url.href !== location.href) history.pushState(null, '', url);
    showPage();
  });
}
for (const id of ['firms', 'program-leaders']) {
  byId(id).addEventListener('click', event => {
    const link = event.target.closest('a[data-firm]');
    if (!link || !plainClick(event)) return;
    event.preventDefault();
    if (location.hash !== link.hash) history.pushState(null, '', link.hash);
    selectFirm(true);
  });
}
byId('program-controls').addEventListener('submit', event => {
  event.preventDefault();
  if (visibleMode !== 'math') return;
  view = rankPrograms(view);
  renderProgramLeaders(view);
  visibleFirm = null;
  selectFirm(false);
});
window.addEventListener('popstate', () => showPage());
window.addEventListener('hashchange', () => selectFirm(true));
showPage(Boolean(location.hash));
