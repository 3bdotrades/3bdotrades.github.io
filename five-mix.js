// The 5ers tab in plain words (the owner, 26 Dec 2026: "apply it to the tab and make the page plain and write the system and
// make the worest case coinflip what avg per month"): two profiles on the mix. Every number comes from data/five-mix.json
// (tools/build_five_mix.py, the lab's test A80). The tab's earlier replay is 5ers-replay.html.
(() => {
  'use strict';
  const root = document.querySelector('#plan');
  if (!root || document.documentElement.classList.contains('embed')) return;
  const usd = x => (x < 0 ? '−' : '') + '$' + Math.abs(Math.round(x)).toLocaleString('en-US');
  const net = x => `<span class="${x < 0 ? 'down' : 'up'}">${x < 0 ? '' : '+'}${usd(x)}</span>`;
  const hundred = x => '$' + (Math.ceil(x / 100) * 100).toLocaleString('en-US');
  const table = (name, heads, rows, cls = '') => `<div class="pan ${cls}" role="region" aria-label="${name}" tabindex="0"><table>
    <thead><tr>${heads.map(h => `<th scope="col">${h}</th>`).join('')}</tr></thead>
    <tbody>${rows.map(r => '<tr>' + r.map(c => `<td>${c}</td>`).join('') + '</tr>').join('')}</tbody></table></div>`;
  const card = (label, value, note) => `<div class="cashbox"><strong>${label}</strong><div class="number">${value}</div><p>${note}</p></div>`;
  const trade = t => `<b>${net(t.win)}</b> or ${net(-t.loss)}<br><small>${t.qty} ${t.contract} · target ${t.target} pts · ${t.ends ? 'account lost at' : 'stop'} ${t.stop} pts</small>`;
  const range = (a, b) => a === b ? a : Math.min(a, b) + ' to ' + Math.max(a, b);

  function render(d) {
    const [p, q] = d.periods, low = k => p[k].month <= q[k].month ? p : q, high = k => low(k) === p ? q : p;
    const ready = k => hundred(Math.max(p[k].ready, q[k].ready)), of100 = x => Math.round(100 * x - 1e-6), lose = k => 100 - of100(Math.min(p[k].win, q[k].win));
    const win = k => `${of100(p[k].win)} / ${of100(q[k].win)}`, g = d.goals;
    const caps = k => g[k].caps.map(usd).join(', ');
    const row = (label, k) => [label, net(p[k].month), net(q[k].month), win(k)];
    root.className = 'report';
    root.innerHTML = `
      <header><h2>The5ers Futures</h2>
        <p>Two profiles · each 5 × 50K and 5 × 25K · one trade a day per account</p></header>
      <div class="stats">
        ${card('Average per month', net(low('mix').mix.month), `${low('mix').name}<br>${high('mix').name}: ${net(high('mix').mix.month)}`)}
        ${card('Worst case: coin flip, per month', net(low('coin').coin.month), `The signals turn out no better than a coin.<br>With worse fills and late payouts too: ${net(low('coinHard').coinHard.month)}`)}
        ${card('Money to have ready', `<span class="cash">${ready('mix')}</span>`, `First purchase ${usd(d.firstBuy)}<br>Coin flip ${ready('coin')} · with worse fills ${ready('coinHard')}`)}
      </div>
      <h3>Average per month</h3>
      ${table('Average per month', ['Both profiles together', p.name, q.name, 'Runs in profit, of 100'],
        [row('Our signals', 'mix'), row('Worst case: coin flip', 'coin'), row('Coin flip, worse fills, late payouts', 'coinHard')], 'plain')}
      <p class="note-r">These are averages, not a floor: ${lose('coin')} of 100 coin-flip runs lose money, ${lose('coinHard')} of 100 with worse fills. The money to have ready was enough in 19 of 20 runs.</p>
      <h3>Total after each month</h3>
      ${table('Total after each month', ['After', 'Our signals', 'Coin flip', 'Our signals', 'Coin flip'],
        [0, 1, 2, 3, 4].map(i => [i < 4 ? `Month ${i + 1}` : `${d.sessions} trading days`, ...[p, q].flatMap(x => [net(x.mix.after[i]), net(x.coin.after[i])])]), 'plain months-t')
        .replace('<thead>', `<thead><tr><th></th><th colspan="2" scope="colgroup">${p.name}</th><th colspan="2" scope="colgroup">${q.name}</th></tr>`)}
      <p class="note-r">The first month costs money, because the first payouts take about a month.</p>
      <h3>The system</h3>
      <ol class="steps">
        <li><strong>Buy.</strong> 10 evaluations of 50K at ${usd(d.prices['50'])} and 10 of 25K at ${usd(d.prices['25'])}, half on each profile. An account that is lost is bought again the next day.</li>
        <li><strong>Signals.</strong> Engine 4 first. Our own clock signals fill in when Engine 4 is quiet (at most 8 signals that day), and only while the clock's last 40 trading days beat a coin. About ${Math.round(Math.min(p.signals, q.signals))} to ${Math.round(Math.max(p.signals, q.signals))} signals a day.</li>
        <li><strong>Keep the profiles apart.</strong> A signal goes to one profile only. Entries on the two profiles are at least 3 minutes apart, and never a long on one against a short on the other.</li>
        <li><strong>One trade a day per account,</strong> one open trade at a time per profile. Funded accounts go first. A trade ends at its target, its stop or the end of the day.</li>
        <li><strong>Evaluation.</strong> Needs ${usd(g['50'].eval)} (50K) or ${usd(g['25'].eval)} (25K) and 5 profitable days. One big day first, then 4 small days.</li>
        <li><strong>Funded.</strong> Each payout needs a new ${usd(g['50'].pay)} (50K) or ${usd(g['25'].pay)} (25K), 5 profitable days and no day above 40% of it. Two big days, then 3 small days.</li>
        <li><strong>Payout.</strong> Ask as soon as it is allowed, at least 14 days apart. 50K: ${caps('50')}. 25K: ${caps('25')}. You keep 77.2% (80% less a 3.5% fee). After the 5th payout the account ends and a new evaluation is bought.</li>
      </ol>
      <h3>The day's trade</h3>
      ${table("The day's trade", ['', '50K account', '25K account'], d.trades.map(([name, big, t]) => [`${name}<br>${big ? 'big day' : 'small day'}`, trade(t['50']), trade(t['25'])]), 'plain trades-t')}
      <p class="note-r">In about 5 months: ${range(p.counts[0], q.counts[0])} evaluations bought, ${range(p.counts[1], q.counts[1])} passed, ${range(p.counts[2], q.counts[2])} payouts.</p>
      <p class="note-r">Model results on past days the signals were picked from, not live fills. The order bot does not trade this mix yet.</p>`;
  }
  root.textContent = 'Loading…';
  fetch('data/five-mix.json', { cache: 'no-store' }).then(r => { if (!r.ok) throw new Error('Missing data'); return r.json(); }).then(render).catch(e => {
    console.error(e); root.setAttribute('role', 'alert'); root.textContent = 'The numbers could not be loaded. Refresh to try again.';
  });
})();
