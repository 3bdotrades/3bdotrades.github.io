'use strict';

// Pure, synthetic journal fixtures. No publisher, network, broker, marker or shared files.
const assert = require('node:assert/strict');
const test = require('node:test');
const F = require('./five');
const S = require('./share');
const empty = () => S.cleanFive({ v: 4, j: [], acc: {} });
test('missing and old profiles contain no assumed accounts or receipts', () => {
  for (const profile of [undefined, { v: 3, acc: { 25: ['p1:2026-12-02:450'] } }]){
    assert.deepEqual(S.cleanFive(profile), empty());
    assert.deepEqual(F.payoutsCome(profile, '2027-04-01').came, []);
  }
});
const account = '****987', funded = '****788';
const join = (tag, plan) => ({ kind: 'account_new', account: tag, text: tag + ' Daytrade' + plan + '-50K' });
const trade = (tag, text) => ({ kind: 'account_trade', account: tag, text, in_progress: false });
const ready = n => trade(funded, 'payout ' + n + " can be requested (cap 1,250 USD): 2,005.25 USD of 2,000, 5 of 5 profitable days: on hold until 'accounts paid'");
const paid = n => ({ kind: 'accounts_cmd', op: 'paid', text: 'paid ' + funded + ' (payout ' + n + ' taken: ' +
  (n === 5 ? 'done: 5 payouts taken' : '0.00 USD of 2,000, 0 of 5 profitable days; today a big day') + ')' });
const start = [
  join(account, ''),
  trade(account, '+2,370.25 USD today; 2,360.25 USD of 3,000, 1 of 5 profitable days; due again 2026-12-02'),
  trade(account, 'passed: 3,000.00 USD of 3,000, 5 of 5 profitable days: done'),
  join(funded, 'F'),
  trade(funded, '-200.50 USD today; -205.50 USD of 2,000, 0 of 5 profitable days; due again 2026-12-04')
];
function read(events, base = empty()){
  const rows = events.map((e, i) => JSON.stringify({ t: new Date(Date.UTC(2026, 11, 1, 10, i)).toISOString(), ...e }));
  const got = F.happenings(rows.join('\n'), Date.parse(base.fed || F.START), Infinity);
  assert.doesNotMatch(JSON.stringify(got), /\*{4}|Daytrade|accountId/);
  const { five } = F.apply(base, got.list, true);
  if (got.list.length) five.fed = got.last;
  return S.cleanFive(five);
}
test('day plan tracks net cycle profit and days, including losses, across processing batches', () => {
  const first = read(start.slice(0, 2));
  assert.equal(first.acc[50][0], 'E:2360.25:1');
  const second = read(start, first);
  assert.equal(second.acc[50][0], 'F:-205.5:0:0');
  assert.deepEqual(second.j, ['2026-12-01 b50 1 77.6', '2026-12-01 s50 1 0']);
  assert.deepEqual(read(start), second);
  assert.deepEqual(read(start, second), second);
});
test('requestable is not received, paid command advances the cycle without inventing cash', () => {
  const events = [...start, ready(1)], before = read(events);
  assert.deepEqual(before.ready, ['50|0']);
  assert.equal(before.acc[50][0], 'F:2005.25:5:0');
  assert.deepEqual(F.payoutsCome(before, '2027-04-01').came, []);
  const after = read([...events, paid(1), paid(1)], before);
  assert.equal(after.acc[50][0], 'F:0:0:1');
  assert.equal(after.missingCash, 1);
  assert.equal(after.ready, undefined);
  assert.deepEqual(after.j, before.j);
  assert.deepEqual(read([...events, paid(1), paid(1), paid(1)], after), after);
});
test('five exact net receipts only once, closing the seat on payout five', () => {
  const events = start.slice();
  for (let i = 1; i <= 5; i++) events.push(ready(i), { ...paid(i), net_received_usd: 500.25 }, paid(i));
  const f = read(events);
  assert.equal(f.acc[50][0], '');
  assert.equal(f.missingCash, undefined);
  assert.equal(f.review, undefined);
  assert.equal(f.ready, undefined);
  assert.deepEqual(f.j.slice(-1), ['2026-12-01 p 0 2501.25']);
  assert.deepEqual(read(events, f), f);
});
test('unknown, contradictory or ambiguous accounts never overwrite another slot or add money', () => {
  const base = empty();
  base.acc[50][0] = 'F';
  for (const events of [[paid(1)], [ready(1)], [join(funded, 'F'), paid(2)],
    [join(funded, 'F'), { ...paid(1), account }], [join(funded, 'F'), join(funded, ''), ready(1)]]){
    const f = read(events, base);
    assert.equal(f.review, true);
    assert.deepEqual(f.acc, base.acc);
    assert.deepEqual(f.j, []);
    assert.equal(f.missingCash, undefined);
  }
  base.acc[50][1] = 'F';
  const f = read([join(funded, 'F'), ready(1), paid(1)], base);
  assert.equal(f.review, true);
  assert.deepEqual(f.acc, base.acc);
  assert.deepEqual(f.j, []);
});
test('two known accounts progress independently and a loss clears only the matching seat', () => {
  const next = '****642';
  const events = [start[0], join(next, ''), start[1], trade(next, '+805.00 USD today; 800.00 USD of 3,000, 1 of 5 profitable days; due again 2026-12-04')];
  const f = read(events);
  assert.deepEqual(f.acc[50].slice(0, 2), ['E:2360.25:1', 'E:800:1']);
  const g = read([...events, trade(next, 'lost: the account is done')], f);
  assert.deepEqual(g.acc[50].slice(0, 2), ['E:2360.25:1', '']);
  assert.equal(g.review, undefined);
});
test('slot flags survive sanitizing, only for funded accounts, without broker data', () => {
  const f = S.cleanFive({ v: 4, acc: { 25: ['F:-100.25:0:0', 'E:500.75:1'] },
    review: true, missingCash: 3, ready: ['25|0', '25|1', '25|0', '25|5', '50|1', funded] });
  assert.deepEqual(f.ready, ['25|0']);
  assert.equal(f.missingCash, 3);
  assert.equal(f.review, true);
  assert.equal(S.cleanFive({ ...f, missingCash: '3' }).missingCash, undefined);
  assert.equal(S.cleanFive({ ...f, review: 'true' }).review, undefined);
  assert.deepEqual(F.payoutsCome({ v: 4, acc: { 25: ['p1:2026-12-02:450'] } }, '2026-12-03').came, [{ day: '2026-12-02', k: '25', a: 450 }]);
});

test('legacy due dates advance the schedule without recording a receipt', () => {
  const f = F.payoutsCome({ v: 4, acc: { 25: ['p1:2026-12-02:450'] } }, '2026-12-03').five;
  assert.deepEqual(f.j, ['2026-12-02 u 0 450']);
  assert.deepEqual(F.payoutsCome(f, '2026-12-04').five, f);
});
test('batch does not spend credits earned on its own purchases', () => {
  const row = k => ({day: '2026-12-04', what: 'b', k});
  const items = Array.from({length:10},(_,i)=>row(i<5?'50':'25'));
  const f = F.apply(empty(),items,true).five;
  assert.equal(f.cr,75);
  assert.equal(f.j.map(x=>S.jLine(x).a).reduce((a,b)=>a+b,0),616);
});
