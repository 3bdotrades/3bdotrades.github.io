'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const page = fs.readFileSync(path.join(__dirname, '..', 'index.html'), 'utf8');

function parser(panes, tabs) {
  const footer = { textContent: 'Updated 02:27 ET' };
  const section = {
    textContent: 'Evals ' + tabs[0] + ' Fundeds ' + tabs[1] + ' Flips ' + tabs[2],
    querySelector(id) {
      const rows = panes[id.split('-').pop()];
      if (!rows) return null;
      return { querySelectorAll: () => rows.map(row => ({ children: row.map(textContent => ({ textContent })) })) };
    },
    querySelectorAll: () => [],
  };
  const context = vm.createContext({
    DOMParser: class {
      parseFromString() { return { getElementById: () => section, querySelector: () => footer }; }
    },
    CLOSED: {},
    MONTHS: ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'],
    WEEKDAY: ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'],
    EVAL_LOSS: 0.345,
    evalOwn: () => false,
    normFirm: value => value.toLowerCase(),
    firmLabel: value => value,
    tagOf: value => value,
    payDaysOk: value => value > 0 && value <= 30 ? value : 0,
  });
  vm.runInContext(page.slice(page.indexOf('function nyClock('), page.indexOf('// Today\'s trades are over:')), context);
  vm.runInContext(page.slice(page.indexOf('function tradingDayAt('), page.indexOf('function applyG1(')), context);
  return context;
}

test('a partial or malformed pane cannot erase the last valid holdings', () => {
  const row = ['LFE0501', 'Lucid', '$0', '$0 of $3,000', '$2,000', 'none yet'];
  const modified = Date.parse('2026-12-10T07:27:29Z');
  assert.equal(parser({ eval: [row], funded: [], flip: [] }, [2, 0, 0]).parseG1('', 'g1', modified), null);
  assert.equal(parser({ eval: [row.slice(0, 5)], funded: [], flip: [] }, [1, 0, 0]).parseG1('', 'g1', modified), null);
  assert.equal(parser({ eval: [row], funded: [], flip: [row] }, [1, 0, 1]).parseG1('', 'g1', modified), null);
  assert.equal(parser({ eval: [], funded: [], flip: [] }, [0, 0, 0]).parseG1('', 'g1', modified).total.evals, 0);
});

test('the browser preserves exact payout progress, signed money and held status', () => {
  const flip = [
    ['LFF0501', 'Lucid', '+$0.25', '-$12.75 · 1/5 days · Pa 0/4', '$0.00', 'none yet'],
    ['LFF0502', 'Lucid', '$0', 'Flip - aim shot (max payout) · Pa 1/4', '$1,100', 'none yet'],
  ];
  const context = parser({ eval: [], funded: [], flip }, [0, 0, 2]);
  const result = context.parseG1('', 'v2', Date.parse('2026-12-10T07:27:29Z'));
  const [live, held] = result.units['lucid|50'].flips;
  assert.equal(live.paid, 0);
  assert.equal(live.payoutLimit, 4);
  assert.equal(live.rem, 4);
  assert.equal(live.net, -12.75);
  assert.equal(live.room, 0);
  assert.equal(live.done, true);
  assert.equal(held.paused, true);
  assert.equal(held.rem, null);
});

test('a verified build header anchors the trading day on a cached response', () => {
  const context = parser({ eval: [], funded: [], flip: [] }, [0, 0, 0]);
  const day = context.tradingDayAt('Updated 19:30 ET', new Date('2027-01-05T10:00:00Z'), Date.parse('2027-01-01T00:30:00Z'));
  assert.equal(day.name, 'Fri 1 Jan');
  assert.equal(day.y, 2027);
});
