'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const page = fs.readFileSync(path.join(__dirname, '..', 'index.html'), 'utf8');
const model = page.slice(page.indexOf('// ---------- MODEL START ----------'), page.indexOf('// ---------- MODEL END ----------'));

function loadModel() {
  const context = vm.createContext({
    FLEET: { key: 'g1' },
    PAY_MIN: 3,
    state: {},
    normFirm: firm => String(firm).toLowerCase(),
    sizeNum: size => parseInt(size, 10),
  });
  vm.runInContext(model, context);
  return context;
}

function cashFor(daysByFirm, weeks = 1) {
  const per = daysByFirm.map(days => {
    const rows = Array.from({ length: weeks }, () => ({ buy: 0, out: 0, inn: 0, winning: 0, trying: 0, wait: 0 }));
    for (const day of days) {
      rows[day.w].out += day.out;
      rows[day.w].inn += day.inn;
    }
    return { rows, days };
  });
  const context = loadModel();
  context.simulateAll = () => per;
  return context.runAll([], {}, weeks);
}

test('an intraweek purchase needs cash even when the week ends profitable', () => {
  const result = cashFor([[{ w: 0, out: 500, inn: 0 }, { w: 0, out: 0, inn: 600 }]]);
  assert.equal(result.need, 500);
  assert.equal(result.net, 100);
  assert.equal(result.rows[0].cum, 100);
  assert.equal(result.even, 0);
});

test('payouts cover later days after all same-day costs across firms are funded', () => {
  const result = cashFor([
    [{ w: 0, out: 30, inn: 100 }, { w: 1, out: 55, inn: 0 }],
    [{ w: 0, out: 20, inn: 0 }, { w: 1, out: 0, inn: 10 }],
  ], 2);
  assert.equal(result.need, 50);
  assert.equal(result.net, 5);
});

test('an empty fleet has no cash requirement', () => {
  assert.equal(cashFor([]).need, 0);
});

test('new payout requests book immediately and an existing flip waits through receipt', () => {
  const context = loadModel();
  const terms = { q: 1, wait: 7, s: 100, g: 50, D: 1, req1: 100, req2: 100, cut: 0, fee: 0, keep: 2000, again: 100, re: 0 };
  const road = context.roadFor(terms);
  const state = road.flip(1, 1, 1000, 0);
  const forecast = context.lifeRun(road, state, 10);
  assert.deepEqual(Array.from(forecast.cash), [0, 90, 0, 0, 0, 0, 0, 0, 90, 0, 0]);
  assert.equal(forecast.alive[7], 1);
  const changedProbabilities = context.roadP(road, { q: 0, re: 0 });
  let next = road.win[state];
  for (let i = 0; i < 6; i++) {
    assert.equal(changedProbabilities[next], 1);
    next = road.win[next];
  }
  assert.equal(changedProbabilities[next], 0);
  assert.notEqual(context.roadFor({ ...terms, wait: 0 }), road);
});

function flipForecast(row, options = {}) {
  const context = loadModel();
  const firm = {
    firm: 'Aqua', size: '50K', slots: 1, firmCap: 1, room: 1000, evalPrice: 100, pay1: 90, pay2: 90,
    inProfitNow: 1, g1Flips: [row], skip: true, ...options,
  };
  const params = { pass: 1, win: 1, flip: 1, payDays: 1, payDays1: 1 };
  const group = context.simulateGroup([firm], params, 2);
  for (let d = 0; d < group.nDays; d++) {
    const order = group.open(d);
    group.close(d, order.n);
  }
  return Array.from(group.done()[0].days);
}

test('an existing request keeps only the remainder of its observed waiting period', () => {
  const days = flipForecast({ paid: 0, room: 1000, req: true, ago: 4 });
  assert.deepEqual(days.map(day => day.inn).slice(0, 4), [89.1, 0, 0, 89.1]);
});

test('explicitly depleted flip room cannot produce payout cash', () => {
  for (const room of [0, -50]) {
    const days = flipForecast({ paid: 0, rem: 1, room });
    assert.ok(days.every(day => day.inn === 0 && day.occupied === 0));
  }
  assert.equal(flipForecast({ paid: 0, rem: 1 })[0].inn, 89.1);
});

test('a held flip occupies its slot without projecting cash or starting replacement evals', () => {
  const days = flipForecast({ paused: true, paid: 0, rem: 1, room: 1000 }, { skip: false });
  assert.ok(days.every(day => day.inn === 0 && day.occupied === 1 && day.buy === 0));
});

test('a live row keeps its own number of days remaining', () => {
  const days = flipForecast({ paid: 0, rem: 3, room: 1000 });
  assert.deepEqual(days.map(day => day.inn).slice(0, 3), [0, 0, 89.1]);
});

test('Select Flex caps the gross request at half of locked account profit', () => {
  const { lifeRoad } = loadModel();
  const road = lifeRoad({ req1: 2500, minimum: 250, maximum: 2500, cut: 0.01, fee: 0 });
  assert.equal(road.due(1, 2400), 1113.75);
  assert.equal(road.due(1, 5500), 2227.5);
  assert.equal(road.due(1, 399), 0);
});

test('LucidFlex must clear the minimum before paying a completed cycle', () => {
  const { lifeRoad, lifeRun } = loadModel();
  const road = lifeRoad({
    q: 1, win: 1, s: 150, g: 150, D: 5, req1: 2000, req2: 1000,
    minimum: 500, maximum: 2000, cut: 0.01, fee: 0,
  });
  const state = road.flip(1, 1, 700, 0, 1);
  assert.equal(road.due(1, 850), 0);
  assert.deepEqual(Array.from(lifeRun(road, state, 3).cash), [0, 0, 445.5, 0]);
});

test('an eligible unrequested final payout books once and closes the account', () => {
  const { lifeRoad, lifeRun } = loadModel();
  const road = lifeRoad({ minimum: 500, maximum: 2000, net: true, cut: 0.01, fee: 0 });
  const state = road.ready(4, 2000, 200, 1);
  assert.deepEqual(Array.from(lifeRun(road, state, 3).cash), [0, 891, 0, 0]);
  assert.equal(road.win[state], -1);
});

test('five pipeline slots do not permit four active FTMO or MFF funded accounts', () => {
  const context = loadModel();
  for (const firm of ['ftmo', 'mffrapid']) {
    const [plan] = context.simulateAll([{
      firm, size: '50K', slots: 5, firmCap: 3, pipelineCap: 5, evalCap: firm === 'mffrapid' ? 10 : undefined,
      openEvals: 7, passedNow: 6, evalPrice: 100, pay1: 1800, pay2: 900, room: 3800,
    }], { pass: 1, win: 1, retry: 1, flip: 1 }, 3);
    assert.ok(plan.days.every(day => day.occupied <= 3));
    assert.equal(plan.days[0].occupied, 3);
  }
});

test('shared settings retain an explicit target of five and a disabled target of zero', () => {
  const { cleanSlots } = require('./share.js');
  assert.deepEqual(cleanSlots({ 'ftmo|50': 5, 'mffrapid|50': 5, 'fundednext|50': 0, 'aqua|50': 6 }),
    { 'ftmo|50': 5, 'mffrapid|50': 5, 'fundednext|50': 0 });
});

test('FundedNext Flex first payout follows five benchmarks, half profit, and the 95% split', () => {
  const context = loadModel();
  const terms = context.flipOf({ firm: 'fundednext', size: '50K', fnFlip: 1 }, context.params({ win: 1, flip: 1 }));
  const road = context.lifeRoad(terms);
  const start = road.flip(1, terms.D1, terms.room, 0);
  const cash = Array.from(context.lifeRun(road, start, 30).cash);
  assert.equal(cash.slice(0, 5).reduce((total, value) => total + value, 0), 0);
  assert.ok(Math.abs(cash[5] - 1025 * 0.5 * 0.95) < 0.000001);
  assert.equal(cash.filter(value => value > 0).length, 5);
  assert.equal(road.due(1, 1500, 400), 0);
  assert.equal(road.due(2, 3900, 500), 1425);
});

test('FundedNext holds extra passes until the issuance month rolls', () => {
  const context = loadModel();
  const calendar = Array.from({ length: 35 }, (_, i) => Math.floor(i / 5));
  calendar.months = calendar.map((_, i) => i < 21 ? 0 : 1);
  const [plan] = context.simulateAll([{
    firm: 'fundednext', size: '50K', slots: 5, firmCap: 5, passedNow: 15,
    fnFlip: 0, evalPrice: 84.99, pay1: 1425, pay2: 1425, skip: true,
  }], { pass: 1, win: 1, flip: 0, cal: calendar }, 7);
  assert.ok(plan.days.every(day => day.occupied <= 5));
  assert.equal(plan.days.slice(0, 21).reduce((total, day) => total + day.act, 0), 10);
  assert.equal(plan.days[21].act, 5);
});

test('funded conversion uses the first attempt and the separate retry probability', () => {
  const { fundedToProfit } = loadModel();
  assert.ok(Math.abs(fundedToProfit(0.2, 2, 0.1) - 0.28) < 0.000001);
});

test('an existing FundedNext funded row with reduced room enters the benchmark stage', () => {
  const context = loadModel();
  const [plan] = context.simulateAll([{
    firm: 'fundednext', size: '50K', slots: 5, firmCap: 5, fundedNow: 1, fnFlip: 1,
    g1Funded: [{ pnl: 100, room: 1300 }], evalPrice: 84.99, pay1: 1425, pay2: 1425, skip: true,
  }], { pass: 0, win: 0, flip: 0 }, 2);
  assert.ok(plan.days.slice(0, 4).every(day => day.inn === 0));
  assert.ok(Math.abs(plan.days[4].inn - 1125 * 0.5 * 0.95) < 0.000001);
});
