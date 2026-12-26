// The 5ers tab in plain words (the owner, 26 Dec 2026: "apply it to the tab and make the page plain and write the system and
// make the worest case coinflip what avg per month"): two profiles on every signal of both engines, half of the profit kept
// ("Yes, update it", the same day: a coin in profit in 100 of 100 runs). Every number comes from data/five-mix.json
// (tools/build_five_mix.py, the lab's test A81). The tab's earlier replay is 5ers-replay.html.
(() => {
  'use strict';
  const root = document.querySelector('#plan');
  if (!root || document.documentElement.classList.contains('embed')) return;
  const usd = x => (x < 0 ? '−' : '') + '$' + Math.abs(Math.round(x)).toLocaleString('en-US');
  const net = x => `<span class="${x < 0 ? 'down' : 'up'}">${x < 0 ? '' : '+'}${usd(x)}</span>`;
  const table = (name, heads, rows, cls = '') => `<div class="pan ${cls}" role="region" aria-label="${name}" tabindex="0"><table>
    <thead><tr>${heads.map(h => `<th scope="col">${h}</th>`).join('')}</tr></thead>
    <tbody>${rows.map(r => '<tr>' + r.map(c => `<td>${c}</td>`).join('') + '</tr>').join('')}</tbody></table></div>`;
  const card = (label, value, note) => `<div class="cashbox"><strong>${label}</strong><div class="number">${value}</div><p>${note}</p></div>`;
  const trade = t => `<b>${net(t.win)}</b> or ${net(-t.loss)}<br><small>${t.qty} ${t.contract} · target ${t.target} pts · ${t.ends ? 'account lost at' : 'stop'} ${t.stop} pts</small>`;

  function render(d) {
    const [p, q] = d.periods, low = k => p[k].month <= q[k].month ? p : q, high = k => low(k) === p ? q : p, g = d.goals;
    const caps = k => g[k].caps.map(usd).join(', '), ready = (k, one = 'ready') => usd(Math.max(p[k][one], q[k][one])), at = m => d.months.indexOf(m);
    const share = x => { const v = 100 * x; return v === 100 ? '100' : Math.min(99.9, Math.round(v * 10) / 10).toFixed(1); };
    const row = (label, k) => [label, net(p[k].month), net(q[k].month)];
    const wins = (label, k) => [label, ...[5, 6, 8, 12].map(m => `${share(p[k].win[at(m)])} / ${share(q[k].win[at(m)])}`)];
    root.className = 'report';
    root.innerHTML = `
      <header><h2>The5ers Futures</h2>
        <p>Two profiles · each 5 × 50K and 5 × 25K · one trade a day per account</p>
        <p class="note-r">Model results on past days the signals were picked from, not live fills. The order bot does not trade this plan yet.</p></header>
      <div class="stats">
        ${card('Average per month, both profiles', net(low('mix').mix.month), `${low('mix').name}<br>${high('mix').name}: ${net(high('mix').mix.month)}`)}
        ${card('Worst case: coin flip, per month', net(low('coin').coin.month), `The signals turn out no better than a coin.<br>With worse fills and late payouts too: ${net(low('coinHard').coinHard.month)}`)}
        ${card('Money each profile needs', `<span class="cash">${ready('coin', 'readyEach')}</span>`, `Enough in 99 of 100 coin-flip runs<br>With worse fills ${ready('coinHard', 'readyEach')}`)}
      </div>
      <h3>Coin-flip runs in profit, of 100</h3>
      ${table('Coin-flip runs in profit', ['After', '5 months', '6 months', '8 months', '12 months'],
        [wins('Worst case: coin flip', 'coin'), wins('Coin flip, worse fills, late payouts', 'coinHard')], 'plain')}
      <p class="note-r">First number: ${p.name}. Second: ${q.name}. After 8 months ${p.coin.lose[at(8)] + q.coin.lose[at(8)]} of ${(p.coin.runs + q.coin.runs).toLocaleString('en-US')} coin-flip runs were losing. That is a test result, not a promise.</p>
      <h3>Average per month, first 5 months</h3>
      ${table('Average per month', ['Both profiles together', p.name, q.name],
        [row('Our signals', 'mix'), row('Worst case: coin flip', 'coin'), row('Coin flip, worse fills, late payouts', 'coinHard')], 'plain')}
      <h3>Average total over time</h3>
      ${table('Average total over time', ['After', 'Our signals', 'Coin flip', 'Our signals', 'Coin flip'],
        d.months.map((m, i) => [m === 1 ? '1 month' : m + ' months', ...[p, q].flatMap(x => [net(x.mix.after[i]), net(x.coin.after[i])])]), 'plain months-t')
        .replace('<thead>', `<thead><tr><th></th><th colspan="2" scope="colgroup">${p.name}</th><th colspan="2" scope="colgroup">${q.name}</th></tr>`)}
      <p class="note-r">The first month costs money, because the first payouts take about a month. After month 5 the test reuses the same days in a new order.</p>
      <h3>Money to have ready</h3>
      ${table('Money to have ready', ['Enough in 99 of 100 runs', 'Each profile, own money', 'Both from one pot'],
        [['First purchase', usd(d.firstBuy / d.profiles), usd(d.firstBuy)], ...[['Our signals', 'mix'], ['Worst case: coin flip', 'coin'], ['Coin flip, worse fills, late payouts', 'coinHard']].map(([t, k]) => [t, ready(k, 'readyEach'), ready(k)])], 'plain')}
      <p class="note-r">One pot needs less, because the payouts of one profile cover the purchases of the other.</p>
      <h3>The system</h3>
      <ol class="steps">
        <li><strong>Buy.</strong> 10 evaluations of 50K at ${usd(d.prices['50'])} and 10 of 25K at ${usd(d.prices['25'])}, half on each profile. An account that is lost is bought again the next day.</li>
        <li><strong>Protect the profit.</strong> Once the total has been +${usd(d.keepFrom)}, buy only if at least half of the best total stays untouched, both profiles counted together. 50K first.</li>
        <li><strong>Signals.</strong> Every signal of Engine 4 and of our own engine, about ${Math.round(Math.min(p.signals, q.signals))} to ${Math.round(Math.max(p.signals, q.signals))} a day, so few accounts sit idle.</li>
        <li><strong>Keep the profiles apart.</strong> A signal goes to one profile only. Entries on the two profiles are at least 3 minutes apart, and never a long on one against a short on the other.</li>
        <li><strong>One trade a day per account,</strong> one open trade at a time per profile. Funded accounts go first. A trade ends at its target, its stop or the end of the day.</li>
        <li><strong>Evaluation.</strong> Needs ${usd(g['50'].eval)} (50K) or ${usd(g['25'].eval)} (25K) and 5 profitable days. One big day first, then 4 small days.</li>
        <li><strong>Funded.</strong> Each payout needs a new ${usd(g['50'].pay)} (50K) or ${usd(g['25'].pay)} (25K), 5 profitable days and no day above 40% of it. Two big days, then 3 small days.</li>
        <li><strong>Payout.</strong> Ask as soon as it is allowed, at least 14 days apart. 50K: ${caps('50')}. 25K: ${caps('25')}. You keep 77.2% (80% less a 3.5% fee). After the 5th payout the account ends and a new evaluation is bought.</li>
      </ol>
      <h3>The day's trade</h3>
      ${table("The day's trade", ['', '50K account', '25K account'], d.trades.map(([name, big, t]) => [`${name}<br>${big ? 'big day' : 'small day'}`, trade(t['50']), trade(t['25'])]), 'plain trades-t')}
`;
  }
  root.textContent = 'Loading…';
  fetch('data/five-mix.json', { cache: 'no-store' }).then(r => { if (!r.ok) throw new Error('Missing data'); return r.json(); }).then(render).catch(e => {
    console.error(e); root.setAttribute('role', 'alert'); root.textContent = 'The numbers could not be loaded. Refresh to try again.';
  });
})();
