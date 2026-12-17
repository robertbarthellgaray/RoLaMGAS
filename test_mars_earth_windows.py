"""Verify future EMEJ references with their saved geometric planet states."""
import json
import unittest
from pathlib import Path

import numpy as np

from community import record_variables
from dynamics import Model
from mission_search import normalize,routes_for
from proposal_replays import search_references


class MarsEarthWindowsTests(unittest.TestCase):
    def test_references_fit_the_default_route_and_pass_strictly_without_burns(self):
        rows=json.loads((Path(__file__).parent/'departure_seeds/mars_earth_windows.json').read_text(encoding='utf8'))['missions']
        c=normalize(dict(target='Jupiter',sequences=['EMEJ'],launch_start='2030-01-01',launch_end='2050-01-01',
                         min_c3=0,max_c3=150,max_years=10,max_arrival_vinf_kms=15,vinf_tolerance_mps=.01,max_dsm_kms=0))
        route=routes_for(c)[0]
        family=set()
        class States:
            def __init__(self,events):self.events=events
            def state(self,body,t):
                return np.array(next(e['planet_state_km_kms'] for e in self.events if e['body']==body and abs(e['julian_date_tdb']-t)<1e-8))
        ids={r['id'] for r in search_references()}
        for row in rows:
            self.assertIn(row['id'],ids)
            record=row['record']
            model=Model(route,c,States(row['reference_events']))
            x,b=record_variables(record,model)
            candidate=model.evaluate(x,b)
            self.assertTrue(model.accepted(candidate),row['name'])
            self.assertEqual(candidate['dsms'],[])
            self.assertLess(candidate['max_vinf_mismatch_mps'],1e-6)
            family.add(tuple(tuple(v) for v in b))
        self.assertGreaterEqual(len(family),3)

    def test_an_extra_solar_revolution_is_available_for_each_leg(self):
        c=normalize(dict(target='Jupiter',sequences=['EMEJ']))
        route=routes_for(c)[0]
        for branches in route['branch_options']:
            self.assertIn([1,True],branches)
            self.assertIn([1,False],branches)
        self.assertGreaterEqual(route['leg_days'][0][1],1000)
        self.assertGreaterEqual(route['leg_days'][1][1],1000)
