import bootstrap
import copy,unittest
from unittest.mock import patch
import numpy as np
from dynamics import Model
from mission_search import summarize,scientific_candidate_key,job_search
from test_candidate_archive import CandidateArchiveTests

class FixedDateDuplicateTests(unittest.TestCase):
    def fixture(self):
        c,r,ep,q=CandidateArchiveTests().parent();c=dict(c,event_windows_jd=[[d,d] for d in q['dates_jd_tdb']]);return c,r,ep,q
    def test_fixed_coordinates_do_not_change_saved_solution(self):
        c,r,ep,q=self.fixture();m=Model(r,c,ep);branch=[o[0] for o in r['branch_options']]
        a=m.evaluate([.01,.99],branch);b=m.evaluate([.97,.03],branch)
        self.assertEqual(a['x'],b['x']);self.assertEqual(a['x'],[.5,.5]);self.assertEqual(a['dates_jd_tdb'],q['dates_jd_tdb']);self.assertEqual(scientific_candidate_key(a),scientific_candidate_key(b))
    def test_six_thousand_unused_coordinate_variants_become_one_diagnostic(self):
        c,r,ep,q=self.fixture();q=dict(q,screening_residual_norm=.68,status='near_miss_not_accepted')
        copies=[dict(q,x=[i/6000,1-i/6000]) for i in range(6000)]
        result=summarize([dict(accepted=[],near_misses=copies)],c)
        self.assertEqual(len(result['near_misses']),1)
    def test_real_velocity_or_burn_differences_are_preserved(self):
        c,r,ep,q=self.fixture();a=dict(q,screening_residual_norm=.5);b=copy.deepcopy(a);b['segments'][0]['v'][0]+=.01
        self.assertNotEqual(scientific_candidate_key(a),scientific_candidate_key(b))
        result=summarize([dict(accepted=[],near_misses=[a,b])],c);self.assertEqual(len(result['near_misses']),2)
    def test_sampler_evaluates_one_physical_case_when_all_dates_fixed(self):
        c,r,ep,q=self.fixture();branch=[o[0] for o in r['branch_options']]
        with patch('mission_search._WORKER_EP',ep),patch('cost_refinement.feasibility_refine',return_value=None):
            result=job_search((r,c,branch,19,6000,2,'fixed'))
        self.assertEqual(result['random_evaluations'],1);self.assertEqual(result['requested_random_evaluations'],6000)
        self.assertLessEqual(len(result['accepted'])+len(result['near_misses']),1)

if __name__=='__main__':unittest.main(verbosity=2)
