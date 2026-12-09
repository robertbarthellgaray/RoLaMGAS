"""Actual paper reconstructions import and replay; no internet or cache needed."""
from pathlib import Path
import json,unittest
import numpy as np
from mission_search import normalize,routes_for
from dynamics import Model
from trajectory_transfer import materialize
from proposal_replays import references,verified_seeds

ROOT=Path(__file__).resolve().parent
class EventStates:
    def __init__(self,events):self.events=events
    def state(self,body,date):
        return np.array(next(e['planet_state_km_kms'] for e in self.events if e['body']==body and abs(e['julian_date_tdb']-date)<1e-7))

class ProposalReconstructions(unittest.TestCase):
    def test_low_c3_saturn_seeds_replay_in_broad_2040s_search(self):
        rows=references();events=[e for m in rows for e in m['reference_events']]
        config=normalize(dict(target='Saturn',sequences=['EVEES','EVdvEES'],launch_start='2040-01-01',launch_end='2046-01-01',min_c3=5,max_c3=40,max_venus_c3=30,max_years=13,max_arrival_vinf_kms=10,max_dsm_kms=1.5))
        result=verified_seeds(config,routes_for(config),EventStates(events))
        self.assertGreaterEqual(len(result['accepted']),4)
        self.assertTrue(any(q['launch_c3_km2_s2']<18 and q['duration_years']<10 and q['total_dsm_kms']==0 for q in result['accepted']))

    def test_every_saved_reconstruction_imports_with_exact_epochs_and_branches(self):
        rows=references();self.assertGreaterEqual(len(rows),6)
        for m in rows:
            with self.subTest(sequence=m['sequence'],name=m['name']):
                path=ROOT/'examples'/('reconstructed_'+m['source_proposal_id']+'.json')
                config=normalize(json.loads(path.read_text(encoding='utf-8')));route=routes_for(config)[0]
                q=materialize(m['record'],config,route,EventStates(m['reference_events']))
                self.assertEqual(q['dates_jd_tdb'],m['record']['dates_jd_tdb']);self.assertEqual(q['branches'],m['record']['branches'])
                self.assertTrue(Model(route,config,None).accepted(q));self.assertLess(q['max_vinf_mismatch_mps'],.1)

    def test_seed_replay_honors_tighter_current_limits(self):
        m=next(m for m in references() if m['sequence']=='EMJN');dates=m['record']['dates_jd_tdb']
        c=normalize(dict(target='Neptune',sequences=['EMJN'],launch_jd=[dates[0]-.01,dates[0]+.01],launch_start=m['dates'][0],launch_end=m['dates'][0],event_windows_jd=[[t,t] for t in dates],min_c3=0,max_c3=100,max_years=15,max_arrival_vinf_kms=15,max_dsm_kms=.1,vinf_tolerance_mps=.1))
        r=routes_for(c);ep=EventStates(m['reference_events']);self.assertEqual(len(verified_seeds(c,r,ep)['accepted']),1)
        tighter=dict(c,max_c3=50)
        self.assertEqual(verified_seeds(tighter,r,ep)['accepted'],[])

    def test_one_revolution_earth_venus_is_not_excluded_by_old_template(self):
        c=normalize(dict(target='Saturn',sequences=['EVEEJS'],launch_start='2015-02-01',launch_end='2015-03-01',min_c3=6.25,max_c3=15))
        route=routes_for(c)[0];self.assertIn([1,True],route['branch_options'][0])

if __name__=='__main__':unittest.main()
