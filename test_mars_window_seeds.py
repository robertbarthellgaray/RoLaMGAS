"""The bundled Mars references replay offline with their actual JPL states."""
import json,unittest
from pathlib import Path
import numpy as np
from mission_search import normalize,routes_for
from community import record_variables
from dynamics import Model


class MarsSeedTests(unittest.TestCase):
    def test_strict_new_seeds_pass_without_an_onboard_burn_budget(self):
        rows=json.loads((Path(__file__).parent/'departure_seeds/mars_assist_windows.json').read_text(encoding='utf-8'))['missions']
        c=normalize(dict(target='Jupiter',sequences=['EMJ'],launch_start='2030-01-01',launch_end='2032-12-31',min_c3=0,max_c3=90,max_years=8,max_arrival_vinf_kms=15,vinf_tolerance_mps=1,max_dsm_kms=0))
        route=routes_for(c)[0]
        class States:
            def __init__(self,events):self.events=events
            def state(self,body,date):return np.array(next(e['planet_state_km_kms'] for e in self.events if e['body']==body and abs(e['julian_date_tdb']-date)<1e-8))
        strict=0
        for item in rows:
            model=Model(route,c,States(item['reference_events']));x,b=record_variables(item['record'],model);q=model.evaluate(x,b)
            if '2031 reference' in item['name']:
                self.assertFalse(model.accepted(q))  # Its recorded 0.1576 m/s gap costs fuel.
            else:
                self.assertTrue(model.accepted(q),item['name']);self.assertLess(q['max_vinf_mismatch_mps'],1e-6);strict+=1
        self.assertGreaterEqual(strict,2)


if __name__=='__main__':unittest.main()
