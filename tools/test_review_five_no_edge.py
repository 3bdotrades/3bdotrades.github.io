"""Offline no-edge simulations. No personal accounts, orders or broker services."""
import unittest
from unittest.mock import Mock
from test_review_five_readiness import synthetic, fail
from review_five_no_edge import draws,run_case,SCENARIOS
from review_five_readiness import CASES,model,base,Simulation

class IndependentCoins(unittest.TestCase):
    def test_repeated_day_flips_are_new(self):
        observed=[]
        def outcome(*args):
            observed.append(args[-1])
            return fail()
        sim=synthetic(CASES['standard'],2,outcome)
        rng=Mock()
        rng.random.side_effect=(.1,.8,.9,.05)
        schedule=draws(sim,[0,0],rng)
        self.assertEqual(schedule,[[1,-1],[-1,1]])
        sim.run(1,[0,0],occurrences=schedule)
        self.assertEqual(observed,[1,-1,-1,1])

    def test_busy_signals_keep_their_draw(self):
        observed=[]
        def outcome(*args):
            observed.append(args[-1])
            return fail()
        sim=synthetic(CASES['standard'],2,outcome)
        sim.sessions[0].insert(1,(0,1,0,1,-1))
        sim.run(1,[0,0],occurrences=[[1,-1,1],[-1,1,-1]])
        self.assertEqual(observed,[1,1,-1,-1])

    def test_no_source_id_coins_on_resamples(self):
        sim=synthetic(CASES['standard'],2,fail)
        with self.assertRaises(ValueError): sim.run(1,[0,0],coin=[1,-1])
        with self.assertRaises(ValueError): sim.run(1,[0,0],occurrences=[[1,-1]])
        with self.assertRaises(ValueError): sim.run(1,[0,0],occurrences=[[1],[-1,1]])

    def test_funded_only_consistency(self):
        for scenario in SCENARIOS:
            r=model(CASES[scenario])
            for size,gain,best in ((25,1500,1060),(50,3000,2360)):
                s=dict(r.blank(),days=5,usd=str(gain),cum=str(gain),best=str(best),peak=str(gain))
                self.assertEqual(r.status('eval',size,s),'passed')
                self.assertEqual(r.status('funded',size,s),'trade')
                s['best']=str(gain*.4)
                self.assertEqual(r.status('funded',size,s),'payout')

    def test_full_list_replacement_limit(self):
        for n in (1,4,5):
            report=run_case('first','blocks',n,10)
            self.assertEqual(report['random']['peak']['p99'],154*n)
            self.assertEqual(report['random']['fees']['high'],154*n)
            self.assertEqual(report['random']['evals']['high'],2*n)

    def test_one_draw_per_source_matches_fixed(self):
        sim=Simulation(CASES['standard'])
        import random
        indices=list(range(len(sim.days)))
        rng=random.Random(base.SEED)
        draws1=draws(sim,indices,rng)
        self.assertEqual(sim.run(1,indices,occurrences=draws1),sim.run(1,coin=sum(draws1,[])))

    def test_invalid_cases_rejected(self):
        for k in ('strict','strictDelay','adverse'):
            with self.assertRaises(ValueError): run_case(k,'blocks',1,10)

if __name__=='__main__':
    unittest.main()
