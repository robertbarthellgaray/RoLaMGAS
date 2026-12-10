"""Mo routes enter the main chemical search without becoming Sun-only moons."""
import json,unittest
from pathlib import Path
import numpy as np
from mission_search import normalize,routes_for,load_database,resolve_route,coverage
from lunar_search import candidate
from dynamics import Model
from community import public_record
from search_options import export_options,import_options


class LunarSearchTests(unittest.TestCase):
    def test_requested_sequences_and_distinct_mars_mercury_tokens(self):
        for sequence,target,base in [('EMoVEEJ','Jupiter','EVEEJ'),('EMoVVEJ','Jupiter','EVVEJ'),
            ('EMoEJ','Jupiter','EEJ'),('EMoVEES','Saturn','EVEES'),('EMoVVEJS','Saturn','EVVEJS')]:
            c=normalize(dict(target=target,sequences=[sequence]));route=routes_for(c)[0]
            self.assertEqual(route['id'],sequence);self.assertEqual(route['base_sequence'],base)
            self.assertTrue(route['lunar_departure']);self.assertNotIn('Moon',route['bodies'])
            with self.assertRaises(ValueError):Model(route,c,None)
        db=load_database()
        self.assertEqual(resolve_route('EMJ',db)['bodies'],['Earth','Mars','Jupiter'])
        self.assertEqual(resolve_route('EVMe',db)['bodies'],['Earth','Venus','Mercury'])

    def test_unimplemented_moon_orderings_fail_explicitly(self):
        for s in ['EMoMoJ','EVMoJ','EMo']:
            with self.assertRaises(ValueError):resolve_route(s,load_database())

    def test_shared_options_preserve_mo_and_lunar_settings(self):
        raw=dict(target='Jupiter',sequences=['EMoVVEJ'],lunar_parking_altitude_km=300,lunar_flyby_altitude_km=150)
        exported=export_options(raw);restored=import_options(exported['document'])['config']
        self.assertEqual(restored['sequences'],['EMoVVEJ']);self.assertEqual(restored['lunar_parking_altitude_km'],300)
        self.assertEqual(restored['lunar_flyby_altitude_km'],150)

    def fixture_candidate(self,minimum=0):
        d=json.loads((Path(__file__).parent/'test_fixtures/lunar_departure_2037.json').read_text(encoding='utf-8'))
        q=d['result']
        def lookup(kind,t):
            return np.asarray(next(y for epoch,y in d['states'][kind].items() if abs(float(epoch)-t)<1e-8))
        c=normalize(dict(target='Venus',sequences=['EMoV'],launch_start='2037-10-01',launch_end='2037-10-31',min_c3=minimum,max_c3=18,max_years=2))
        route=routes_for(c)[0]
        record=candidate(q,route,c,lambda body,t:lookup('earth' if body=='Earth' else 'targets',t),lambda t:lookup('moon',t))
        return record,c,route

    def test_candidate_keeps_true_lunar_epoch_and_launch_energy(self):
        q,c,route=self.fixture_candidate()
        self.assertTrue(q['status'].startswith('passes'));self.assertEqual(q['bodies'],['Earth','Moon','Venus'])
        self.assertEqual(q['flybys'][0]['event_index'],1);self.assertAlmostEqual(q['flybys'][0]['conservative_equal_speed_altitude_km'],100)
        self.assertEqual(q['launch_c3_km2_s2'],q['lunar_departure']['patch']['launch_c3_km2_s2'])
        self.assertIsNone(public_record(q,c,route))  # This fixture omits the original replay reference and preview.

    def test_minimum_c3_still_applies_to_moon_candidates(self):
        q,_,_=self.fixture_candidate(6)
        self.assertFalse(q['status'].startswith('passes'))


if __name__=='__main__':unittest.main()
