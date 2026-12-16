(() => {
  'use strict';
  const root = document.querySelector('#review');
  if (!root || document.documentElement.classList.contains('embed')) return;
  const kind = root.dataset.system;
  const title = {five:'The5ers Futures', perps:'Perps'}[kind];
  const limits = {five:'One profile · 5 × 25K and 5 × 50K', perps:'Four firms · 48 opening evaluations'}[kind];
  const dollars = x => (x < 0 ? '−' : '') + '$' + Math.abs(x).toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2});
  const change = x => `<span class="${x < 0 ? 'down' : x > 0 ? 'up' : ''}">${x > 0 ? '+' : ''}${dollars(x)}</span>`;
  const pct = x => (100*x).toFixed(1)+'%';
  const num = x => x.toLocaleString('en-US');
  const date = s => new Date(s+'T12:00:00Z').toLocaleDateString('en-GB',{day:'numeric',month:'short',year:'numeric',timeZone:'UTC'});
  const escape = s => String(s).replace(/[&<>"']/g,x=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[x]));
  const panel = (name,cols,rows,extra='') => `<div class="pan ${extra}" role="region" aria-label="${name}" tabindex="0"><table>
    <thead><tr>${cols.map(c=>`<th scope="col">${c}</th>`).join('')}</tr></thead>
    <tbody>${rows.map(r=>'<tr>'+r.map(c=>`<td>${c}</td>`).join('')+'</tr>').join('')}</tbody></table></div>`;
  const compare = (name, labels, rows) => {
    const transposed = labels.slice(1).map((label,i)=>[label,...rows.map(r=>r[i+1])]);
    return panel(name,labels,rows,'wide-results') +
      panel(name,['Measure','Replay','E4 sims','Coin flip'],transposed,'small-results');
  };
  const ledger = rows => `<div class="cashbox ledger">${rows.map(([k,v])=>`<div><small>${k}</small><b>${v}</b></div>`).join('')}</div>`;
  const card = (label,value,note) => `<div class="cashbox"><strong>${label}</strong><div class="number">${value}</div><p>${note}</p></div>`;
  const get = async key => {
    const response = await fetch('data/review-'+key+'.json',{cache:'no-store'});
    if (!response.ok) throw new Error('Missing report');
    return response.json();
  };
  function chart(w,r) {
    const data = [r.historical,r.bootstrap,r.coin].map(x=>x.dailyNet);
    const colors = ['var(--green)','var(--blue)','var(--orange)'];
    const names = ['Replay','E4 mean','Coin mean'];
    const lo = Math.min(0,...data.flat()), hi = Math.max(0,...data.flat());
    const n = w.days-1, x = i => 1000*i/n, y = v => 193-182*(v-lo)/(hi-lo||1);
    const plot = root.querySelector('.plot'), range = root.querySelector('input[type=range]');
    plot.innerHTML = [0,.25,.5,.75,1].map(t=>`<path d="M0 ${y(lo+t*(hi-lo))}h1000" stroke="#2e3640"/>`).join('') +
      `<path d="M0 ${y(0)}h1000" stroke="#718094" stroke-dasharray="5 5"/>` +
      data.map((line,k)=>`<polyline points="${line.map((v,i)=>x(i)+','+y(v)).join(' ')}" stroke="${colors[k]}" stroke-width="2.3" fill="none" stroke-linejoin="round" vector-effect="non-scaling-stroke"/>`).join('') +
      '<line y1="0" y2="204" stroke="#ced9e5" stroke-opacity=".8" />';
    const cursor = plot.querySelector('line');
    function inspect(i){
      range.value = i;
      cursor.setAttribute('x1',x(i)); cursor.setAttribute('x2',x(i));
      const output = root.querySelector('.readout');
      output.innerHTML = `<strong>${date(w.dates[i])}</strong>` +
        data.map((line,k)=>`<span style="color:${colors[k]}">${names[k]} ${dollars(line[i])}</span>`).join('');
      range.setAttribute('aria-valuetext',output.innerText.replace(/\s+/g,' '));
    }
    range.oninput = () => inspect(+range.value);
    plot.onpointermove = plot.onclick = e => {
      const bounds = plot.getBoundingClientRect();
      inspect(Math.max(0,Math.min(n,Math.round(n*(e.clientX-bounds.left)/bounds.width))));
    };
    inspect(n);
  }
  function detail(d,r) {
    const h = r.historical;
    if (kind === 'five') return `<h3>Account activity</h3>${ledger([
        ['Evaluation targets / stops',h.evalWins+' / '+h.evalLosses],['Funded targets / stops',h.fundedWins+' / '+h.fundedLosses],
        ['Accounts missing a turn',num(h.missed)],['Unused hub credits',dollars(h.credits)]])}
      <p class="note-r">Each missed turn is an account that could trade that day but ran out of available entries. The two profiles below are separate journals. This replay models one fresh profile.</p>`;
    const entries = Object.values(d.firms).map(f=>[escape(f.name),h.byFirm[f.key]]);
    const tradeify = h.byFirm.tradeify;
    const reserved = (s,k)=>dollars(Object.values(s.byFirm).reduce((total,firm)=>total+firm[k],0));
    let html = '<h3>Perps · historical replay by firm</h3>'+panel('Cash sources',
      ['Firm','Fees','Received','Net','Peak cash','Full / 21','Later / 21','Passed / bought'],
      entries.map(([name,v])=>[name,dollars(v.paid-v.net),dollars(v.paid),change(v.net),dollars(v.cashPeak),change(v.fullPace),change(v.pace),v.passes+' / '+v.evals]));
    html += `<h3>Tradeify · manual trading</h3>
    ${ledger([['Expired evaluations',tradeify.expiredEval],['Expired in queue',tradeify.expired],['Expired funded',tradeify.expiredFunded],['Unpaid cash lost',dollars(tradeify.forfeited)]])}
    <p class="note-r">In this replay, ${tradeify.payouts} claims settled, ${tradeify.pendingCount} were pending at the end and ${tradeify.forfeitedCount} were lost to inactivity. The clock runs over weekends and gaps in the price file. No trades are assumed on missing dates.</p>
    <p class="note-r">After seven full calendar days without a trade, the account closes. The model cancels unpaid claims and keeps settled receipts. The ${r.assumptions.settlementDays}-session pause while awaiting payment is a model choice. Actual timing varies. <a href="https://help.tradeifyperps.co/en/articles/18320071-trading-rules">Trading rules</a> · <a href="https://help.tradeifyperps.co/en/articles/18320690-payouts-and-rewards">Payout terms</a></p>
    <p class="note-r">${tradeify.liveTransition
      ? `The historical replay reached the Live Fund threshold on ${date(tradeify.liveDate)}. It counted the crossing payment and excluded ${dollars(tradeify.liveExcluded)} in remaining claims.`
      : 'The historical replay did not reach the Live Fund threshold.'}
      At $8,000 of <a href="https://help.tradeifyperps.co/en/articles/18320042-the-live-fund">Live Fund collateral</a>, this model ends Tradeify activity. Same-day payments settle in request order. Live earnings are excluded.</p>`;
    html += '<details><summary>Account sizes, prices and trade targets</summary>'+panel('Firm assumptions',
      ['Firm','Capital','Fee','Eval seats','Funded seats','Copies','Eval target','Funded target','Profit split'],
      Object.values(d.firms).map(f=>[escape(f.name),dollars(f.capital),dollars(f.fee),f.evalSeats,f.fundedSeats,f.copies,
        f.evalRR ? '1∶'+f.evalRR : 'Pass target','1∶'+f.fundedRR,pct(f.split)]))+
      '<p>Each account gets at most one trade a day, funded first. No opposing positions overlap within a firm. MFP takes one at a time with an eight-point sizing allowance except on the last trade. Tradeify uses ten evaluation slots and four funded seats. The replay caps daily evaluation targets at half the goal as a proxy for consistency. E8 funded profit is capped at 2% per trade. The fee assumptions use repeat pricing throughout, including $232.90 per E8 evaluation. No unverified first-order discount is included.</p></details>';
    html += '<details><summary>Perps cash by firm and returns per 21 sessions</summary>'+
      panel('Separate Perps reserves',['Direction','One balance','Separate reserves'],[
        ['Replay peak',dollars(h.cashPeak),reserved(h,'cashPeak')],
        ['E4 P99',dollars(r.bootstrap.p99CashPeak),reserved(r.bootstrap,'p99CashPeak')],
        ['Coin P99',dollars(r.coin.p99CashPeak),reserved(r.coin,'p99CashPeak')]])+
      '<p>One balance uses the cash shortfall across the four Perps firms on each day. Separate reserves add each firm’s own peak or P99. Separate P99 reserves do not guarantee 99% coverage across all four firms.</p>'+
      panel('Firm simulations',['Firm','E4 cash P99','E4 full / 21','E4 later / 21','Coin cash P99','Coin full / 21','Coin later / 21','Coin profitable'],
        Object.values(d.firms).map(f=>{
          const b = r.bootstrap.byFirm[f.key], c = r.coin.byFirm[f.key];
          return [escape(f.name),dollars(b.p99CashPeak),change(b.meanFullPace),change(b.meanPace),dollars(c.p99CashPeak),change(c.meanFullPace),change(c.meanPace),pct(c.profitRate)];
        }))+'</details>';
    return html;
  }
  function explain(bridge) {
    if (!bridge) return '';
    const name = kind === 'perps' ? 'Perps' : 'The5ers';
    return `<details><summary>Why the ${name} result changed</summary>
      <p>Each row adds one change to the previous baseline replay. Effects depend on the order because a different trade changes which account gets the next signal.</p>
      ${panel('Reconciliation',['Change','Net for window','Difference'],
          bridge.bridge.map((a,i)=>[escape(a.label),change(a.net),i?change(a.change):'—']),'bridge')}
      <p>${kind === 'five' ? 'The original replay allowed trading again on payout day. Holding those accounts reduced receipts from 38 to 29. The revised signals recovered part of the difference.' :
      'Propr previously used 1∶4 at both stages. MFP used the full pass target and 1∶4 funded. The revised run uses the displayed targets. Lower receipts more than offset the savings on evaluations.'}</p>
      <p>All monthly rates use the same ledger as net cash. The later rate carries forward earlier accounts, costs already paid and outstanding claims.</p></details>`;
  }
  function render(d,bridge,tail,stress){
    const w = d.window, r = stress ? d.stress : d;
    const a = {...d.assumptions,...r.assumptions};
    const h = r.historical, b = r.bootstrap, c = r.coin, counts = d.inputs.counts;
    const hold = a.settlementDays;
    const start = h.firstBuy ?? a.buyFirstDay;
    const moneyRow = (label,s) => [label,dollars(s.p99CashPeak),dollars(s.maxCashPeak),change(s.meanNet),change(s.meanFullPace),change(s.meanPace),pct(s.profitRate)];
    const riskRow = (label,s) => [label,change(s.minNet),change(s.minFullPace),change(s.minPace),change(s.worst21All),change(s.worst21)];
    const split = w.days-w.paceDays;
    const halves = (label,s) => [label,change(s.dailyNet[split-1]),change(s.dailyNet.at(-1)-s.dailyNet[split-1]),change(s.net??s.meanNet),s.secondProfitRate==null?'—':pct(s.secondProfitRate)];
    const reset = `<div class="switch" role="group" aria-label="Settlement scenario">
      <button type="button" aria-pressed="${!stress}">Baseline</button><button type="button" aria-pressed="${stress}">Stress test</button></div>`;
    root.className = 'report';
    root.innerHTML = `<header class="topline">
      <div><div class="eyebrow">Historical simulation · USD</div><h2>${title}</h2>
        <p>${date(w.first)} – ${date(w.last)} · ${w.days} sessions · ${num(w.signals)} signals</p></div>${reset}
      </header>
      <p class="scenario ${stress?'stress':''}">${limits} · ${hold} trading days to settlement${kind!=='five'?' · '+a.stopSlip+' pt stop slippage on Perps':''}</p>
      <div class="stats" aria-live="polite">
        ${card('Cash needed · Engine 4 P99','<span class="cash">'+dollars(b.p99CashPeak)+'</span>',
          'First buy '+dollars(start)+' · Historical peak '+dollars(h.cashPeak))}
        ${card('Full period · Engine 4 mean',change(b.meanFullPace),'Per 21 sessions, including startup · '+num(w.days)+' sessions')}
        ${card('Once running · Engine 4 mean',change(b.meanPace),'Per 21 sessions · last '+num(w.paceDays)+' sessions only')}
      </div>
      <p class="note-r">Cash needed includes the first purchase. P99 covers 99% of ${num(b.runs)} modeled shortfalls. Actual cash needs can be higher. ${kind==='five'?'This budget is for one fresh profile.':'This budget pools the four Perps firms only.'}</p>
      <h3>Cash needed and net returns</h3>
      ${compare('Cash and net returns',['Direction','Cash P99','Most cash','Net · '+w.days+' days','Full / 21','Later / 21','Profitable'],
        [['Historical E4','—',dollars(h.cashPeak),change(h.net),change(h.fullPace),change(h.pace),'—'],
        moneyRow('Resampled E4',b),moneyRow('Coin flip',c)])}
      <p class="note-r"><strong>Full / 21</strong> averages the entire run over 21 trading sessions. <strong>Later / 21</strong> uses only the last ${w.paceDays} sessions. Existing funded accounts and unpaid claims carry forward. A positive later rate can coexist with a loss overall.</p>
      <h3>First half versus once running</h3>
      ${compare('Net by half',['Direction','First '+split,'Last '+w.paceDays,'Total net','Profitable late'],
          [halves('Historical E4',h),halves('Resampled E4',b),halves('Coin flip',c)])}
      <p class="note-r">Amounts cover each entire half and are rounded separately. The later period starts ${date(w.dates[split])}. Profitable late counts runs that gained cash during that half, even if the full run lost money.</p>
      <h3>Worst cases observed</h3>
      ${compare('Worst outcomes',['Direction','Lowest net','Lowest full / 21','Lowest later / 21','Worst 21 days','Worst 21 late'],
        [['Historical E4','—','—','—',change(h.worst21All),change(h.worst21)],riskRow('Resampled E4',b),riskRow('Coin flip',c)])}
      <p class="note-r">The simulation rows above show means for returns and net, and the share of profitable runs. The worst cases can come from different runs. Rolling 21-session losses cover all windows or just the later half. Actual losses can be larger.</p>
      <h3>Cash after purchases and receipts</h3>
      <figure class="cashbox curve"><div class="readout"></div>
        <svg viewBox="0 0 1000 204" preserveAspectRatio="none" class="plot" role="img" aria-label="Cumulative historical cash, mean resampled cash and mean coin-flip cash. The dashed line marks zero."></svg>
        <input type="range" min="0" max="${w.days-1}" aria-label="Read cumulative balances by session">
        <div class="chartlabels"><span>${date(w.first)}</span><span>${date(w.last)}</span></div>
        <small>End-of-day cash · The dashed line marks zero. Move the slider to read any session. Cash needed uses the earlier balance before receipts.</small>
      </figure>
      <h3>Historical account ledger</h3>
      ${ledger([['Evaluations bought',num(h.evals)],['Evaluations passed',num(h.passes)],['Account trades',num(h.trades)],['Payments received',num(h.payouts)],
        ['Evaluation fees',dollars(h.paid-h.net)],['Settled cash',dollars(h.paid)],['Pending · excluded',dollars(h.pending)],['Net cash',change(h.net)]])}
      ${detail(d,r)}
      <details><summary>What if no payouts arrive?</summary>
        <p>With the same purchases as the ${stress?'stress':'baseline'} replay and no receipts, the loss would equal the fees of <strong>${dollars(h.paid-h.net)}</strong>. This freezes the purchase schedule even though a real payment failure could change it.</p>
        <p>Replacing every available evaluation every session for ${w.days} sessions with zero credits and zero receipts would cost <strong>${dollars(tail.cap.fees)}</strong> in fees. This deliberately extreme spending limit assumes the modeled prices continue. It does not bound losses outside the model.</p>
      </details>
      ${explain(bridge)}
      <details><summary>How the replay works and what it leaves out</summary>
        <p>All paths start empty. Cash from earlier settlement dates is available before new purchases. Same-day payouts arrive after purchases. Settlement counts nine open sessions missing from the price data. No new trades or purchases are modeled on those dates. Accounts resume on the next session at the earliest. Pending cash, open account equity and unused credits are excluded.</p>
        <p>${num(counts.raw)} inputs yielded ${num(counts.accepted)} usable entries after removing ${counts.cutoff} outside trading hours, ${counts.offCalendar} outside the usable calendar, ${counts.contractMismatch} contract mismatches, ${counts.duplicates} repeats and ${counts.conflicting} entries with contradictory directions.</p>
        <p>${num(b.runs)} Engine 4 paths resample consecutive blocks of ${a.blockDays||5} sessions. ${num(c.runs)} coin paths keep the original times and draw one fair direction per entry, shared across copies. Coin flip changes direction only. It does not assume a 50% account pass rate.</p>
        ${kind!=='perps'?'<p>The5ers uses five 25K and five 50K seats. Funded accounts go first, then the smaller size within each stage. Each account gets at most one trade a day and trades run one at a time. The model uses a 20% discount, opening credits only, two sessions for promotion and a 14-calendar-day wait for payouts. Cash share after deductions is 77.2%.</p>':''}
        ${kind!=='five'?'<p>Perps uses NQ minute bars as a proxy for venue fills. The model omits funding, venue outages, news blackouts, inactivity outside Tradeify and other reasons for denied payouts. Target slippage is 0.25 points. MFP targets and copy counts describe the simulated plan.</p>':''}
        <p>The timetable was selected on 13 December. Only the 14 December session followed selection. Resampling the same history cannot establish future returns. The scenarios do not establish firm eligibility or permission to automate.</p>
        <p><a href="data/review-${kind}.json">Inspect daily results and parameters</a> · <a href="data/review-downside.json">Downside assumptions</a></p>
      </details>`;
    root.querySelectorAll('button').forEach((button,i) => {
      button.onclick = () => {
        if (!!i === stress) return;
        render(d,bridge,tail,!!i);
        root.querySelectorAll('button')[i].focus({preventScroll:true});
      };
    });
    chart(w,r);
  }
  root.textContent='Loading verified replay…';
  const sensitivity = {perps:'sensitivity',five:'five-sensitivity'}[kind];
  Promise.all([get(kind),sensitivity ? get(sensitivity) : null,get('downside')]).then(([d,bridge,t])=>{
    const hash = d.inputs.inputHash;
    if (!hash || t.inputs.inputHash!==hash || (bridge && (bridge.inputs.inputHash!==hash || bridge.bridge.at(-1).net!==d.historical.net)) ||
        !t.reconciled || t[kind].historical.net!==d.historical.net) throw new Error('Reports out of sync');
    for (const r of [d,d.stress]){
      for (const path of [r.historical,r.bootstrap,r.coin]){
        const full=path.fullPace??path.meanFullPace, late=path.pace??path.meanPace;
        if (!Number.isFinite(full) || !Number.isFinite(late) ||
            Math.abs(full-path.dailyNet.at(-1)*21/d.window.days)>.015 ||
            Math.abs(late-(path.dailyNet.at(-1)-path.dailyNet[d.window.days-d.window.paceDays-1])*21/d.window.paceDays)>.016)
          throw new Error('Rate mismatch');
        if (path.dailyNet.length !== d.window.days || !path.dailyNet.every(Number.isFinite) ||
            Math.abs(path.dailyNet.at(-1)-(path.net??path.meanNet))>.011) throw new Error('Ledger mismatch');
      }
    }
    render(d,bridge,t[kind],false);
  }).catch(error=>{
    console.error(error);
    root.setAttribute('role','alert');
    root.textContent='The replay files are unavailable or out of sync. Refresh to retry. Projections are hidden until the ledgers agree.';
  });
})();
