"""Offline random-direction stress tests for fresh DayTrade accounts only."""
import argparse
import json
from pathlib import Path
import random
from time import monotonic
from review_five_readiness import CASES, Simulation, SEED, base, block_indices, aggregate, AUDIT

SCENARIOS=('standard','standardDelay','friction','first')
KINDS=('fixed','blocks')
BLOCK_COIN_SEED=7134000

def draws(sim,indices,rng):
    """Draw once per eligible occurrence before routing, even for repeated days."""
    return [[1 if rng.random()<.5 else -1 for _ in sim.sessions[src]] for src in indices]

def run_case(name,kind,n,runs):
    if name not in SCENARIOS or CASES[name].strict or kind not in KINDS or runs<1 or n not in (1,4,5):
        raise ValueError("Expected new evaluation with consistency on Pro only")
    sim=Simulation(CASES[name])
    state=dict(sim.r.blank(),days=5,usd='3000',cum='3000',best='2360',peak='3000')
    assert sim.r.status('eval',50,state)=='passed' and sim.r.status('funded',50,state)=='trade'
    fixed=kind=='fixed'
    seed=base.SEED if fixed else BLOCK_COIN_SEED
    indexes=(None for _ in range(runs)) if fixed else block_indices(len(sim.days),runs,seed=SEED,width=5)
    def run(i,idx,trace=None):
        rng=random.Random(seed+i)
        if fixed:
            return sim.run(n,coin=[1 if rng.random()<.5 else -1 for _ in range(sim.signal_count)],trace=trace)
        return sim.run(n,idx,occurrences=draws(sim,idx,rng),trace=trace)
    paths=[]
    worstIndex=None
    highest=-1
    for i,idx in enumerate(indexes):
        p=run(i,idx)
        if p['peak']>highest:
            highest=p['peak']
            worstIndex=idx
        paths.append(p)
    stats=aggregate(paths)
    trace=[]
    worst=run(stats['maxPeakIndex'],worstIndex,trace)
    assert worst==paths[stats['maxPeakIndex']]
    assert all(r['net']==r['paid']-r['fees'] and r['fees']>=r['peak']>=max(0,-r['net']) for r in paths)
    assert len(paths)==runs and len(trace)==len(sim.days)
    assert -min(x[1] for x in trace)==highest and trace[-1][2]==worst['net']
    assert stats['above']<=runs//100 and stats['p99NetLoss']<=stats['peak']['p99']
    assert all(x[4]-x[3]==x[2] and x[1]<=x[2] for x in trace)
    if name=='first':
        assert all(x['fees']==154*n for x in paths)
    # Inspect stability at fixed seeds; keep a cross-check against the prior 5k sample.
    half=aggregate(paths[:5000]) if runs>=5000 else None
    baseline=sim.run(n)
    return dict(scenario=name,method=kind,n_each=n,seed=seed,blockSeed=None if fixed else SEED,
        settings=vars(CASES[name]),days=len(sim.days),first=sim.days[0],last=sim.days[-1],
        signals=sim.signal_count,sourceHash=AUDIT['inputHash'],historical=baseline,
        random=stats,check5k=None if half is None else [half['net']['mean'],half['peak']['p99']],
        asGoodAsRecorded=sum(p['net']>=baseline['net'] for p in paths)/runs,
        maxCashResult=worst,columns=['session','before_payments','end_cash','costs','paid','purchases','passes','payouts','expired'],
        maxCashTrace=trace)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scenario',choices=SCENARIOS)
    parser.add_argument('kind',choices=KINDS)
    parser.add_argument('--each',type=int,nargs='+',default=[5,4,1])
    parser.add_argument('--runs',type=int,default=10000)
    parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args()
    for n in args.each:
        start=monotonic()
        row=run_case(args.scenario,args.kind,n,args.runs)
        target=args.out/f'{args.scenario}-{args.kind}-{n}.json'
        target.write_text(json.dumps(row,allow_nan=False,separators=(',',':')),encoding='utf8')
        print(target.name,row['random']['peak']['p99'],row['random']['net']['mean'],round(monotonic()-start,1),flush=True)
