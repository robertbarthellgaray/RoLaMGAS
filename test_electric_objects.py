import bootstrap
from pathlib import Path
import copy,json,tempfile,unittest
from unittest.mock import patch
import numpy as np
from ephemeris import AU,BODIES,jd
from horizons_targets import pluto_identity,register_target,TARGETS
from electric_propulsion import electric_parameters,node_from_asymptotes,normalize_options,allowed_thrust_windows
from electric_search import normalize_search,resolve_search_options,seed_pool,make_trials,fit_trial
from electric_multiple_shooting import encode_nodes,decode_nodes
from test_electric_propulsion import CircularEphemerides

OBJECT=dict(name='Test asteroid',id='20999999',command='999999;',designation='999999',kind='small_body',effective_radius_km=1.)
class ObjectEphemerides(CircularEphemerides):
    def state(self,body,date):return super().state('Earth' if body not in BODIES else body,date)

class ElectricObjectTests(unittest.TestCase):
    def test_identity_is_required_and_moons_are_rejected(self):
        with self.assertRaisesRegex(ValueError,'resolve'):normalize_search(dict(target='Pluto'))
        q=normalize_search(dict(target_object=dict(pluto_identity(),id='20134340',command='134340;')))
        self.assertEqual(q['target_object']['id'],'999');self.assertEqual(q['target'],'Pluto')
        with self.assertRaisesRegex(ValueError,'moon'):normalize_search(dict(target_object=dict(name='Titan',id='606',command='606',kind='natural_satellite',parent_body='Saturn')))

    def test_automatic_hardware_supports_objects(self):
        q=normalize_search(dict(target_object=OBJECT,wet_mass_kg=4500,reference_vehicle='automatic'))
        o=resolve_search_options(q,{})
        self.assertEqual(o['vehicle_preset'],'flagship');self.assertEqual(o['vehicle']['initial_mass_kg'],4500);self.assertEqual(o['target_object']['id'],OBJECT['id'])

    def test_massless_approach_is_finite_and_roundtrips(self):
        register_target(OBJECT);ep=ObjectEphemerides();t=jd('2030-01-01')
        first=node_from_asymptotes('Earth',t,None,[4,1,0],ep,200,'departure')
        last=node_from_asymptotes(OBJECT['name'],t+500,[3,1,.1],None,ep,12,'arrival')
        self.assertEqual(last['entry_jd_tdb'],last['exit_jd_tdb']);self.assertEqual(last['soi_radius_km'],0)
        self.assertAlmostEqual(np.linalg.norm(last['peri_r_km']),13)
        self.assertAlmostEqual(np.dot(last['peri_r_km'],last['peri_v_kms']),0,places=7)
        z,lo,hi,slices=encode_nodes([first,last],ep);restored=decode_nodes(z,[first,last],slices,ep)
        np.testing.assert_allclose(restored[-1]['entry_state_km_kms'],last['entry_state_km_kms'],atol=1e-7)
        self.assertNotIn(OBJECT['name'],BODIES)

    def test_pluto_uses_gravity_and_an_actual_finite_patch(self):
        register_target(pluto_identity());ep=ObjectEphemerides();t=jd('2030-01-01')
        n=node_from_asymptotes('Pluto',t,[3,1,.1],None,ep,1000,'arrival')
        self.assertGreater(electric_parameters('Pluto')[1],800);self.assertLess(n['entry_jd_tdb'],t)
        self.assertAlmostEqual(np.linalg.norm(n['peri_r_km']),2188.3,places=6)

    def test_repository_giant_is_the_first_trial(self):
        from electric_repository_seeds import repository_seeds
        q=normalize_search(dict(target_object=pluto_identity(),launch_start='2030-01-01',launch_end='2040-12-31',max_attempts=6))
        good=dict(id='a'*64,body_ids=['399','599','999'],dates_jd_tdb=[jd('2034-01-01'),jd('2036-01-01'),jd('2050-01-01')],sequence='EJX',classification='pass',metrics=dict(launch_c3_km2_s2=30),segments=[])
        direct=dict(good,id='b'*64,body_ids=['399','999'],dates_jd_tdb=[jd('2034-01-01'),jd('2050-01-01')],sequence='EX')
        with patch('electric_repository_seeds._records',return_value=[direct,good]):seeds=repository_seeds(q,normalize_options({}))
        self.assertTrue(seeds);self.assertTrue(all(s['repository_priority'] for s in seeds));self.assertEqual(seeds[0]['repository_record']['id'],good['id'])
        with patch('electric_repository_seeds.repository_seeds',return_value=seeds):
            pool=seed_pool(q,normalize_options({}));trials=make_trials(q,pool)
        self.assertTrue(trials[0][0].get('repository_priority'))
        self.assertTrue(any(e['body']=='Jupiter' for e in trials[0][0]['events'][1:-1]))
        self.assertNotIn('warm_plan',seeds[0]) # no inherited electric feasibility

    def test_unknown_body_can_coast_after_approach(self):
        from electric_export import object_continuation
        from dynamics import kepler
        register_target(OBJECT);ep=ObjectEphemerides();t=jd('2030-01-01');n=node_from_asymptotes(OBJECT['name'],t,[3,1,.1],None,ep,12,'arrival')
        pieces=object_continuation(n,ep,t+30);self.assertEqual(len(pieces),1);p=pieces[0]
        state=np.array(n['entry_state_km_kms']);r,v=kepler(state[:3],state[3:],30*86400.)
        np.testing.assert_allclose(p['state'](t+30),np.r_[r,v],atol=1e-8)

if __name__=='__main__':unittest.main(verbosity=2)
