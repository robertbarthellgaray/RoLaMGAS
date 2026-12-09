"""A custom Horizons name must not suppress feasible solar-return branches."""
import math,unittest
from unittest.mock import patch
import numpy as np
from dynamics import Model
from ephemeris import AU,DAY,JD0,MU_SUN
from mission_search import normalize,routes_for,job_search

TARGET=dict(name='469219 Kamo`oalewa (2016 HO3)',id='20469219',command='469219;',kind='small_body',semimajor_axis_au=1.0008)

class CoorbitalStates:
    def state(self,body,date):
        rate=math.sqrt(MU_SUN/AU**3);angle=(date-JD0)*DAY*rate+(.01 if body!='Earth' else 0.)
        return np.array([AU*math.cos(angle),AU*math.sin(angle),0.,-AU*rate*math.sin(angle),AU*rate*math.cos(angle),0.])

class SmallBodyRevolutionTests(unittest.TestCase):
    def config(self,**extra):
        return normalize(dict(target_object=TARGET,sequences=['EdvX'],launch_start='2000-01-01',launch_end='2000-01-01',
            event_windows=[['2000-01-01','2000-01-01'],['2001-02-04','2001-02-04']],max_c3=5,max_years=2,
            samples_per_sequence=32,refinements_per_sequence=3,max_nfev=30,**extra))

    def test_near_earth_custom_target_includes_one_revolution_both_paths(self):
        route=routes_for(self.config())[0]
        self.assertIn([1,True],route['branch_options'][0])
        self.assertIn([1,False],route['branch_options'][0])
        # Explicit user overrides remain authoritative.
        route=routes_for(self.config(route_overrides={'EdvX':{'branch_options':[[[0,True]]]}}))[0]
        self.assertEqual(route['branch_options'],[[[0,True]]])

    def test_fixed_dates_and_zero_dsm_warm_start_reach_custom_coorbital(self):
        config=self.config();route=routes_for(config)[0];ep=CoorbitalStates();model=Model(route,config,ep)
        q=model.evaluate(np.full(model.dimension,.5),[[1,True]])
        self.assertTrue(model.accepted(q));self.assertLess(q['launch_c3_km2_s2'],5.)
        self.assertLess(q['total_dsm_kms'],1e-6)
        with patch('mission_search._WORKER_EP',ep):
            result=job_search((route,config,[[1,True]],502,32,3,'coorbital_regression'))
        self.assertTrue(result['accepted'])
        for q in result['accepted']:
            self.assertEqual(q['dates_jd_tdb'],[a for a,b in config['event_windows_jd']])
            self.assertLessEqual(q['max_single_dsm_kms'],.700001)

if __name__=='__main__':unittest.main()
