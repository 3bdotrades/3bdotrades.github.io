"""Private sensitivity for the manual-trading decision. No publication or live I/O."""
import argparse
import csv
import json
from datetime import date
from functools import lru_cache
from pathlib import Path
from statistics import fmean

import review_perps as pp
from review_inputs import AUDIT, RP, block_indices, load


def run(out):
    current=json.loads(pp.OUT.read_text(encoding='utf8'))
    days, gos, _, times, arr = load()
    assert AUDIT == current['inputs']
    stream=[[(g['e'],g['fill'],g['side']) for g in gos[d]] for d in days]
    signals={g['e']:g for d in days for g in gos[d]}
    dates=[date.fromisoformat(d).toordinal() for d in days]
    samples=list(block_indices(len(days),1000))
    firms=[f for f in pp.FIRMS if f.key!='tradeify']
    assert len(firms)==3

    @lru_cache(maxsize=250000)
    def walk(entry,side,tp):
        return RP.walk(times,arr,signals[entry],side,pp.STOP,tp)

    header=['Plan','Scenario','Directions','Runs','Opening USD','Cash P99 USD','Most cash USD',
            'Net USD 102','Full per 21 USD','Later per 21 USD','Lowest net USD',
            'Worst 21 USD','Profitable %']
    results=[]
    for scenario,source in [('Baseline',current),('Stress',current['stress'])]:
        a=source['assumptions']
        steps=[pp.transitions(f,a['stopSlip'],walk,arr[0]) for f in firms]
        gaps=pp.settlement_gaps(dates)

        def replay(direction):
            books=[pp.Book(f,step,len(days),a['settlementDays'],gaps=gaps)
                   for f,step in zip(firms,steps,strict=True)]
            peak=0
            daily=[]
            for i,(day,entries) in enumerate(zip(dates,direction,strict=True)):
                for b in books:
                    b.open_day(day,evening=True)
                peak=max(peak,-sum(b.cash for b in books))
                for b in books:
                    b.trade_day(i,day,entries)
                daily.append(round(sum(b.cash for b in books),2))
            return dict(net=daily[-1],peak=round(peak,2),late=daily[-1]-daily[50],
                        worst=pp.worst_from_start(daily))

        for tag,name in [('historical','Engine 4 history'),('bootstrap','Engine 4 resampled'),('coin','Coin flip')]:
            doc=source[tag]
            if tag=='historical':
                rows=[replay(stream)]
            elif tag=='bootstrap':
                rows=[replay([stream[i] for i in ix]) for ix in samples]
            else:
                rows=[replay(pp.coin_stream(stream,pp.COIN_SEED+k)) for k in range(1000)]
            n=len(rows)
            avg=fmean(r['net'] for r in rows)
            late=fmean(r['late'] for r in rows)*21/51
            expected=sum(doc['byFirm'][f.key]['net' if n==1 else 'meanNet'] for f in firms)
            expected_late=sum(doc['byFirm'][f.key]['pace' if n==1 else 'meanPace'] for f in firms)
            assert abs(expected-avg)<.021 and abs(expected_late-late)<.021
            peaks=sorted(r['peak'] for r in rows)
            row=['E8 + Propr + MyFundedPerps',scenario,name,n,round(sum(f.evalSeats*f.fee for f in firms),2),
                 peaks[989] if n>1 else '',peaks[-1],round(avg,2),round(avg*21/102,2),round(late,2),
                 min(r['net'] for r in rows) if n>1 else '',min(r['worst'] for r in rows),
                 round(sum(r['net']>0 for r in rows)*100/n,1) if n>1 else '']
            print(row,flush=True)
            results.append(row)
    with (out/'perps-without-tradeify.csv').open('w',encoding='utf-8-sig',newline='') as file:
        writer=csv.writer(file)
        writer.writerow(header)
        writer.writerows(results)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('out', type=Path)
    run(parser.parse_args().out)
