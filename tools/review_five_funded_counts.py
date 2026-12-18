"""Pool simulated trade outcomes on small funded days, preserving initial seeds and routing."""
from pathlib import Path
from collections import Counter
from functools import lru_cache
import sys, json, random
from review_five_small_days import make_sim, SEED, block_indices, base, D

def run(method,style,dest):
    sim=make_sim('standardDelay',style)
    outcome=sim.event
    rule=sim.r
    counts=Counter()
    @lru_cache(maxsize=8192)
    def tag(size,r):
        return rule.day_plan('funded',size,dict(r))['day']=='small'
    @lru_cache(maxsize=131072)
    def classify(size,r,k,fl,side):
        status,next_state,_=outcome('funded',size,r,k,fl,side)
        if status=='lost':return 'account lost'
        gain=D(dict(next_state)['usd'])-D(dict(r)['usd'])
        if gain>=rule.RULES[size]['day_min']:return 'qualifies'
        if gain<0:return 'loss'
        return 'below minimum'
    def inspect(kind,size,r,k,fl,side):
        if kind=='funded' and tag(size,r):
            counts[(size,classify(size,r,k,fl,side))]+=1
        return outcome(kind,size,r,k,fl,side)
    sim.event=inspect
    total=0
    paths=10000
    source=block_indices(len(sim.days),paths,seed=SEED,width=5)
    for i in range(paths):
        if method=='coin':
            rng=random.Random(base.SEED+i)
            out=sim.run(5,coin=[1 if rng.random()<.5 else -1 for _ in range(sim.signal_count)])
        else:
            out=sim.run(5,next(source))
        total+=out['net']
    ref=json.loads((dest/f'standardDelay-{method}-current_planned_net.json').read_bytes())
    assert round(total/paths,2)==ref['stats'][style]['net']['mean']
    summary={}
    for n in (25,50):
        allrows=sum(q for (s,k),q in counts.items() if s==n)
        summary[n]={'total':allrows,'perPath':allrows/paths,'qualifies':counts[n,'qualifies']/allrows,
                    'failedAccountOnSmallTrade':counts[n,'account lost']/paths}
    print(method,style,summary,flush=True)
    (dest/f'counts-{method}-{style}.json').write_text(json.dumps(summary),encoding='utf8')
if __name__=='__main__':
    if len(sys.argv)!=4 or sys.argv[1] not in ['coin','engine'] or sys.argv[2] not in ['current','net']:
        raise SystemExit('Expected method, stop style and destination')
    run(sys.argv[1],sys.argv[2],Path(sys.argv[3]))
