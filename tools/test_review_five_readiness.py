"""The5ers isolated risk audit. All account state is synthetic."""
import unittest
from unittest.mock import patch
from datetime import date, timedelta
import review_five_readiness as audit

def synthetic(case,length,event,days=None):
    """Single eligible signal per seat and session. No source file or connection."""
    obj=object.__new__(audit.Simulation)
    obj.case=case
    obj.days=days or [(date(2026,7,13)+timedelta(days=i)).isoformat() for i in range(length)]
    obj.dates=[date.fromisoformat(d).toordinal() for d in obj.days]
    obj.open=list(range(obj.dates[0],obj.dates[-1]+1))
    obj.index=[obj.open.index(d) for d in obj.dates]
    obj.r=audit.model(case)
    obj.price=audit.LIST
    obj.sessions=[[(0,0,i,1,1),(2,1,i,1,1)] for i in range(length)]
    obj.event=event
    return obj

def fail(*args):
    return 'lost',audit.base.FRESH,1

class RiskTests(unittest.TestCase):
    def test_eval_consistency_and_isolation(self):
        strict=audit.model(audit.CASES['strict'])
        for size,win,goal,threshold in ((25,1060,1500,2650),(50,2360,3000,5900)):
            s=dict(strict.blank(),days=5,usd=str(goal),cum=str(goal),best=str(win),peak=str(goal))
            self.assertEqual(audit.base.DP.status('eval',size,s),'passed')
            self.assertEqual(strict.status('eval',size,s),'trade')
            self.assertIsNotNone(strict.day_plan('eval',size,s))
            s.update(usd=str(threshold),cum=str(threshold))
            self.assertEqual(strict.status('eval',size,s),'passed')

    def test_drawdown_is_fixed_high_water_distance(self):
        r=audit.model(audit.CASES['standard'])
        st=dict(r.blank(),usd='100',peak='200')
        self.assertEqual(r.room(50,st),1900)
        self.assertEqual(audit.base.DP.room(50,st),1908)

    def test_stop_wins_tie_and_flat_uses_open(self):
        x=[0,audit.MINUTE]
        a=[[100,101],[104,120],[95,88],[101,103]]
        result=audit.walk(x,a,0,audit.MINUTE,1,2,2,.25)
        self.assertEqual(result,(-2.25,audit.MINUTE,True))
        self.assertEqual(audit.walk(x,a,0,audit.MINUTE,1,6,6,.25),(.5,audit.MINUTE,False))
        self.assertEqual(audit.walk(x,a,0,audit.MINUTE,-1,6,6,.25),(-1.5,audit.MINUTE,False))

    def test_repeated_failure_charges_before_receipts(self):
        s=synthetic(audit.CASES['standard'],3,fail)
        r=s.run(1)
        self.assertEqual((r['fees'],r['peak'],r['net'],r['firstLost']),(462,462,-462,2))

    def test_no_replacement_limits_fees(self):
        s=synthetic(audit.CASES['firstStrict'],30,fail)
        r=s.run(1)
        self.assertEqual((r['fees'],r['peak'],r['evals'],r['trades']),(154,154,2,2))

    def test_expiry_on_exact_boundary(self):
        s=synthetic(audit.CASES['standard'],16,fail)
        s.sessions=[[]]*16
        self.assertEqual(s.run(1)['expired'],2)
        s.sessions[13]=[(0,0,13,1,1),(2,1,13,1,1)]
        self.assertEqual(s.run(1)['expired'],0)

    def test_settlement_clock_and_no_unpaid_claims(self):
        def profits(kind,size,record,k,*rest):
            if kind=='eval': return 'passed',audit.base.FRESH,1
            return 'payout',audit.base.freeze(dict(audit.base.DP.blank(),usd='2000')),1
        for days,cash in ((18,0),(19,1544)):
            s=synthetic(audit.CASES['standard'],days,profits)
            r=s.run(1)
            self.assertEqual(r['paid'],cash)
            self.assertEqual(r['peak'],154)
            self.assertEqual(r['net'],cash-154)
        s=synthetic(audit.CASES['adverse'],19,profits)
        self.assertEqual(s.run(1)['paid'],0)
        self.assertEqual(s.run(1)['expired'],2)

    def test_receipt_gap_high_and_graduation(self):
        def end_cycle(kind,size,record,k,*rest):
            if k>16: return fail()
            if kind=='eval': return 'passed',audit.base.FRESH,1
            return 'payout',audit.base.freeze(dict(audit.base.DP.blank(),usd='2000',paid=4)),1
        dates=[(date(2026,7,13)+timedelta(days=i)).isoformat() for i in [*range(17),20]]
        s=synthetic(audit.CASES['standard'],len(dates),end_cycle,dates)
        r=s.run(1)
        self.assertEqual(r['firstLost'],0)
        self.assertEqual(r['evals'],4)
        self.assertEqual(r['peak'],154)
        self.assertEqual(r['drawdown'],154)
        self.assertEqual(r['net'],2123-308)

    def test_nearest_rank_99(self):
        self.assertEqual(audit.q(range(1,101),.99),99)
        self.assertEqual(audit.q(range(1,10001),.99),9900)

    def test_reference_reconciles_every_day(self):
        sim=audit.Simulation(audit.CASES['reference'])
        def list_only(sizes,credits):
            return sum(audit.LIST[k] for k in sizes)*100,0
        with patch.object(audit.base,'buy_batch',list_only),patch.object(audit.base,'CREDIT',{25:0,50:0}):
            for n in (1,4,5):
                sim.original.sizes=(25,)*n+(50,)*n
                orig=sim.original.run(2)
                trace=[]
                run=sim.run(n,trace=trace)
                self.assertEqual(orig['dailyBeforeReceipts'],[r[1] for r in trace])
                self.assertEqual(orig['dailyNet'],[r[2] for r in trace])
                for key in ['evals','passes','payouts','net','fees','trades','paid']:
                    self.assertEqual(run[key],orig[key])
                self.assertEqual(run['peak'],orig['cashPeak'])

if __name__=='__main__':
    unittest.main()
