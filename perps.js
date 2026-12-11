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

function comparison(caption, headings, values) {
  const wrapper = element('div', undefined, 'table-scroll');
  const table = element('table');
  table.append(element('caption', caption, 'visually-hidden'));
  const header = table.createTHead().insertRow();
  for (const label of ['Metric', ...headings]) {
    const column = element('th', label);
    column.scope = 'col';
    header.append(column);
  }
  const body = table.createTBody();
  for (const [label, ...entries] of values) {
    const row = body.insertRow();
    const heading = element('th', label);
    heading.scope = 'row';
    row.append(heading);
    for (const cell of entries) row.insertCell().textContent = cell;
  }
  wrapper.append(table);
  return wrapper;
}

function scenarioRows(scenarios) {
  const metrics = [
    ['Net EV', row => signedCash(row.ev)],
    ['Average cash received', row => cash(row.cash)],
    ['Evaluation passed', row => percent(row.pass)],
    ['Received a payout', row => percent(row.payout)],
    ['Account breached', row => percent(row.breach)],
    ['Account still active', row => percent(row.active)],
    ['Trials net profitable', row => percent(row.profit)],
    ['10th–90th percentile net', row => `${signedCash(row.p10)} to ${signedCash(row.p90)}`]
  ];
  return metrics.map(([label, read]) => [label, ...scenarios.map(read)]);
}

function renderCards(plans, rows) {
  const maxEv = Math.max(1, ...rows.map(row => Math.abs(row.base.ev)));
  byId('firms').replaceChildren(...plans.map(plan => {
    const result = rows.find(row => row.id === plan.id);
    const ev = result?.base.ev;
    const card = element('article', undefined, 'card');
    const header = element('div');
    const heading = element('h3');
    const link = element('a', plan.firm);
    link.href = `#firm-${plan.id}`;
    link.dataset.firm = plan.id;
    heading.append(link);
    header.append(heading, element('p', `${plan.plan} · ${plan.instrument}`));

    const headline = element('dl', undefined, 'metric');
    field(headline, 'Base net EV', signedCash(ev), trend(ev));

    const bar = element('div', undefined, 'bar');
    const fill = element('span', undefined, trend(ev));
    const width = Number.isFinite(ev) ? 50 * Math.abs(ev) / maxEv : 0;
    fill.style.setProperty('--start', `${ev < 0 ? 50 - width : 50}%`);
    fill.style.setProperty('--width', `${width}%`);
    bar.setAttribute('aria-hidden', 'true');
    bar.append(fill);

    const metrics = element('dl');
    field(metrics, 'Stress EV', signedCash(result?.stress.ev), trend(result?.stress.ev));
    field(metrics, 'Pass rate', percent(result?.base.pass));
    field(metrics, 'Payout rate', percent(result?.base.payout));
    card.append(header, headline, bar, metrics);
    return card;
  }));
}

function renderRules(plan, model) {
  const rules = element('div', undefined, 'panel');
  rules.append(element('h3', 'Plan rules'));
  const facts = element('dl', undefined, 'facts');
  fact(facts, 'Evaluation fee', cash(plan.fee));
  fact(facts, 'Evaluation target', percent(plan.target));
  fact(facts, 'Static loss limit', percent(plan.staticLoss));
  const dailyMode = { soft: 'daily pause', hard: 'account breach' }[plan.dailyMode] || plan.dailyMode;
  fact(facts, 'Daily loss limit', plan.dailyLoss ? `${percent(plan.dailyLoss)}${dailyMode ? ` · ${dailyMode}` : ''}` : 'None');
  if (plan.dailyLoss && plan.resetLabel) fact(facts, 'Daily reset', plan.resetLabel);
  fact(facts, 'Trader’s payout split', percent(plan.split));
  fact(facts, 'Minimum gross payout', cash(plan.payoutGross));
  fact(facts, 'Commission per side', Number.isFinite(plan.feeBps) ? `${quantity(plan.feeBps)} bps` : '—');
  if (Number.isFinite(plan.hourlyBps) && plan.hourlyBps > 0) fact(facts, 'Fixed carry per hour', `${quantity(plan.hourlyBps)} bps`);
  if (Number.isFinite(plan.leverage)) fact(facts, 'Modeled leverage ceiling', `${quantity(plan.leverage)}×`);
  if (plan.payoutMode) {
    const payout = plan.payoutMode === 'all' ? 'Full eligible profit' : `Partial, leaving ${percent(model.cashBuffer)} of starting balance in profit`;
    fact(facts, 'Modeled withdrawal', payout);
  }
  if (plan.payoutWaitDays > 0) fact(facts, 'Modeled payout wait', `${quantity(plan.payoutWaitDays)} trading day${plan.payoutWaitDays === 1 ? '' : 's'}`);
  rules.append(facts);

  const notes = Array.isArray(plan.notes) ? plan.notes : [plan.notes];
  const noteList = element('ul', undefined, 'notes');
  for (const note of notes.filter(Boolean)) noteList.append(element('li', note));
  if (noteList.childElementCount) rules.append(noteList);
  const sources = element('ul', undefined, 'sources');
  sources.setAttribute('aria-label', 'Provider rule sources');
  for (const source of plan.sources || []) {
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

function renderDetail(plan, row, model) {
  const header = element('header', undefined, 'detail-head');
  const heading = element('h2', plan.firm);
  heading.id = 'firm-title';
  heading.tabIndex = -1;
  header.append(heading, element('p', `${plan.plan} · ${plan.instrument}`));
  const deck = element('div', undefined, 'deck');
  deck.append(renderRules(plan, model));
  const replay = element('div', undefined, 'panel');
  replay.append(element('h3', `${quantity(model.horizon)}-session replay`));
  if (row) {
    const scenarios = [row.base, row.stress];
    const headings = ['Base', 'Cost stress'];
    if (row.publishedFloor?.ev !== undefined) {
      scenarios.push(row.publishedFloor);
      headings.push('Published 5% floor');
    }
    replay.append(comparison('Simulated account results', headings, scenarioRows(scenarios)));
  } else {
    replay.append(element('p', 'Replay results are unavailable for this plan.', 'note'));
  }
  deck.append(replay);
  const details = byId('firm-details');
  details.replaceChildren(header, deck);

  if (row?.holdout) {
    const holdout = element('div', undefined, 'panel holdout');
    holdout.append(element('h3', 'Chronological replay'), element('p', `${dateText(model.holdoutStart)} to ${dateText(model.holdoutEnd)} · One purchase, original session order`, 'muted note'));
    const facts = element('dl', undefined, 'facts');
    const status = String(row.holdout.status ?? '—').replace(/[-_]/g, ' ');
    fact(facts, 'Outcome', status.charAt(0).toUpperCase() + status.slice(1));
    fact(facts, 'Evaluation passed', row.holdout.passed ? 'Yes' : 'No');
    fact(facts, 'Trades', quantity(row.holdout.trades));
    fact(facts, 'Cash received', cash(row.holdout.cash));
    fact(facts, 'Net after entry fee', signedCash(row.holdout.net), trend(row.holdout.net));
    holdout.append(facts);
    details.append(holdout);
  }
}

function renderVest(vest) {
  const container = byId('vest');
  if (!vest?.base || !vest?.proxy) {
    container.textContent = 'Matched Vest and CME tape results are unavailable.';
    return;
  }
  container.replaceChildren(
    element('p', `${dateText(vest.start)} to ${dateText(vest.end)} · ${quantity(vest.signals)} matched signals over ${quantity(vest.days)} shared sessions`, 'note'),
    element('p', `${quantity(vest.horizon)} sessions per trial. Both replays use Vest rules and the same signals.`, 'note'),
    comparison('Vest exchange tape and CME execution proxy', ['Vest tape', 'CME proxy'], scenarioRows([vest.base, vest.proxy]))
  );
}

function renderMethods(asOf, model) {
  const snapshot = byId('snapshot');
  fact(snapshot, 'Rules checked', dateText(asOf));
  fact(snapshot, 'Trading sessions per trial', quantity(model.horizon));
  fact(snapshot, 'Trials per scenario', quantity(model.trials));
  fact(snapshot, 'Target risk per entry', percent(model.riskPct));
  byId('strategy').textContent = `The common Nasdaq morning strategy takes up to ${quantity(model.maxEntries)} entries during ${model.entryWindow || 'the opening window'} and closes by 15:30 New York time. Planned stop risk is ${percent(model.riskPct)} including fees, using a ${quantity(model.stop)}-point stop and targets of ${quantity(model.evalTarget)} points in evaluation and ${quantity(model.fundedTarget)} points after funding. Position size is capped by modeled leverage.`;
  byId('calibration').textContent = `The simulation draws ${quantity(model.blockSize)}-session blocks from ${dateText(model.trainingStart)} to ${dateText(model.trainingEnd)} (${quantity(model.trainingDays)} sessions, ${quantity(model.trainingSignals)} eligible candidates). Each trial starts with one paid evaluation. Net EV averages settled trader cash less the purchase fee. The chronological check uses ${quantity(model.holdoutDays)} later sessions and ${quantity(model.holdoutSignals)} eligible candidates excluded from sampling. It keeps the existing strategy brackets fixed. Earlier research already used historical data from this period.`;
  byId('stress').textContent = `Base fills charge ${quantity(model.baseSlip)} points of adverse slippage on entry and on stop or time exits. The cost stress adds ${quantity(model.stressSlip)} points per completed trade and a ${quantity(model.stressFundingBps)} bps/hour funding reserve. The replay activates funded accounts the session after passing, requests payouts at the end of a session, and counts them at the start of the next session.`;
}

async function readJson(path) {
  const response = await fetch(path);
  if (!response.ok) throw new Error(`Could not load ${path} (${response.status})`);
  return response.json();
}

async function start() {
  const [plans, results] = await Promise.all([readJson('data/perps-plans.json'), readJson('data/perps-results.json')]);
  renderCards(plans, results.rows);
  renderMethods(results.asOf, results.model);
  renderVest(results.vest);

  function selectFirm(scroll) {
    const selected = plans.find(plan => `#firm-${plan.id}` === location.hash);
    const plan = selected || plans[0];
    const row = results.rows.find(outcome => outcome.id === plan.id);
    for (const link of byId('firms').querySelectorAll('a')) {
      if (link.dataset.firm === plan.id) link.setAttribute('aria-current', 'true');
      else link.removeAttribute('aria-current');
    }
    renderDetail(plan, row, results.model);
    if (selected && scroll) {
      byId('firm-title').focus({ preventScroll: true });
      byId('firm-details').scrollIntoView();
    }
  }

  byId('dashboard').hidden = false;
  byId('status').textContent = '';
  selectFirm(Boolean(location.hash));
  window.addEventListener('hashchange', () => selectFirm(true));
  byId('firms').addEventListener('click', event => {
    const link = event.target.closest('a');
    if (link && link.hash === location.hash && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) {
      event.preventDefault();
      selectFirm(true);
    }
  });
}

start().catch(error => {
  console.error(error);
  byId('status').textContent = 'The rules or replay data failed to load. Reload to try again.';
});
