const test = require('node:test');
const assert = require('node:assert/strict');
const get = key => require('../data/review-'+key+'.json');
const close = (x,y,tol=.011) => assert.ok(Math.abs(x-y)<tol, x+' != '+y);
const combined = get('combined');
const tail = get('downside');
const modes = [x=>x, x=>x.stress];

for(const id of ['five','perps','combined']){
  const data=get(id);
  test(id+' reconciles both scenarios, inputs and cash', ()=>{
    assert.deepEqual(data.inputs,combined.inputs);
    const {dates,days,paceDays,signals} = data.window;
    assert.deepEqual(dates,combined.window.dates);
    assert.equal(days,dates.length);
    const counts=data.inputs.counts;
    assert.equal(counts.raw*2,Object.values(counts).reduce((x,y)=>x+y,0));
    assert.equal(signals,counts.accepted);
    for (const select of modes){
      const m=select(data), h=m.historical;
      const costs = h.fees ?? Object.entries(h.byFirm).reduce((sum,[key,b])=>sum+b.evals*data.firms[key].fee,0);
      close(h.paid-h.net,costs);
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
        assert.ok(x.minPace<=x.meanPace && x.minNet<=x.meanNet);
        assert.ok(x.worst21All<=x.worst21);
        assert.ok(x.profitRate>=0 && x.profitRate<=1);
      }
    }
    assert.equal(tail[id].historical.net,data.historical.net);
    close(tail[id].frozen.net,data.historical.net-data.historical.paid);
    assert.ok(tail[id].cap.fees>=tail[id].frozen.fees);
    if(id==='combined')return;
    const audit=get(id==='perps'?'sensitivity':'five-sensitivity');
    assert.deepEqual(audit.inputs,data.inputs);
    assert.equal(audit.bridge.at(-1).net,data.historical.net);
    for(const [i,row] of audit.bridge.entries()){
      close(row.net,row.paid-row.fees);
      if(i)close(row.change,row.net-audit.bridge[i-1].net);
    }
  });
}
test('shared bankroll debits both systems before any payout each day',()=>{
  assert.equal(tail.reconciled,true);
  assert.equal(combined.verifiedStandalone,true);
  for(const select of modes){
    const portfolio=select(combined);
    const h=portfolio.historical;
    close(h.cashPeak,-Math.min(...h.dailyBeforeReceipts));
    let last=0,fees=0,received=0;
    h.dailyNet.forEach((net,i)=>{
      const before=h.dailyBeforeReceipts[i];
      assert.ok(before<=last && before<=net);
      fees+=last-before;
      received+=net-before;
      last=net;
    });
    close(fees,h.fees);
    close(received,h.paid);
    for(const k of ['historical','coin','bootstrap']){
      const f=select(get('five'))[k], p=select(get('perps'))[k];
      portfolio[k].dailyNet.forEach((v,i)=>close(v,f.dailyNet[i]+p.dailyNet[i]));
    }
  }
});
