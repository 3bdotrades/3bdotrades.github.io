"""Export two separate systems with no shared capital assumptions between them."""
import argparse
import csv
import json
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

SITE = Path(__file__).resolve().parents[1]


def money(val):
    return '' if val is None else format(val, '.2f')


def export(out, *, perps_only=False):
    out.mkdir(parents=True, exist_ok=True)
    summary_name = 'perps-results.csv' if perps_only else 'cash-by-system.csv'
    ledger_name = 'perps-daily-cash.csv' if perps_only else 'daily-cash-by-system.csv'
    with (out / summary_name).open('w', encoding='utf-8-sig', newline='') as sf, \
            (out / ledger_name).open('w', encoding='utf-8-sig', newline='') as df:
        summary, ledger = csv.writer(sf, lineterminator='\n'), csv.writer(df, lineterminator='\n')
        summary.writerow(['System','Scenario','Directions','Paths','Opening purchase USD',
                          'Cash P99 USD','Largest shortfall USD','Net USD 102 sessions',
                          'Full per 21 USD','Last 51 per 21 USD','First 51 net USD','Last 51 net USD',
                          'Lowest net USD','Lowest full per 21 USD','Lowest later per 21 USD',
                          'Worst 21 USD','Worst 21 in later half USD','Profitable %','Profitable later %'])
        ledger.writerow(['Historical replay','Scenario','Session','Date','Prior close USD',
                         'Receipts between sessions USD','Purchases USD','Cash before receipts USD',
                         'Same-day receipts USD','Closing net USD','Peak cash required so far USD'])
        for name, key in [('The5ers','five'), ('Perps','perps')]:
            if perps_only and key!='perps':
                continue
            d = json.loads((SITE / 'data' / f'review-{key}.json').read_text(encoding='utf8'),parse_float=Decimal)
            if key=='perps':
                assert set(d['firms']) == {'e8','propr','mfp'}
                name = 'Perps (E8 + Propr + MyFundedPerps)'
            w = d['window']
            assert w['days']==102 and w['paceDays']==51
            for case,r in [('Baseline',d), ('Stress',d['stress'])]:
                h=r['historical']
                start=h.get('firstBuy',d['assumptions'].get('buyFirstDay'))
                assert start == -h['dailyBeforeReceipts'][0]
                for row, v in [('Engine 4 history',h), ('Engine 4 resampled',r['bootstrap']), ('Coin flip',r['coin'])]:
                    first=v['dailyNet'][50]
                    last=v['dailyNet'][-1]-first
                    assert first+last==v.get('net',v.get('meanNet'))
                    vals = [start, v.get('p99CashPeak'), v.get('maxCashPeak',v.get('cashPeak')), first+last,
                            v.get('meanFullPace',v.get('fullPace')),v.get('meanPace',v.get('pace')),first,last,
                            v.get('minNet'),v.get('minFullPace'),v.get('minPace'),v['worst21All'],v['worst21'],
                            v['profitRate']*100 if 'profitRate' in v else None,
                            v['secondProfitRate']*100 if 'secondProfitRate' in v else None]
                    summary.writerow([name,case,row,v.get('runs',1),*map(money,vals)])
                peak=previous=fees=receipts=0
                between=h.get('dailyGapReceipts', h.get('dailyBetweenReceipts'))
                for i,(stamp, opening, b, close) in enumerate(zip(w['dates'],between,h['dailyBeforeReceipts'],h['dailyNet'],strict=True)):
                    fee = previous+opening-b
                    paid = close-b
                    assert min(fee, paid, opening)>=0
                    peak=max(peak,-b)
                    ledger.writerow([name,case,i+1,stamp,*map(money,[previous,opening,fee,b,paid,close,peak])])
                    previous=close
                    fees+=fee
                    receipts+=opening+paid
                assert receipts==h['paid'] and receipts-fees==h['net'] and peak==h['cashPeak']
    if perps_only:
        return
    with ZipFile(out / 'replay-source-separate.zip','w',compression=ZIP_DEFLATED) as archive:
        for pattern in ('tools/review_*.py','tools/test_review_*.py','tools/test_review_results.cjs',
                        'data/review-*.json','tools/export_independent_ledgers.py'):
            for file in sorted(SITE.glob(pattern)):
                if 'combined' not in file.name and file.name != 'review_without_tradeify.py':
                    archive.write(file,file.relative_to(SITE).as_posix())
        archive.writestr('README.txt',
            'Offline review for The5ers and Perps, 16 December 2026.\n'
            'Use the research Python environment and Node from the original roadmap-site folder.\n'
            'Run python -B tools/review_all.py for checks. Add --write to rebuild the reports.\n'
            'Regeneration requires the private research engine, price files and Engine 4 archive.\n'
            'See tools/review_inputs.py for REVIEW_WIP and E4_HISTORY. The archive excludes those inputs.\n'
            'Run python -B tools/export_independent_ledgers.py OUTDIR to export the CSV files again.\n'
            'Use --perps-only on the exporter for just the current Perps CSV files.\n'
            'The CSV rows for simulations use means for net and pace, individual percentiles for cash,\n'
            'and minimum values over the full sample for the worst results. Rounding is to cents.\n'
            'Each daily row belongs to one independent historical path. Never sum the scenarios.\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('out', type=Path)
    parser.add_argument('--perps-only', action='store_true')
    args=parser.parse_args()
    export(args.out, perps_only=args.perps_only)
