'use strict';

const assert = require('node:assert/strict');
const test = require('node:test');
const { payNew, payStep, read, tagOf } = require('./track');

const id = 'DFYSLX50-test';
const tag = tagOf(id);
const unit = 'tradeify|50';

function snapshot(paid, wins, date, options = {}){
  const day = options.lastTrade || date;
  return {
    date: date.slice(5),
    flip: [{
      id,
      firm: 'Tradeify',
      day: day.slice(5),
      days: wins === null ? null : [wins, 5],
      req: !!options.requested,
      paid
    }]
  };
}

test('reads paid count on ordinary, held and pending payout rows', () => {
  const header = ['Account', 'Firm', 'Day P&L', 'Total', 'Room', 'Last trade'];
  const table = (name, rows) => {
    const heading = '<tr>' + header.map(h => '<th>' + h + '</th>').join('') + '</tr>';
    return '<div id="p-g1-' + name + '"><table>' + heading + rows.map(row => '<tr>' +
      row.map(cell => '<td>' + cell + '</td>').join('') + '</tr>').join('') + '</table></div>';
  };
  const descriptions = [
    '+$152 · 2/5 days · <span>Pa 1/4</span>',
    'FE ending (hold) · Pa 0/4',
    'payout requested · Pa 2/4',
    '4/5 days',
    'Flip - aim shot · Pa 5/4'
  ];
  const flips = descriptions.map((description, i) => [
    'account' + i, 'FuturesElite', '$0', description, '$1,000', '12-10 target'
  ]);
  const html = '<main id="eng-g1">Evals 0 Fundeds 0 Flips 5' + table('eval', []) + table('funded', []) +
    table('flip', flips) + '</main><p class="foot">Updated 02:27 ET</p>';

  const parsed = read(html, 'g1', '2026-12-10T07:27:03Z');
  assert.deepEqual(parsed.flip.map(r => r.paid), [1, 0, 2, null, null]);
  assert.deepEqual(parsed.flip[0].days, [2, 5]);
  assert.equal(parsed.flip[1].days, null);
  assert.equal(parsed.flip[2].req, true);
});

test('corrects a legacy payout guess without recording another payout', () => {
  const state = payNew();
  payStep(state, snapshot(null, 2, '2026-12-01'), '2026-12-01');
  payStep(state, snapshot(null, 1, '2026-12-02'), '2026-12-02');
  assert.equal(state.a[tag][3], 2);

  payStep(state, snapshot(0, 5, '2026-12-03'), '2026-12-03');
  assert.equal(state.a[tag][3], 0);
  assert.equal(state.d1, 5);
  assert.deepEqual(state.w, {});

  payStep(state, snapshot(0, 1, '2026-12-04'), '2026-12-04');
  payStep(state, snapshot(null, 0, '2026-12-07'), '2026-12-07');
  assert.equal(state.a[tag][3], 0);
  assert.deepEqual(state.w, {});
});

test('records one wait when the explicit count increases on a pending row', () => {
  const state = payNew();
  payStep(state, snapshot(0, 5, '2026-12-08'), '2026-12-08');
  payStep(state, snapshot(0, null, '2026-12-09', { requested: true }), '2026-12-09');
  payStep(state, snapshot(1, null, '2026-12-10', { requested: true }), '2026-12-10');
  payStep(state, snapshot(1, 5, '2026-12-10'), '2026-12-10');
  assert.equal(state.a[tag][8], '');
  payStep(state, snapshot(1, 0, '2026-12-11'), '2026-12-11');

  assert.equal(state.a[tag][3], 1);
  assert.deepEqual(state.w[unit], [['2026-12-08', '2026-12-10']]);
});

test('keeps the payout trading date in the correct year at the December rollover', () => {
  const state = payNew();
  payStep(state, snapshot(0, 5, '2026-12-30'), '2026-12-30');
  payStep(state, snapshot(1, 0, '2027-01-01'), '2026-12-31');
  assert.deepEqual(state.w[unit], [['2026-12-30', '2027-01-01']]);
});
