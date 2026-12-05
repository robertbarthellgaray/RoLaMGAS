import bootstrap
from pathlib import Path
import copy,json,tempfile,unittest
from unittest.mock import patch
import numpy as np
from ephemeris import BODIES,atomic_json
from electric_propulsion import node_from_asymptotes,normalize_options
from electric_search import normalize_search,make_trials,transport_seed
from electric_neighborhood import initial_plan,plane_variants,duration_bounds,run
from arrival_plane_objective import node_inclination
from test_electric_propulsion import CircularEphemerides


class NeighborhoodTests(unittest.TestCase):
    def fixture(self):
        ep=CircularEphemerides();date=2464614.5
        nodes=[node_from_asymptotes('Earth',date,None,[4.1,1.7,.03],ep,200.,'departure'),node_from_asymptotes('Earth',date+376,[5.9,3.4,-.02],[-1.1,6.7,-.02],ep,200.,'flyby'),node_from_asymptotes('Uranus',date+5025,[-2.4,5.7,.1],None,ep,10000.,'arrival')]
        seed=dict(id='selected_source',name='Selected source',sequence='EdvEdvU',events=[dict(body=n['body'],jd_tdb=n['periapsis_jd_tdb']) for n in nodes],vehicle_preset='uop',warm_plan=dict(nodes=nodes,warm_controls=[dict(edges_days=[0.,1.],controls=[[.1,.2,.3]])]*2))
        search=normalize_search(dict(target='Uranus',minimum_c3=16,maximum_c3=25,max_flight_years=14,objective='inclination',max_attempts=1,start_jd_tdb=date-30,end_jd_tdb=date+30,refinement_source=dict(candidate_id='a'*12,date_variation_days=30),local_seed=seed,date_windows_jd=[[n['periapsis_jd_tdb']-30,n['periapsis_jd_tdb']+30] for n in nodes]))
        return ep,seed,search
    def test_refinement_starts_at_original_energy_and_epoch(self):
        ep,seed,search=self.fixture();search['max_attempts']=5
        trials=make_trials(search,[seed])
        self.assertEqual(trials[0][1],seed['events'][0]['jd_tdb'])
        self.assertEqual(trials[0][0]['trial_c3_bounds'],[16,25])
        self.assertEqual(trials[0][0]['trial_energy_band'],'selected candidate neighborhood')
    def test_unchanged_transport_preserves_every_node_value(self):
        ep,seed,search=self.fixture();before=copy.deepcopy(seed)
        plan=transport_seed(seed,seed['events'][0]['jd_tdb'],ep,normalize_options({}))
        self.assertEqual(plan['nodes'],seed['warm_plan']['nodes']);self.assertEqual(seed,before)
    def test_arrival_plane_neighbors_keep_dates_vinf_and_upstream_geometry(self):
        ep,seed,search=self.fixture();base=initial_plan(seed,search);before=copy.deepcopy(base)
        variants=plane_variants(base,ep);self.assertTrue(variants)
        for variant in variants:
            self.assertEqual(variant['nodes'][:-1],base['nodes'][:-1])
            self.assertEqual(variant['nodes'][-1]['periapsis_jd_tdb'],base['nodes'][-1]['periapsis_jd_tdb'])
            self.assertAlmostEqual(variant['nodes'][-1]['altitude_km'],10000.,places=7)
            np.testing.assert_allclose(variant['nodes'][-1]['incoming_vinf_kms'],base['nodes'][-1]['incoming_vinf_kms'],atol=1e-10)
            self.assertLess(node_inclination(variant['nodes'][-1]),node_inclination(base['nodes'][-1]))
        self.assertEqual(base,before)
    def test_duration_windows_do_not_clip_a_valid_original_point(self):
        _,seed,search=self.fixture();durations=np.diff([n['periapsis_jd_tdb'] for n in seed['warm_plan']['nodes']]);lo,hi=duration_bounds(durations,search)
        self.assertTrue(np.all(durations>=lo));self.assertTrue(np.all(durations<=hi))
    def test_failed_neighbors_leave_replayed_baseline_and_clear_status(self):
        ep,seed,search=self.fixture();options=normalize_options(dict(maxiter=1,compute_backend='gpu'));calls=[]
        def solver(plan,opts,folder,*args):
            calls.append(copy.deepcopy(plan))
            return dict(feasible=plan.get('refinement_baseline',False),arrival_vinf_kms=6.,launch_c3_km2_s2=20.,propellant_kg=1300.,initial_mass_kg=9225.8,integrated_thrust_delta_v_kms=3.,failure_reasons=['fixture: neighbor did not connect'])
        with tempfile.TemporaryDirectory() as temp,patch('electric_neighborhood.prepare_ephemerides',return_value=ep),patch('electric_neighborhood.solve_plan',side_effect=solver):
            rows=run(search,options,temp,temp)
            self.assertEqual(len(rows),1);self.assertTrue(rows[0]['refinement_baseline'])
            self.assertEqual(calls[0]['nodes'],seed['warm_plan']['nodes'])
            self.assertEqual(calls[0]['warm_controls'],seed['warm_plan']['warm_controls'])
            state=json.loads((Path(temp)/'status.json').read_text())
            self.assertTrue(state['baseline_retained']);self.assertEqual(state['improved_candidates'],0)
            self.assertIn('original baseline retained',state['message'])

if __name__=='__main__':unittest.main()
