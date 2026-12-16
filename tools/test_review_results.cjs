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

test('Tradeify accounts expire by stage, with no double count of forfeited claims',()=>{
  const d=get('perps');
  for (const select of modes) {
    const h=select(d).historical;
    const t=h.byFirm.tradeify;
    assert.equal(t.expiredTotal,t.expired+t.expiredEval+t.expiredFunded);
    assert.equal(t.expiredTotal,h.expiredTotal);
    assert.ok(t.forfeited>=0 && t.forfeitedCount>=0);
    assert.equal(t.liveTransition,t.paid>=64000);
    assert.equal(t.liveTransition,!!t.liveDate);
    assert.equal(t.liveExcluded,h.liveExcluded);
    if(t.liveTransition) assert.equal(t.pendingCount,0);
    else assert.equal(t.liveExcludedCount,0);
    close(Object.values(h.byFirm).reduce((sum,b)=>sum+b.net,0),h.net);
    assert.ok(Object.values(h.byFirm).reduce((sum,b)=>sum+b.cashPeak,0)>=h.cashPeak-.01);
    for(const r of [select(d).bootstrap,select(d).coin]){
      assert.ok(r.liveTransitionRate>=0 && r.liveTransitionRate<=1);
      close(r.meanNet,Object.values(r.byFirm).reduce((sum,b)=>sum+b.meanNet,0),.025);
    }
    close(t.net,t.paid-t.evals*d.firms.tradeify.fee);
  }
  assert.ok(d.stress.historical.byFirm.tradeify.expiredFunded>0);
});
