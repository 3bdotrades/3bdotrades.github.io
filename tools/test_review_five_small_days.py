"""Regression tests for the offline small funded-day comparison."""
import unittest
from decimal import Decimal as D
import review_five_small_days as test
from review_five_readiness import model, CASES

class SmallDay(unittest.TestCase):
    def setUp(self):
        self.r=model(CASES["standardDelay"])

    def plan(self,kind,size,st,style="net",slip=.5):
        return test.small_plan(self.r,self.r.day_plan,kind,size,st,style,slip)

    def good(self,kind,size,days):
        r=self.r
        st=r.blank()
        for i in range(days):
            p=r.day_plan(kind,size,st)
            st=r.apply(size,st,p["qty"]*p["target_pts"]*20,p["qty"],str(i))
        return st

    def test_evaluations_and_first_two_wins_are_unchanged(self):
        for kind in ("eval","funded"):
            for size in (25,50):
                for j in range(5 if kind=="eval" else 2):
                    st=self.good(kind,size,j)
                    for style in test.STYLES:
                        self.assertEqual(self.plan(kind,size,st,style),self.r.day_plan(kind,size,st))

    def test_after_cost_equality(self):
        for size,amt,stop in [(25,110,4.75),(50,160,7.25)]:
            for j in (2,3,4):
                state=self.good("funded",size,j)
                baseline=self.plan("funded",size,state,"current")
                self.assertEqual(baseline["loss"],595 if size==25 else 1245)
                for slip in (.25,.5):
                    p=self.plan("funded",size,state,"net",slip)
                    self.assertEqual((p["qty"],p["contract"],p["gain"]),(1,"NQ",amt))
                    self.assertEqual(p["loss"]+20*D(str(slip)),amt)
                    self.assertEqual(p["stop_pts"],stop+.50-slip)
                    self.assertEqual(p["target_pts"],baseline["target_pts"])
                    pre=self.plan("funded",size,state,"planned",slip)
                    self.assertEqual(pre["loss"],amt)
                    self.assertEqual(pre["stop_pts"],stop+.5)

    def test_trailing_limit_takes_priority(self):
        state=self.good("funded",25,2)
        state.update(peak='1650')
        p=self.plan("funded",25,state)
        self.assertEqual(p["day"],"small")
        self.assertIsNone(p["stop_pts"])
        self.assertEqual(p["room"],20)

    def test_payout_not_traded(self):
        for size in (25,50):
            st=self.good("funded",size,5)
            self.assertIsNone(self.plan("funded",size,st))

    def test_current_reproduces_stored_data(self):
        for case in ("standard","standardDelay"):
            sim=test.make_sim(case,'current')
            current=test.detail(sim)
            self.assertEqual(current["path"]["net"],18100 if case=="standard" else 13810.5)
            self.assertEqual(current["path"]["payouts"],30 if case=="standard" else 25)
            self.assertEqual(current["path"],test.detail(sim,True)["path"])
            self.assertEqual(current["path"],sim.run(5))

    def test_full_replay_and_intrabar_sensitivity(self):
        for case in ('standard','standardDelay'):
            sim=test.make_sim(case,'net')
            plain=test.detail(sim)
            alt=test.detail(sim,True)
            self.assertEqual(plain["path"]["net"],14312 if case=='standard' else 19261)
            self.assertEqual(sum(v['ambiguous'] for v in plain['small'].values()),10 if case=='standard' else 8)
            test.target_first(sim)
            self.assertEqual(sim.run(5),alt['path'])
            self.assertEqual(sim.run(5)['net'],15452 if case=='standard' else 18936)

if __name__=="__main__":
    unittest.main()
