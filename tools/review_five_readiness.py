"""Offline new The5ers DayTrade risk audit. No account, web, order or live state access.
Reconstruct fresh evaluation cash from frozen input, optionally reprice with strict
consistency, full-price replacements, inactivity, one-minute delay and slower cash.
With -B, writes only result JSON in the destination specified by the caller.
"""
import argparse
import importlib.util
import json
import math
import random
import statistics
import time
from dataclasses import dataclass
from datetime import date
from decimal import Decimal as D
from functools import lru_cache
from pathlib import Path
import review_five as base
from review_inputs import load, AUDIT, block_indices

MINUTE = 60_000_000_000
LIST = {25:57, 50:97}
SALE = {25:49, 50:83}
SEED = 4242601

@dataclass(frozen=True)
class Case:
    strict: bool = False
    lag: int = 2
    slip: float = .25
    delay: int = 0
    pro_expiry: bool = False
    published_timing: bool = False
    sale: bool = False
    width: int = 5
    keep_last: bool = False
    rebuy: bool = True
    from_request: bool = False
    allow_day14: bool = False

CASES = {
    'reference':Case(published_timing=True, keep_last=True),
    'standard':Case(),
    'strict':Case(strict=True),
    'adverse':Case(True,5,.50,1,True),
    'blocks10':Case(True,5,.50,1,True,width=10),
    'friction':Case(False,5,.50,1,True),
    'costOnly':Case(True,5,.50,0,True),
    'sale':Case(sale=True),
    'strictDelay':Case(True,5,.50,1,False),
    'standardDelay':Case(False,5,.50,1,False),
    'first':Case(rebuy=False),
    'firstStrict':Case(strict=True,rebuy=False),
    'request':Case(strict=True,from_request=True),
    'grace':Case(True,5,.50,1,True,allow_day14=True),
}

def model(case):
    # Private copy of pure planning functions. Never alter the imported module.
    spec=importlib.util.spec_from_file_location('offline_rules',base.DP.__file__)
    rule=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rule)
    original=rule.status
    def status(kind,size,state):
        result=original(kind,size,state)
        if case.strict and result=='passed' and not rule.consistent(state):
            return 'trade'
        return result
    rule.status=status
    if not case.published_timing:
        # Official example 50,200 - 2,000 = 48,200 (stricter than 96%).
        rule.room=lambda size,st:D(st['usd'])-D(st['peak'])+rule.RULES[size]['max_loss']
    return rule

@dataclass(slots=True)
class Account:
    size: int
    phase: str='buy'
    record: tuple=base.FRESH
    ready: int=0
    last: int=0
    anchor: int=0
    due: int=0
    first: bool=True

def q(values,p):
    vals=sorted(values)
    return vals[math.ceil(len(vals)*p)-1]

def walk(t,arr,k,fl,side,stop,target,slip):
    """Use the cutoff open. Never observe prices later in the cutoff bar."""
    o,h,l,c=arr
    entry=side*o[k]+slip
    for j in range(k,len(t)):
        op=side*o[j]
        if t[j]>=fl:
            if t[j]!=fl:
                raise ValueError('Missing flatten bar')
            return op-slip-entry,t[j],False
        low,high=(l[j],h[j]) if side==1 else (-h[j],-l[j])
        # Treat an ambiguous bar as a stop and reserve the whole exit bar.
        if low<=entry-stop:
            return min(op-entry,-stop)-slip,t[j]+MINUTE,True
        if high>=entry+target:
            return target,t[j]+MINUTE,False
    raise ValueError('Incomplete trade window')

class Simulation:
    def __init__(self, case, *, forward=None):
        self.case=case
        if forward is None:
            days,gos,bars,t,arr=load()
            j=json.loads(base.OUTPUT.read_bytes())
            if j['inputs']!=AUDIT:
                raise ValueError('Frozen source changed, re-audit')
            if not case.keep_last:
                if days[-1]!='2026-12-14': raise ValueError('Review disputed day')
                days=days[:-1]
        else:
            days,gos,t,arr=forward
            if tuple(days)!=('2026-12-15','2026-12-16'):
                raise ValueError('Check the forward session calendar first')
        self.days=days
        self.original=sim=base.Replay(days,gos,t,arr,settlement_calendar=forward is None)
        self.dates=[d.toordinal() for d in sim.dates]
        self.open=[d.toordinal() for d in sim.open_days]
        self.index=sim.session_index
        self.price=SALE if case.sale else LIST
        self.r=rule=model(case)
        self.sessions=[]
        self.signal_count=0
        self.skipped=0
        for sess in sim.sessions:
            out=[]
            for ordinal,row in sess:
                k=row['e']+case.delay
                if (k>=len(t) or t[k]!=row['fill']+case.delay*MINUTE or t[k]>=row['fl']
                      or (case.delay and base.RP.S.entry_block(base.RP.pd.Timestamp(t[k],unit='ns',tz='UTC')))):
                    self.skipped+=1
                    continue
                out.append((t[k],self.signal_count,k,row['fl'],row['side']))
                self.signal_count+=1
            self.sessions.append(out)
        @lru_cache(maxsize=32768)
        def plan(kind,size,record):
            p=rule.day_plan(kind,size,dict(record))
            whole=p['stop_pts'] is None
            return p['qty'],float(p['max_loss_pts'] if whole else p['stop_pts']),float(p['target_pts']),whole
        @lru_cache(maxsize=65536)
        def advance(kind,size,record,qty,points,dead):
            st=rule.apply(size,dict(record),D(str(points))*rule.NQ_USD*qty,qty,'')
            if dead or rule.room(size,st)<=0:
                return 'lost',base.FRESH
            return rule.status(kind,size,st),base.freeze(st)
        @lru_cache(maxsize=150000)
        def event(kind,size,record,k,fl,side):
            qty,stop,target,whole=plan(kind,size,record)
            if case.published_timing:
                points,why,exit_time=sim.walk(k,fl,side,stop,target)
                stopped=why=='stop'
            else:
                points,exit_time,stopped=walk(t,arr,k,fl,side,stop,target,case.slip)
            result,next_state=advance(kind,size,record,qty,points,whole and stopped)
            return result,next_state,exit_time+MINUTE
        self.event=event

    def run(self,n,indices=None,coin=None,trace=None,*,occurrences=None):
        # A sampled date can occur repeatedly. Direction draws for each
        # occurrence include skipped signals and are independent of routing.
        if occurrences is not None and coin is not None:
            raise ValueError("Use either source directions or occurrence directions")
        if coin is not None and indices is not None:
            raise ValueError("Use independent occurrence directions for resampled dates")
        if occurrences is not None and len(occurrences)!=len(self.days):
            raise ValueError("Incomplete direction schedule")
        c=self.case
        accounts=[Account(k) for k in (25,)*n+(50,)*n]
        cash=need=fees=receipts=evals=trades=passes=paid=expired=void=first_lost=0
        first_paid=None
        wealth_high=drawdown=0
        series=[]
        by_day=self.open
        def settle(a,i):
            nonlocal cash,receipts,paid,first_paid
            if first_paid is None: first_paid=i+1
            cash+=a.due
            receipts+=a.due
            paid+=1
            a.due=0
            if not c.from_request: a.anchor=by_day[a.ready]
            a.phase='buy' if dict(a.record)['paid']>=self.r.MAX_PAYOUTS else 'funded'
            if a.phase=='buy': a.first=False
        for i,source in enumerate(range(len(self.days)) if indices is None else indices):
            today,session=self.dates[i],self.index[i]
            queue=[]
            fees_at_open=fees
            for a in accounts:
                if a.phase=='retired': continue
                # Gaps consume calendar time. Settle earlier cash before the next purchase.
                if a.phase=='pending' and a.ready<session and (not c.pro_expiry or by_day[a.ready]-a.last<14+c.allow_day14):
                    settle(a,i)
                if a.phase=='funded' and a.anchor==0 and session>=a.ready:
                    a.anchor=a.last=by_day[a.ready]
                if (not c.published_timing and a.phase!='buy' and a.last
                      and (a.phase=='eval' or c.pro_expiry) and today-a.last>=14+c.allow_day14):
                    expired+=1
                    if a.first: first_lost+=1
                    void+=a.due
                    a.first=False
                    a.due=0
                    a.phase='buy'
                if a.phase=='buy':
                    if not c.rebuy and i:
                        a.phase='retired'
                        continue
                    fee=100*self.price[a.size]
                    cash-=fee
                    fees+=fee
                    evals+=1
                    a.phase,a.record,a.ready,a.anchor,a.last='eval',base.FRESH,session,0,today
            # A cash receipt on an unobserved weekday precedes today's buys.
            wealth_high=max(wealth_high,cash+(fees-fees_at_open))
            need=max(need,-cash)
            drawdown=max(drawdown,wealth_high-cash)
            before=cash
            for a in accounts:
                if a.phase=='retired' or session<a.ready: continue
                if a.phase=='waiting':
                    if today-a.anchor<14: continue
                    a.due,a.record=base.payout(a.size,a.record)
                    if c.from_request: a.anchor=today
                    a.phase,a.ready='pending',session+c.lag
                if a.phase=='pending':
                    if session==a.ready: settle(a,i)
                    continue
                queue.append(a)
            queue.sort(key=lambda a:(a.phase!='funded',a.size))
            free=-1
            used=0
            flips=None if occurrences is None else occurrences[i]
            if flips is not None and len(flips)!=len(self.sessions[source]):
                raise ValueError("Missing directions for sampled session")
            for pos,(fill,ordinal,k,fl,direction) in enumerate(self.sessions[source]):
                if used==len(queue): break
                if fill<free: continue
                a=queue[used]
                used+=1
                trades+=1
                a.last=today
                side=flips[pos] if flips is not None else direction if coin is None else coin[ordinal]
                transition,a.record,free=self.event(a.phase,a.size,a.record,k,fl,side)
                if transition=='lost':
                    if a.first: first_lost+=1
                    a.first=False
                    a.phase='buy'
                elif transition=='passed':
                    passes+=1
                    a.phase,a.record,a.ready,a.anchor,a.last='funded',base.FRESH,session+2,0,0
                elif transition=='payout':
                    a.phase='waiting'
                elif transition!='trade':
                    raise ValueError(transition)
            wealth_high=max(wealth_high,cash)
            series.append(cash)
            if trace is not None:
                trace.append([self.days[i],before/100,cash/100,fees/100,receipts/100,evals,passes,paid,expired])
        assert cash==receipts-fees and need<=fees
        split=len(series)//2
        pace=round((cash-(series[split-1] if split else 0))*21/(len(series)-split)/100,2)
        worst21=min((series[j]-(series[j-21] if j>=21 else 0) for j in range(20,len(series))),default=None)
        return dict(net=cash/100, peak=need/100, fees=fees/100, paid=receipts/100, worst21=worst21/100 if worst21 is not None else None,
                    full=round(cash*21/len(series)/100,2),running=pace,drawdown=drawdown/100,
                    evals=evals,trades=trades,passes=passes,payouts=paid,expired=expired,void=void/100,
                    firstLost=first_lost,firstObservedPaid=first_paid)

def aggregate(paths):
    rows=list(paths)
    n=len(rows)
    out=dict(paths=n,lossRate=sum(x['net']<0 for x in rows)/n,
             noPayRate=sum(x['payouts']==0 for x in rows)/n,
             runningLossRate=sum(x['running']<0 for x in rows)/n)
    for k in ('net','peak','fees','worst21','running','full','drawdown','evals','expired','void','payouts','passes','firstLost'):
        arr=sorted(x[k] for x in rows)
        out[k]=dict(mean=round(statistics.fmean(arr),2),p01=q(arr,.01),p50=q(arr,.50),
                    p99=q(arr,.99),low=arr[0],high=arr[-1])
    out['p99NetLoss']=max(0,q([-x['net'] for x in rows],.99))
    out['p99Worst21Loss']=max(0,q([-x['worst21'] for x in rows],.99))
    out['p99LossRunning']=max(0,q([-x['running'] for x in rows],.99))
    bound=out['peak']['p99']
    out['tailMeanCash']=round(statistics.mean(sorted((x['peak'] for x in rows),reverse=True)[:math.ceil(.01*n)]),2)
    out['above']=sum(x['peak']>bound for x in rows)
    out['maxPeakIndex']=max(range(n),key=lambda j:rows[j]['peak'])
    return out

def audit(name,n,runs,coins):
    case=CASES[name]
    sim=Simulation(case)
    trace=[]
    history=sim.run(n,trace=trace)
    def samples():
        return block_indices(len(sim.days),runs,seed=SEED,width=case.width)
    stats=aggregate(sim.run(n,ix) for ix in samples())
    worst=[]
    idx=next(s for j,s in enumerate(samples()) if j==stats['maxPeakIndex'])
    worst_result=sim.run(n,idx,trace=worst)
    assert worst_result['peak']==stats['peak']['high']==-min(r[1] for r in worst)
    result=dict(name=name,settings=vars(case),each=n,days=len(sim.days),start=sim.days[0],end=sim.days[-1],
                inputHash=AUDIT['inputHash'],signals=sim.signal_count,skipped=sim.skipped,
                history=history,historyLedger=trace,engine=stats,highestCashPath=worst,highestCashResult=worst_result,
                ledgerColumns=['session','before_receipts','end_cash','fees','cash_received','purchases','passes','payments','expired'])
    if coins:
        def worlds():
            for i in range(coins):
                rng=random.Random(base.SEED+i)
                yield sim.run(n,coin=[1 if rng.random()<.5 else -1 for _ in range(sim.signal_count)])
        result['coin']=aggregate(worlds())
    return result

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case',choices=list(CASES))
    parser.add_argument('--each',type=int,nargs='+',choices=[1,4,5],default=[1,4])
    parser.add_argument('--runs',type=int,default=10000)
    parser.add_argument('--coins',type=int,default=0)
    parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args()
    if args.runs<1 or args.coins<0: parser.error('Invalid count')
    for n in args.each:
        start=time.monotonic()
        report=audit(args.case,n,args.runs,args.coins)
        path=args.out/f'{args.case}-{n}.json'
        path.write_text(json.dumps(report,separators=(',',':'),allow_nan=False),encoding='utf8')
        print(path.name,report['history']['net'],report['engine']['peak']['p99'],round(time.monotonic()-start,1),flush=True)
