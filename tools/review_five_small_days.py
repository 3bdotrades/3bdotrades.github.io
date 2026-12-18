"""Paired, offline small funded day sensitivity. No bot, credentials, account or network interface."""
from pathlib import Path
from functools import lru_cache
from bisect import bisect_left
import argparse
import json
import random
import time
import statistics
from decimal import Decimal as D
from review_five_no_edge import draws, BLOCK_COIN_SEED
from review_five_readiness import CASES, Simulation, SEED, base, block_indices, aggregate, AUDIT, q, MINUTE, load

STYLES=('current','planned','net','points')
METHODS=('engine','coin','coinBlocks','switch')
CASETYPES=('standardDelay','standard')
SIZES=(25,50)

def small_plan(rule,original,kind,size,st,style,slip):
    """Only change the small-day stop if strictly inside the remaining loss limit."""
    if style not in STYLES: raise ValueError(style)
    p=original(kind,size,st)
    if not p or style=='current' or kind!='funded' or p['day']!='small':
        return p
    if p['contract']!='NQ' or p['qty']!=1 or p['gain']!=rule.RULES[size]['small']:
        raise ValueError('Unexpected small day')
    pts=(p['gain']-rule.fee_of(1))/rule.NQ_USD
    if style=='net':
        pts-=D(str(slip))
    elif style=='points':
        pts=p['target_pts']
    if pts<=0 or pts%rule.TICK!=0:
        raise ValueError('Invalid tick')
    if pts>=p['max_loss_pts']:
        return p
    return dict(p,stop_pts=pts,loss=pts*rule.NQ_USD+rule.fee_of(1))

def make_sim(case,style):
    if case not in CASETYPES or style not in STYLES: raise ValueError((case,style))
    sim=Simulation(CASES[case])
    assert not sim.case.strict and not sim.case.pro_expiry and not sim.case.sale
    if len(sim.days)!=101 or sim.signal_count!=980: raise ValueError('Changed inputs')
    rule=sim.r
    orig=rule.day_plan
    if style!='current':
        rule.day_plan=lambda k,s,r:small_plan(rule,orig,k,s,r,style,sim.case.slip)
    return sim

def target_first(sim):
    """Sensitivity only. A tied funded small bar might have hit the target first."""
    rule=sim.r
    _,_,_,times,(opens,highs,lows,_)=load()
    event=sim.event
    @lru_cache(maxsize=100000)
    def alt(kind,size,record,k,fl,side):
        result,rec,free=event(kind,size,record,k,fl,side)
        if kind!='funded':
            return result,rec,free
        p=rule.day_plan(kind,size,dict(record))
        if p['day']!='small':
            return result,rec,free
        stop=float(p['stop_pts'] if p['stop_pts'] is not None else p['max_loss_pts'])
        target=float(p['target_pts'])
        entry=side*opens[k]+sim.case.slip
        j=bisect_left(times,free-2*MINUTE)
        if j<k or times[j]!=free-2*MINUTE or times[j]>=fl:
            return result,rec,free
        low,high=(lows[j],highs[j]) if side==1 else (-highs[j],-lows[j])
        if low<=entry-stop and side*opens[j]>entry-stop and high>=entry+target:
            st=rule.apply(size,dict(record),D(str(target))*rule.NQ_USD,1,'')
            return rule.status(kind,size,st),base.freeze(st),free
        return result,rec,free
    sim.event=alt

def period(trace,p):
    # All calendar gap receipts come before the observed morning purchase.
    high=trace[49][2]
    fees=trace[49][3]
    dd=0
    for r in trace[50:]:
        high=max(high,r[1]+(r[3]-fees))
        dd=max(dd,high-r[1])
        high=max(high,r[2])
        fees=r[3]
    end=[0]+[r[2] for r in trace]
    changes=[end[j+21]-end[j] for j in range(81)]
    assert min(changes)==p['worst21'] and p['peak']==-min(r[1] for r in trace)
    assert p['net']==p['paid']-p['fees']==end[-1]
    assert dd<=p['drawdown']
    late=changes[50:]
    return dict(early=-min(r[1] for r in trace[:50]),reserve=dd,
                lateWorst=min(late),lateNeg=sum(x<0 for x in late),
                survive=p['peak']<=8000 and dd<=6000)

def detail(sim,prefer_target=False):
    # In the ambiguous-bar sensitivity only, reroute the rest of the path
    # after resolving an uncertain small-day fill in favor of the target.
    rule=sim.r
    old=sim.event
    _,_,_,ts,arr=load()
    o,h,l,_=arr
    small=[]
    def event(kind,size,record,k,fl,side):
        tr,rec,free=old(kind,size,record,k,fl,side)
        if kind!='funded': return tr,rec,free
        p=rule.day_plan(kind,size,dict(record))
        if p['day']!='small': return tr,rec,free
        stop=float(p['stop_pts'] if p['stop_pts'] is not None else p['max_loss_pts'])
        target=float(p['target_pts'])
        slip=sim.case.slip
        entry=side*o[k]+slip
        from review_five_readiness import walk
        pts,end,stopped=walk(ts,arr,k,fl,side,stop,target,slip)
        assert end+MINUTE==free
        j=bisect_left(ts,end-MINUTE)
        tie=stopped and ts[j]==end-MINUTE and (h[j] if side==1 else -l[j])>=entry+target and side*o[j]>entry-stop
        if tie and prefer_target:
            pts=target
            st=rule.apply(size,dict(record),D(str(pts))*rule.NQ_USD,1,'')
            tr,rec=rule.status('funded',size,st),base.freeze(st)
        small.append((size,round(pts*20-5,2),tie,p['stop_pts'] is None))
        return tr,rec,free
    sim.event=event
    trace=[]
    try:
        p=sim.run(5,trace=trace)
    finally:
        sim.event=old
    stats={}
    for size in SIZES:
        xs=[r for r in small if r[0]==size]
        stats[str(size)]={'count':len(xs),'wins':sum(x[1]>0 for x in xs),'losses':sum(x[1]<0 for x in xs),
                 'ambiguous':sum(x[2] for x in xs),'roomTighter':sum(x[3] for x in xs),
                 'tradePnL':sum(x[1] for x in xs),'min':min((x[1] for x in xs),default=None)}
    return dict(path=p,small=stats,ledger=trace,**period(trace,p))

def paired(rows):
    n=len(rows)
    r=aggregate(rows)
    r.update(p99Startup=q([x['early'] for x in rows],.99),p99Reserve=q([x['reserve'] for x in rows],.99),
             p99Worst21Late=q([-x['lateWorst'] for x in rows],.99),maxReserve=max(x['reserve'] for x in rows),
             lateNegRate=sum(x['lateNeg'] for x in rows)/(31*n),anyLateNeg=sum(x['lateNeg']>0 for x in rows)/n,
             coverage=sum(x['survive'] for x in rows)/n)
    return r

def run(case,method,styles,runs,out,optimistic=False):
    start=time.monotonic()
    sims={k:make_sim(case,k) for k in styles}
    root=next(iter(sims.values()))
    row=dict(case=case,method=method,n=runs,inputs=dict(AUDIT),days=len(root.days),signals=root.signal_count,
             history={k:detail(s) for k,s in sims.items()},alternate={k:detail(s,True) for k,s in sims.items()})
    if method=='history':
        (out/f'{case}-history.json').write_text(json.dumps(row,indent=2),encoding='utf8')
        return
    row["targetFirst"]=optimistic
    if optimistic:
        for key,sim in sims.items():
            target_first(sim)
            assert sim.run(5)==row["alternate"][key]["path"]
    ids=block_indices(len(root.days),runs,seed=SEED,width=5)
    data={k:[] for k in styles}
    for i in range(runs):
        idx=coins=signs=None
        if method!='coin': idx=next(ids)
        if method=='coin':
            rng=random.Random(base.SEED+i)
            coins=[1 if rng.random()<.5 else -1 for _ in range(root.signal_count)]
        elif method in ('coinBlocks','switch'):
            signs=draws(root,idx,random.Random(BLOCK_COIN_SEED+i))
            if method=='switch':
                for d in range(50): signs[d]=[r[4] for r in root.sessions[idx[d]]]
        for key,sim in sims.items():
            t=[]
            p=sim.run(5,idx,coin=coins,trace=t,occurrences=signs)
            data[key].append(dict(**p,**period(t,p)))
    row['stats']={k:paired(v) for k,v in data.items()}
    if 'current' in styles:
        baseline=data['current']
        row['difference']={}
        for k,v in data.items():
            if k=='current': continue
            d=[a['net']-b['net'] for a,b in zip(v,baseline)]
            row['difference'][k]=dict(mean=statistics.fmean(d),median=statistics.median(d),
                positive=sum(x>0 for x in d)/runs,ties=sum(x==0 for x in d)/runs)
    for k,stats in row['stats'].items():
        print(case,method,k,runs,'full',stats['full']['mean'],'late',stats['running']['mean'],'peak99',stats['peak']['p99'],
              'res99',stats['p99Reserve'],'21loss',stats['p99Worst21Loss'],'elapsed',round(time.monotonic()-start,1),flush=True)
    suffix="-targetFirst" if optimistic else ""
    (out/f'{case}-{method}-{"_".join(styles)}{suffix}.json').write_text(json.dumps(row,separators=(',',':'),allow_nan=False),encoding='utf8')

if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('case',choices=CASETYPES)
    a.add_argument('method',choices=METHODS+('history',))
    a.add_argument('--styles',nargs='+',choices=STYLES,default=['current','planned','net'])
    a.add_argument('--runs',type=int,default=10000)
    a.add_argument('--out',type=Path,required=True)
    a.add_argument('--target-first',action='store_true')
    args=a.parse_args()
    if args.runs<1 or not args.out.is_dir():a.error('Need positive run count and an existing output directory')
    run(args.case,args.method,args.styles,args.runs,args.out,args.target_first)
