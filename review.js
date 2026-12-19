(() => {
  'use strict';
  const root = document.querySelector('#review');
  if (!root || document.documentElement.classList.contains('embed')) return;
  const kind = root.dataset.system, firm = root.dataset.firm || '';
  const title = {five:'The5ers Futures', perps:'Perps'}[kind];
  const engine = kind === 'five' ? 'Engine 4 + G1' : 'Engine 4', short4 = kind === 'five' ? 'E4 + G1' : 'E4';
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
      panel(name,['Measure','Replay',short4+' sims','Coin flip'],transposed,'small-results');
  };
  const ledger = rows => `<div class="cashbox ledger">${rows.map(([k,v])=>`<div><small>${k}</small><b>${v}</b></div>`).join('')}</div>`;
  const card = (label,value,note) => `<div class="cashbox"><strong>${label}</strong><div class="number">${value}</div><p>${note}</p></div>`;
  const get = async key => {
    const response = await fetch('data/review-'+key+'.json',{cache:'no-store'});
    if (!response.ok) throw new Error('Missing report');
    return response.json();
  };
  function chart(w,r) {
    const h = r.historical, act = h.activity, band = r.bootstrap.dailyLow && [r.bootstrap.dailyLow,r.bootstrap.dailyHigh];
    const lines = [['Historical',h.dailyNet,'var(--c-hist)'],[engine+' average',r.bootstrap.dailyNet,'var(--c-e4)'],['Coin-flip average',r.coin.dailyNet,'var(--c-coin)']];
    const box = root.querySelector('.curve'), range = box.querySelector('input[type=range]');
    const n = w.days, X = i => 1000*(i+.5)/n;
    const all = [0,...lines.flatMap(l=>l[1]),...(band?band.flat():[])];
    const scale = (lo,hi,count) => {
      const raw = (hi-lo||1)/count, p = 10**Math.floor(Math.log10(raw)), step = p*[1,2,5,10].find(k=>k*p>=raw);
      const from = Math.floor(lo/step)*step, to = Math.ceil(hi/step)*step, ticks = [];
      for (let v=from; v<=to+step/2; v+=step) ticks.push(Math.round(v*100)/100);
      return {from,to,ticks};
    };
    const short = v => (v<0?'−':'')+'$'+(Math.abs(v)>=1000?(Math.abs(v)/1000).toLocaleString('en-US')+'K':Math.abs(v));
    const months = w.dates.map((d,i)=>[i,d]).filter(([i,d])=>i===0||d.slice(0,7)!==w.dates[i-1].slice(0,7));
    const panelSvg = (cls,label,s,fmt,body) => {
      const Y = v => 200*(s.to-v)/(s.to-s.from);
      box.querySelector('.'+cls).innerHTML = `<svg viewBox="0 0 1000 200" preserveAspectRatio="none" role="img" aria-label="${label}">` +
        s.ticks.map(v=>`<path class="${v===0?'zero':'grid'}" d="M0 ${Y(v)}H1000"/>`).join('') +
        months.slice(1).map(([i])=>`<path class="grid" d="M${1000*i/n} 0V200"/>`).join('') + body(Y) +
        '<path class="cross" d="M0 0V200"/></svg>' +
        s.ticks.map(v=>`<i class="ytick" style="top:${Y(v)/2}%">${fmt(v)}</i>`).join('');
    };
    const stepped = (v,Y) => 'M0 '+Y(v[0])+v.map((x,i)=>`${i?'V'+Y(x):''}H${1000*(i+1)/n}`).join('');
    const line = (v,Y) => 'M'+v.map((x,i)=>X(i)+' '+Y(x)).join('L');
    panelSvg('cash-plot','Cumulative cash by session, with averages of the simulated runs',scale(Math.min(...all),Math.max(...all),4),short,Y =>
      (band?`<path d="${line(band[1],Y)}L${band[0].map((x,i)=>X(i)+' '+Y(x)).reverse().join('L')}Z" fill="var(--c-e4)" opacity=".13"/>`:'') +
      lines.slice(1).reverse().map(l=>`<path class="series" d="${line(l[1],Y)}" stroke="${l[2]}"/>`).join('') +
      `<path class="series" d="${stepped(h.dailyNet,Y)}" stroke="var(--c-hist)"/>`);
    const fees = h.dailyNet.map((v,i)=>(i?h.dailyNet[i-1]:0)+((h.dailyGapReceipts??h.dailyBetweenReceipts)[i])-h.dailyBeforeReceipts[i]);
    const got = h.dailyNet.map((v,i)=>v-h.dailyBeforeReceipts[i]+(h.dailyGapReceipts??h.dailyBetweenReceipts)[i]);
    const bar = (i,y0,y1,color) => y0===y1?'':`<path d="M${X(i)} ${y0}V${y1}" stroke="${color}" class="bar"/>`;
    panelSvg('flow-plot','Payouts received and evaluation fees paid each session',scale(-Math.max(...fees),Math.max(...got),3),short,Y =>
      got.map((v,i)=>bar(i,Y(0),Y(v),'var(--c-hist)')).join('')+fees.map((v,i)=>bar(i,Y(0),Y(-v),'var(--c-coin)')).join(''));
    if (act) panelSvg('trade-plot','Accounts that traded each session',{from:0,to:10,ticks:[0,5,10]},v=>v,Y =>
      act.trades.map((v,i)=>bar(i,Y(0),Y(v),'var(--c-e4)')).join(''));
    const monthName = d => new Date(d+'T12:00:00Z').toLocaleDateString('en-GB',{month:'short',timeZone:'UTC'});
    box.querySelector('.months').innerHTML = months.filter(([i],k)=>k===months.length-1||months[k+1][0]-i>6).map(([i,d])=>`<i style="${i>.95*n?'right:0':`left:${100*i/n}%`}">${monthName(d)}</i>`).join('');
    const crosses = box.querySelectorAll('.cross');
    const count = (k,one,many) => k+' '+(k===1?one:many);
    function inspect(i){
      range.value = i;
      crosses.forEach(c=>c.setAttribute('d',`M${X(i)} 0V200`));
      const out = box.querySelector('.readout');
      const day = [got[i]>.004&&dollars(got[i])+' received',fees[i]>.004&&dollars(fees[i])+' in fees',
        act&&count(act.trades[i],'account','accounts')+' traded',act&&act.waiting[i]&&act.waiting[i]+' waiting for payout',
        act&&!act.signals[i]&&'no usable signals that day'].filter(Boolean);
      out.innerHTML = `<strong>${date(w.dates[i])}</strong>`+lines.map(l=>`<span><b class="key" style="background:${l[2]}"></b>${l[0]} <strong>${dollars(l[1][i])}</strong></span>`).join('')+
        `<span class="day">${day.join(' · ')||'No cash moved'}</span>`;
      range.setAttribute('aria-valuetext',out.innerText.replace(/\s+/g,' '));
    }
    range.oninput = () => inspect(+range.value);
    box.querySelectorAll('.cash-plot,.flow-plot,.trade-plot').forEach(p=>{
      p.onpointermove = p.onclick = e => {
        const q = p.querySelector('svg').getBoundingClientRect();
        inspect(Math.max(0,Math.min(n-1,Math.floor(n*(e.clientX-q.left)/q.width))));
      };
    });
    inspect(n-1);
  }
  function detail(d,r) {
    const h = r.historical;
    if (kind === 'five') return `<h3>Account activity</h3>${ledger([
        ['Evaluation targets / stops',h.evalWins+' / '+h.evalLosses],['Funded targets / stops',h.fundedWins+' / '+h.fundedLosses],
        ['Trades on G1 backup signals',num(h.backupTrades)+' of '+num(h.trades)],['Accounts missing a turn',num(h.missed)]])}
      <p class="note-r">Each missed turn is an account that could trade that day but ran out of available entries. The two profiles below are separate journals. This replay models both profiles starting fresh, each with its own 10 accounts.</p>`;
    const entries = Object.values(d.firms).map(f=>[escape(f.name),h.byFirm[f.key]]);
    const reserved = (s,k)=>dollars(Object.values(s.byFirm).reduce((total,firm)=>total+firm[k],0));
    let html = '<h3>'+(firm?escape(d.firm.name)+' · historical replay':'Perps · historical replay by firm')+'</h3>'+panel('Cash sources',
      ['Firm','Fees','Received','Net','Peak cash','Full / 21','Later / 21','Passed / bought'],
      entries.map(([name,v])=>[name,dollars(v.paid-v.net),dollars(v.paid),change(v.net),dollars(v.cashPeak),change(v.fullPace),change(v.pace),v.passes+' / '+v.evals]));
    html += '<details><summary>Account sizes, prices and trade targets</summary>'+panel('Firm assumptions',
      ['Firm','Capital','Fee','Eval seats','Funded seats','Copies','Eval target','Funded target','Profit split'],
      Object.values(d.firms).map(f=>[escape(f.name),dollars(f.capital),dollars(f.fee),f.evalSeats,f.fundedSeats,f.copies,
        f.evalRR ? '1∶'+f.evalRR : 'Pass target','1∶'+f.fundedRR,pct(f.split)]))+
      (firm ? '<p>Each account gets at most one trade a day, funded first. '+escape(d.firm.note)+'</p>'+(d.firm.listNet!==undefined?'<p>At the '+dollars(d.firm.listFee)+' list price, the same purchases would have netted '+change(d.firm.listNet)+' in the replay.</p>':'') :
      '<p>Each account gets at most one trade a day, funded first. No opposing positions overlap within a firm. MFP takes one at a time with an eight-point sizing allowance except on the last trade. E8 funded profit is capped at 2% per trade. The fee assumptions use repeat pricing throughout, including $232.90 per E8 evaluation. No unverified first-order discount is included.</p>')+'</details>';
    if (firm && Object.keys(d.firms).length<2) return html;
    html += '<details><summary>'+(firm==='5cfd'?'The5ers CFD cash by account size':'Perps cash by firm')+' and returns per 21 sessions</summary>'+
      panel(firm==='5cfd'?'Separate The5ers CFD reserves':'Separate Perps reserves',['Direction','One balance','Separate reserves'],[
        ['Replay peak',dollars(h.cashPeak),reserved(h,'cashPeak')],
        ['E4 P99',dollars(r.bootstrap.p99CashPeak),reserved(r.bootstrap,'p99CashPeak')],
        ['Coin P99',dollars(r.coin.p99CashPeak),reserved(r.coin,'p99CashPeak')]])+
      '<p>One balance covers the daily shortfall across every firm. Separate reserves add each firm’s own peak or P99. Reserving each firm’s P99 does not guarantee 99% coverage for the full plan.</p>'+
      panel('Firm simulations',['Firm','E4 cash P99','E4 full / 21','E4 later / 21','Coin cash P99','Coin full / 21','Coin later / 21','Coin profitable'],
        Object.values(d.firms).map(f=>{
          const b = r.bootstrap.byFirm[f.key], c = r.coin.byFirm[f.key];
          return [escape(f.name),dollars(b.p99CashPeak),change(b.meanFullPace),change(b.meanPace),dollars(c.p99CashPeak),change(c.meanFullPace),change(c.meanPace),pct(c.profitRate)];
        }))+'</details>';
    return html;
  }
  function explain(bridge, shown, days) {
    if (!bridge) return '';
    const name = kind === 'perps' ? 'Perps' : 'The5ers';
    // The table ends at the baseline replay; the page shows the stress test, so a last row carries it to the headline.
    const rows = bridge.bridge.map((a,i)=>[escape(a.label),change(a.net),i?change(a.change):'—']);
    const base = bridge.bridge.at(-1).net;
    if (kind === 'five' && shown != null && shown !== base)
      rows.push(['Wait '+days+' trading days for each payout (the stress test shown above)',change(shown),change(shown-base)]);
    return `<details><summary>Why the ${name} result changed</summary>
      <p>Each row adds one change to the previous baseline replay. Effects depend on the order because a different trade changes which account gets the next signal.</p>
      ${panel('Reconciliation',['Change','Net for window','Difference'],
          rows,'bridge')}
      <p>${kind === 'five' ? 'The original replay allowed trading again on payout day. Holding those accounts reduced receipts from 38 to 29. The revised signals recovered part of the difference. The five rows from "Trade again as soon as a payout is requested" use the rules of 17 December 2026: payouts, sale prices, account order and the G1 backup. The next row moves every small day to MNQ with a resting stop, chosen on 18 December 2026 to cap what a small day can lose. The row after it adds the second profile: the same signals shared between two sets of 10 accounts, so it adds less than double. The last row is the stress test every figure above uses: the same trades, with each payout arriving later, so some cash is still on its way when the window ends.' :
      'All rows cover E8, Propr and MyFundedPerps only. The last row is the historical baseline. The stress test changes stop slippage and settlement time.'}</p>
      <p>All monthly rates use the same ledger as net cash. The later rate carries forward earlier accounts, costs already paid and outstanding claims.</p></details>`;
  }
  const mark = t => escape(t).replace(/`([^`]+)`/g,'<code>$1</code>');
  function startBox(st){
    if (!st) return '';
    const stat = v => [dollars(v.solo.firstBuy),dollars(v.solo.cash),change(v.solo.net),pct(v.solo.win),change(v.solo.pace),change(v.solo.hardNet),pct(v.solo.hardWin)];
    const heads = ['First purchase','Cash to hold','Coin-flip net','Runs in profit','Once running / 21','Hard stress net','Hard stress in profit'];
    const foot = '<p class="note-r">Each firm alone: coin-flip direction, limit entries, the stress test, '+num(1000)+' runs. Cash to hold covers 99% of those runs and includes the first purchase. A firm makes the same whether it starts alone or with the others; only the cash differs, because one balance covers several firms for less than their separate amounts added up.</p>';
    const stagedBox = L => !L ? '' : '<h3>'+escape(L.title)+'</h3>'+
      '<p class="note-r">Never more than '+dollars(L.limit)+' out of pocket'+escape(L.intro)+' A step once reached stays.</p>'+
      panel('Steps',['Step','When total profit reaches','Do this','Runs that got there','Typical session'],L.steps.map((x,i)=>
        [String(i+1),x.at?change(x.at):'Start',escape(x.what),pct(x.reached),String(x.session)]))+
      panel('Staged results',['Test','Average net','Middle run','Runs in profit','Worst run'],L.results.map(x=>
        [escape(x.label),change(x.mean),change(x.median),pct(x.win),change(x.worst)]))+
      '<p class="note-r">'+num(L.runs)+' runs of 102 sessions, '+escape(L.note)+' Runs that got there and typical session are for coin-flip direction at the stress test. The ledger keeps the count and refuses a purchase past the limit: '+mark('`'+L.command+'`')+'. Record every purchase and payout in it; the bots do not.</p>';
    const staged = stagedBox(st.ladder);
    if (firm==='5cfd') return stagedBox(st.cfdLadder);
    if (firm!=='all' && !st.firms[firm]) return '';
    if (firm==='all') return staged+'<h3>Start each firm on its own</h3>'+
      panel('Start each firm',['Firm',...heads,'Trades','Status'],st.order.map(k=>st.firms[k]).map(v=>
        ['<a href="'+v.page+'">'+escape(v.name)+'</a>',...(v.inSystem?stat(v):[dollars(v.solo.firstBuy),dollars(v.solo.cash),change(v.solo.net),pct(v.solo.win),change(v.solo.pace),change(v.solo.hardNet),pct(v.solo.hardWin)]),escape(v.trades),escape(v.status)]))+
      '<p class="note-r">Open a firm’s tab for its own steps. '+foot.slice(18);
    const v = st.firms[firm];
    return '<h3>Start '+escape(v.name)+' on its own</h3><p class="note-r"><strong>'+escape(v.status)+'</strong></p>'+
      ledger(heads.map((h,i)=>[h,stat(v)[i]]).concat([['Trades',escape(v.trades)]]))+
      '<ol class="steps">'+v.steps.map(x=>'<li>'+mark(x)+'</li>').join('')+'</ol>'+
      (v.open.length?'<p class="note-r"><strong>Know before you start</strong></p><ul class="steps">'+v.open.map(x=>'<li>'+mark(x)+'</li>').join('')+'</ul>':'')+foot;
  }
  function render(d,bridge,tail,st){
    const w = d.window, r = d.stress;
    const a = {...d.assumptions,...r.assumptions};
    const h = r.historical, b = r.bootstrap, c = r.coin, counts = d.inputs.counts;
    const hold = a.settlementDays;
    const limits = kind==='five' ? 'Two profiles · each 5 × 25K and 5 × 50K' :
      Object.values(d.firms).map(f=>escape(f.name)).join(' · ')+' · '+
      Object.values(d.firms).reduce((n,f)=>n+f.evalSeats,0)+' opening evaluations';
    const start = h.firstBuy ?? a.buyFirstDay;
    const moneyRow = (label,s) => [label,dollars(s.p99CashPeak),dollars(s.maxCashPeak),change(s.meanNet),change(s.meanFullPace),change(s.meanPace),pct(s.profitRate)];
    const riskRow = (label,s) => [label,change(s.minNet),change(s.minFullPace),change(s.minPace),change(s.worst21All),change(s.worst21)];
    const split = w.days-w.paceDays;
    const halves = (label,s) => [label,change(s.dailyNet[split-1]),change(s.dailyNet.at(-1)-s.dailyNet[split-1]),change(s.net??s.meanNet),s.secondProfitRate==null?'—':pct(s.secondProfitRate)];
    const under = v => '<strong>Stress test · coin flip '+v+'</strong><br>';
    root.className = 'report';
    root.innerHTML = `<header class="topline">
      <div><div class="eyebrow">Historical simulation · USD</div><h2>${firm?escape(d.firm.name):title}</h2>
        <p>${date(w.first)} – ${date(w.last)} · ${w.days} sessions · ${num(w.signals)} ${d.backup?'Engine 4 signals · '+num(d.backup.signals)+' G1 backup signals':'signals'}</p></div>
      </header>
      <p class="scenario">${limits} · ${kind==='five'&&!hold?'payouts received the same day':hold+' trading days to settlement'}${kind!=='five'?' · '+a.stopSlip+' pt stop slippage'+(firm==='5cfd'?'':' on Perps'):''}</p>
      <div class="stats" aria-live="polite">
        ${card('Cash needed · '+engine+' P99','<span class="cash">'+dollars(b.p99CashPeak)+'</span>',
          under(dollars(c.p99CashPeak))+'First buy '+dollars(start)+' · Historical peak '+dollars(h.cashPeak))}
        ${card('Full period · '+engine+' mean',change(b.meanFullPace),under(change(c.meanFullPace))+'Per 21 sessions, including startup · '+num(w.days)+' sessions')}
        ${card('Once running · '+engine+' mean',change(b.meanPace),under(change(c.meanPace))+'Per 21 sessions · last '+num(w.paceDays)+' sessions only')}
      </div>
      <p class="note-r">Cash needed includes the first purchase. P99 covers 99% of ${num(b.runs)} modeled shortfalls. Actual cash needs can be higher. ${kind==='five'?'This budget is for both profiles together, starting fresh.':(firm&&Object.keys(d.firms).length<2?'':'This budget uses one cash balance for every firm or account size. See the separate reserves below.')}</p>
      ${startBox(st)}
      <h3>Cash needed and net returns</h3>
      ${compare('Cash and net returns',['Direction','Cash P99','Most cash','Net · '+w.days+' days','Full / 21','Later / 21','Profitable'],
        [['Historical '+short4,'—',dollars(h.cashPeak),change(h.net),change(h.fullPace),change(h.pace),'—'],
        moneyRow('Resampled '+short4,b),moneyRow('Coin flip',c)])}
      <p class="note-r"><strong>Full / 21</strong> averages the entire run over 21 trading sessions. <strong>Later / 21</strong> uses only the last ${w.paceDays} sessions. Existing funded accounts and unpaid claims carry forward. A positive later rate can coexist with a loss overall.</p>
      ${kind==='perps'&&!firm?'<p class="note-r"><a href="data/perps-results.csv" download>Download both scenarios (CSV)</a> · <a href="data/perps-daily-cash.csv" download>Daily cash ledger (CSV)</a></p>':''}
      <h3>First half versus once running</h3>
      ${compare('Net by half',['Direction','First '+split,'Last '+w.paceDays,'Total net','Profitable late'],
          [halves('Historical '+short4,h),halves('Resampled '+short4,b),halves('Coin flip',c)])}
      <p class="note-r">Amounts cover each entire half and are rounded separately. The later period starts ${date(w.dates[split])}. Profitable late counts runs that gained cash during that half, even if the full run lost money.</p>
      <h3>Worst cases observed</h3>
      ${compare('Worst outcomes',['Direction','Lowest net','Lowest full / 21','Lowest later / 21','Worst 21 days','Worst 21 late'],
        [['Historical '+short4,'—','—','—',change(h.worst21All),change(h.worst21)],riskRow('Resampled '+short4,b),riskRow('Coin flip',c)])}
      <p class="note-r">The simulation rows above show means for returns and net, and the share of profitable runs. The worst cases can come from different runs. Rolling 21-session losses cover all windows or just the later half. Actual losses can be larger.</p>
      <h3>Cash after purchases and receipts</h3>
      <figure class="cashbox curve"><div class="readout"></div>
        <h4>Cash so far${b.dailyLow?' <small>Shaded: the middle 90% of '+engine+' runs</small>':''}</h4><div class="plot cash-plot"></div>
        <h4>Money each day <small><span><b class="key" style="background:var(--c-hist)"></b>Payouts received</span><span><b class="key" style="background:var(--c-coin)"></b>Evaluation fees</span></small></h4><div class="plot flow-plot"></div>
        ${h.activity?'<h4>Accounts that traded <small>out of 10</small></h4><div class="plot trade-plot"></div>':''}
        <div class="months"></div>
        <input type="range" min="0" max="${w.days-1}" aria-label="Read the figures by session">
        <small>${kind==='five'?'Cash only moves when you buy an evaluation or receive a payout. A flat stretch doesn’t mean no trading: the accounts are still building profit. ':''}The two lower charts show the historical run. Move over the charts or use the slider to read any session. Cash needed uses the earlier balance before receipts.</small>
      </figure>
      <h3>Historical account ledger</h3>
      ${ledger([['Evaluations bought',num(h.evals)],['Evaluations passed',num(h.passes)],['Account trades',num(h.trades)],['Payments received',num(h.payouts)],
        ['Evaluation fees',dollars(h.paid-h.net)],['Settled cash',dollars(h.paid)],['Pending · excluded',dollars(h.pending)],['Net cash',change(h.net)]])}
      ${detail(d,r)}
      ${kind==='perps'&&d.entryCost?`<h3>Stress test with entry cost</h3>
        ${panel('Stress with entry cost',['Conditions','Replay net',...(firm?[]:['E8','Propr','MFP']),short4+' net','Profitable','Cash P99','Once running / 21','Coin flip net','Profitable','Cash P99','Most cash','Once running / 21'],
          d.entryCost.map(x=>[(x.measured?'Measured on 44 live MyFundedPerps trades · 1.5 pt stop slip, payout next session':(x.stopSlip?'Hard stress · ':'Stress · ')+(x.limit?'limit entry':x.points?x.points+' pt entry cost':'no entry cost (as above)')),change(x.historical.net),...(firm?[]:[change(x.historical.byFirm.e8),change(x.historical.byFirm.propr),change(x.historical.byFirm.mfp)]),
            change(x.bootstrap.meanNet),pct(x.bootstrap.profitRate),dollars(x.bootstrap.p99CashPeak),x.bootstrap.meanPace==null?'—':change(x.bootstrap.meanPace),
            change(x.coin.meanNet),pct(x.coin.profitRate),dollars(x.coin.p99CashPeak),x.coin.maxCashPeak==null?'—':dollars(x.coin.maxCashPeak),x.coin.meanPace==null?'—':change(x.coin.meanPace)]))}
        <p class="note-r">Entry cost is the points lost between the signal price and the fill; the figures above assume none. Each row reruns the stress test for all ${w.days} sessions with that cost known in advance: sizes allow for it and it comes off every trade. Hard stress also doubles the stop slippage and the days to settlement. A limit entry rests at the signal price for three minutes: it fills only if price trades a tick through it, at no entry cost, else the trade is missed. Coin flip keeps the entry times and draws the direction at random, so its rows show what the plan needs and makes if the engine has no edge. The real entry cost is not measured yet.</p>`:''}
      <details><summary>What if no payouts arrive?</summary>
        <p>With the same purchases as the replay and no receipts, the loss would equal the fees of <strong>${dollars(h.paid-h.net)}</strong>. This freezes the purchase schedule even though a real payment failure could change it.</p>
        <p>Replacing every available evaluation every session for ${w.days} sessions ${kind==='five'?'with zero receipts':'with zero credits and zero receipts'} would cost <strong>${dollars(tail.cap.fees)}</strong> in fees. This deliberately extreme spending limit assumes the modeled prices continue. It does not bound losses outside the model.</p>
      </details>
      ${explain(bridge,h.net,a.settlementDays)}
      <details><summary>How the replay works and what it leaves out</summary>
        <p>All paths start empty. Cash from earlier settlement dates is available before new purchases. Same-day payouts arrive after purchases. Settlement counts nine open sessions missing from the price data. No new trades or purchases are modeled on those dates. ${kind==='five'?'Accounts keep trading while a payout is on its way. Pending cash and open account equity are excluded.':'Accounts resume on the next session at the earliest. Pending cash, open account equity and unused credits are excluded.'}</p>
        <p>${num(counts.raw)} inputs yielded ${num(counts.accepted)} usable entries after removing ${counts.cutoff} outside trading hours, ${counts.offCalendar} outside the usable calendar, ${counts.contractMismatch} contract mismatches, ${counts.duplicates} repeats and ${counts.conflicting} entries with contradictory directions.</p>
        <p>${num(b.runs)} ${engine} paths resample consecutive blocks of ${a.blockDays||5} sessions. ${num(c.runs)} coin paths keep the original times and draw one fair direction per entry, shared across copies. Coin flip changes direction only. It does not assume a 50% account pass rate.</p>
        ${kind!=='perps'?`<p>The5ers uses two profiles, each with five 25K and five 50K seats. A signal goes to one profile only: the one with more accounts still due that day. Entries on different profiles are at least 3 minutes apart bar to bar, and the two profiles never hold opposite sides. Funded accounts go first, 25K before 50K. Evaluations follow, 50K before 25K. G1 signals count only from 09:30 to 14:30 New York, for accounts that have not traded that day, and Engine 4 keeps any minute it signalled. Each account gets at most one trade a day and each profile holds one trade at a time. Big days are on NQ. Every small day is on MNQ with a resting stop: funded accounts 5 MNQ (50K) or 4 MNQ (25K) with a stop of about $560 or $384, evaluations 6 MNQ or 4 MNQ with a stop of about $1,278 or $880. MNQ commission is assumed at $0.50 per contract per side. Evaluations cost $${a.evalPrices[25]} and $${a.evalPrices[50]}, the sale prices on 17 December 2026, with no hub credits. Promotion takes two sessions. A payout can be requested 14 calendar days after funding or the last request, and the account trades again the same day. The stress test delays only the cash. The 40% rule applies to funded accounts only. Inactivity closures are left out because accounts are kept active by hand. Cash share after deductions is 77.2%.</p>`:''}
        ${firm==='5cfd'?'<p>The5ers CFD uses NQ futures minute bars as a proxy for NAS100 fills. The model omits the spread (see the entry-cost rows), swaps, news blackouts, inactivity and other reasons for denied payouts. The pause through settlement is a model assumption. Target slippage is 0.25 points.</p>':kind!=='five'?'<p>Perps uses NQ minute bars as a proxy for venue fills. The model omits funding, venue outages, news blackouts, inactivity and other reasons for denied payouts. The pause through settlement is a model assumption. Target slippage is 0.25 points. MFP targets and copy counts describe the simulated plan.</p>':''}
        <p>The timetable was selected on 13 December. Only the 14 December session followed selection. Resampling the same history cannot establish future returns. The scenarios do not establish firm eligibility or permission to automate.</p>
        <p><a href="data/review-${firm?'perps-'+firm:kind}.json">Inspect daily results and parameters</a>${firm?'':' · <a href="data/review-downside.json">Downside assumptions</a>'}</p>
      </details>`;
    chart(w,r);
  }
  root.textContent='Loading verified replay…';
  const sensitivity = {perps:'sensitivity',five:'five-sensitivity'}[kind];
  Promise.all(firm ? [get('perps-'+firm),null,null,fetch('data/perps-start.json',{cache:'no-store'}).then(x=>x.ok?x.json():null).catch(()=>null)] : [get(kind),sensitivity ? get(sensitivity) : null,get('downside')]).then(([d,bridge,t,st])=>{
    const hash = d.inputs.inputHash;
    if (firm ? !hash || !d.firm || d.firm.key!==firm : !hash || t.inputs.inputHash!==hash || (bridge && (bridge.inputs.inputHash!==hash || bridge.bridge.at(-1).net!==d.historical.net)) ||
        !t.reconciled || t[kind].historical.net!==d.historical.net) throw new Error('Reports out of sync');
    const validFirms = obj => Object.keys(obj).sort().join(',')===(firm ? d.firm.members||firm : 'e8,mfp,propr');
    if (kind==='perps' && !validFirms(d.firms)) throw new Error('Unexpected firm list');
    for (const r of [d,d.stress]){
      for (const path of [r.historical,r.bootstrap,r.coin]){
        if (kind==='perps' && !validFirms(path.byFirm)) throw new Error('Unexpected firm ledger');
        const full=path.fullPace??path.meanFullPace, late=path.pace??path.meanPace;
        if (!Number.isFinite(full) || !Number.isFinite(late) ||
            Math.abs(full-path.dailyNet.at(-1)*21/d.window.days)>.015 ||
            Math.abs(late-(path.dailyNet.at(-1)-path.dailyNet[d.window.days-d.window.paceDays-1])*21/d.window.paceDays)>.016)
          throw new Error('Rate mismatch');
        if (path.dailyNet.length !== d.window.days || !path.dailyNet.every(Number.isFinite) ||
            Math.abs(path.dailyNet.at(-1)-(path.net??path.meanNet))>.011) throw new Error('Ledger mismatch');
      }
    }
    if (st && firm!=='all' && st.firms[firm] && st.firms[firm].inputHash!==hash) st = null;
    render(d,bridge,t ? t[kind] : {cap:{fees:d.firm.capFees}},st);
  }).catch(error=>{
    console.error(error);
    root.setAttribute('role','alert');
    root.textContent='The replay files are unavailable or out of sync. Refresh to retry. Projections are hidden until the ledgers agree.';
  });
})();
