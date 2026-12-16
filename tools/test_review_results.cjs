const test = require('node:test');
const assert = require('node:assert/strict');
const get = key => require('../data/review-'+key+'.json');
const close = (x,y,tol=.011) => assert.ok(Math.abs(x-y)<tol, x+' != '+y);
const five = get('five');
const tail = get('downside');
const modes = [x=>x, x=>x.stress];

for(const id of ['five','perps' ]){
  const data=get(id);
  test(id+' reconciles both scenarios, inputs and cash', ()=>{
    assert.deepEqual(data.inputs,five.inputs);
    const {dates,days,paceDays,signals} = data.window;
    assert.deepEqual(dates,five.window.dates);
    assert.equal(days,dates.length);
    const counts=data.inputs.counts;
    assert.equal(counts.raw*2,Object.values(counts).reduce((x,y)=>x+y,0));
    assert.equal(signals,counts.accepted);
    for (const select of modes){
      const m=select(data), h=m.historical;
      const costs = h.fees ?? Object.entries(h.byFirm).reduce((sum,[key,b])=>sum+b.evals*data.firms[key].fee,0);
      close(h.paid-h.net,costs);
      const gaps = h.dailyBetweenReceipts ?? h.dailyGapReceipts;
      assert.equal(gaps.length,days);
      let receipts = 0, fees = 0;
      for (let i=0;i<days;i++) {
        const prior=i===0?0:h.dailyNet[i-1];
        const fee=prior+gaps[i]-h.dailyBeforeReceipts[i];
        const paid=h.dailyNet[i]-h.dailyBeforeReceipts[i];
        assert.ok(gaps[i]>=0 && fee>=-.001 && paid>=-.001);
        if (h.dailyFees) close(fee,h.dailyFees[i]);
        if (i===0) close(fee,h.firstBuy ?? data.assumptions.buyFirstDay);
        fees+=fee;
        receipts+=gaps[i]+paid;
      }
      close(receipts,h.paid);
      close(fees,costs);
      close(-Math.min(...h.dailyBeforeReceipts),h.cashPeak);
      assert.equal(h.dailyBeforeReceipts.length,days);
      h.dailyNet.forEach((v,i)=>assert.ok(v>=h.dailyBeforeReceipts[i]));
      close(h.fullPace,h.net*21/days);
      close(h.firstPace,h.dailyNet[days-paceDays-1]*21/(days-paceDays));
      close(h.pace,(h.net-h.dailyNet[days-paceDays-1])*21/paceDays);
      assert.ok(h.cashPeak>=-Math.min(...h.dailyNet)-.001);
      const rolling = h.dailyNet.slice(20).map((x,i)=>x-(i===0?0:h.dailyNet[i-1]));
      close(h.worst21All,Math.min(...rolling));
      close(h.worst21,Math.min(...rolling.slice(days-paceDays)));
      for(const x of [m.coin,m.bootstrap]){
        assert.equal(x.runs,1000);
        assert.equal(x.dailyNet.length,days);
        close(x.dailyNet.at(-1),x.meanNet);
        assert.ok(x.maxCashPeak>=x.p99CashPeak && x.p99CashPeak>=x.meanCashPeak);
        close(x.meanFullPace,x.meanNet*21/days);
        close(x.meanPace,(x.meanNet-x.dailyNet[days-paceDays-1])*21/paceDays,.015);
        close(x.meanFirstPace,x.dailyNet[days-paceDays-1]*21/(days-paceDays),.015);
        assert.ok(x.minFullPace<=x.meanFullPace && x.secondProfitRate>=0 && x.secondProfitRate<=1);
        assert.ok(x.minPace<=x.meanPace && x.minNet<=x.meanNet);
        assert.ok(x.worst21All<=x.worst21);
        assert.ok(x.profitRate>=0 && x.profitRate<=1);
      }
    }
    assert.equal(tail[id].historical.net,data.historical.net);
    close(tail[id].frozen.net,data.historical.net-data.historical.paid);
    assert.ok(tail[id].cap.fees>=tail[id].frozen.fees);
    close(-Math.min(...tail[id].dailyBeforeReceipts), data.historical.cashPeak);
    const audit=get(id==='perps'?'sensitivity':'five-sensitivity');
    assert.deepEqual(audit.inputs,data.inputs);
    assert.equal(audit.bridge.at(-1).net,data.historical.net);
    for(const [i,row] of audit.bridge.entries()){
      close(row.net,row.paid-row.fees);
      if(i)close(row.change,row.net-audit.bridge[i-1].net);
    }
  });
}

test('Perps uses exactly the three approved firms in both scenarios',()=>{
  const d=get('perps'), keys=['e8','mfp','propr'];
  const firms=Object.values(d.firms);
  assert.deepEqual(Object.keys(d.firms).sort(),keys);
  assert.equal(firms.reduce((n,f)=>n+f.evalSeats,0),38);
  const opening=firms.reduce((n,f)=>n+f.evalSeats*f.fee,0);
  close(opening,4128.20);
  close(d.assumptions.buyFirstDay,opening);
  close(tail.perps.cap.dailyFees,opening);
  close(tail.perps.cap.fees,opening*d.window.days);
  for(const row of [d,get('sensitivity'),tail]){
    assert.doesNotMatch(JSON.stringify(row),/tradeify|four.firm|liveTransition|expiredFunded|forfeitedCount/i);
  }
  for(const select of modes){
    const m=select(d), h=m.historical;
    for(const row of [h,m.bootstrap,m.coin]){
      assert.deepEqual(Object.keys(row.byFirm).sort(),keys);
      for(const field of row===h?['paid','net','evals','pending','trades','fullPace','pace']:['meanNet','meanFullPace','meanPace']){
        close(row[field],Object.values(row.byFirm).reduce((sum,b)=>sum+b[field],0),.025);
      }
    }
    for(const f of firms){
      const item=h.byFirm[f.key];
      close(item.paid-item.net,f.fee*item.evals);
    }
    assert.ok(Object.values(h.byFirm).reduce((sum,b)=>sum+b.cashPeak,0)>=h.cashPeak-.01);
  }
});

test('Perps downloads reconcile to the daily cash series and the scenario tables',()=>{
  const d=get('perps');
  const read = key => require('node:fs').readFileSync(require('node:path').join(__dirname,'../data/perps-'+key+'.csv'),'utf8')
    .trim().split(/\r?\n/).slice(1).map(line=>line.split(','));
  const summary=read('results'), ledger=read('daily-cash');
  const n=d.window.days, half=n-d.window.paceDays;
  assert.equal(summary.length,6);
  assert.equal(ledger.length,2*n);
  for(const [j,m] of [d,d.stress].entries()){
    const scenario=j?'Stress':'Baseline';
    for(const [i,r] of [m.historical,m.bootstrap,m.coin].entries()){
      const row=summary[3*j+i];
      assert.equal(row[1],scenario);
      assert.equal(row[2],['Engine 4 history','Engine 4 resampled','Coin flip'][i]);
      assert.equal(+row[3],r.runs??1);
      const values=[d.assumptions.buyFirstDay,r.p99CashPeak,r.maxCashPeak??r.cashPeak,
        r.meanNet??r.net,r.meanFullPace??r.fullPace,r.meanPace??r.pace,r.dailyNet[half-1],
        r.dailyNet.at(-1)-r.dailyNet[half-1],r.minNet,r.minFullPace,r.minPace,r.worst21All,r.worst21,
        i?100*r.profitRate:undefined,i?100*r.secondProfitRate:undefined];
      assert.equal(row.length,4+values.length);
      values.forEach((v,k)=>v===undefined?assert.equal(row[k+4],''):close(+row[k+4],v));
    }
    let peak=0;
    const h=m.historical;
    h.dailyNet.forEach((cash,i)=>{
      const row=ledger[j*n+i];
      assert.equal(row[1],scenario);
      assert.equal(row[3],d.window.dates[i]);
      const start=i?h.dailyNet[i-1]:0;
      const pre=h.dailyBeforeReceipts[i];
      const gap=h.dailyBetweenReceipts[i];
      peak=Math.max(peak,-pre);
      [start,gap,start+gap-pre,pre,cash-pre,cash,peak].forEach((v,k)=>close(+row[k+4],v));
    });
    close(peak,h.cashPeak);
  }
});
