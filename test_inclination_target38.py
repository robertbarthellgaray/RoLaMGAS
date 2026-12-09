import bootstrap
import copy,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from arrival_plane_objective import normalize_target,resolve_target,candidate_score,candidate_target_summary,node_score
from arrival_geometry import inclination_bounds,unit
from mission_search import normalize,objective_key,routes_for

class InclinationTargetTests(unittest.TestCase):
    def target(self,angle=0,pole=(0,0,1)):
        return normalize_target(dict(angle_deg=angle,pole_vector=pole,name='Triton orbital plane',reference_epoch_jd_tdb=2468756.38))
    def candidate(self,angle):
        a=np.radians(angle)
        return dict(bodies=['Earth','Neptune'],dates_jd_tdb=[2460000.,2468756.38],arrival_vinf_vector_kms=[np.cos(a),0,np.sin(a)])
    def test_requested_angle_scores_distance_to_reachable_interval(self):
        q=self.candidate(30)
        self.assertAlmostEqual(candidate_score(q,self.target(0)),30)
        self.assertAlmostEqual(candidate_score(q,self.target(45)),0)
        self.assertAlmostEqual(candidate_score(q,self.target(170)),20)
        result=candidate_target_summary(q,self.target(170))
        np.testing.assert_allclose(result['geometric_range_deg'],[30,150])
        self.assertAlmostEqual(result['closest_geometric_inclination_deg'],150)
    def test_reference_direction_is_preserved_for_retrograde_moon(self):
        node=dict(peri_r_km=[1,0,0],peri_v_kms=[0,-5,0])
        self.assertAlmostEqual(node_score(node,self.target(0,(0,0,-1))),0)
        self.assertAlmostEqual(node_score(node,self.target(0,(0,0,1))),180)
        self.assertAlmostEqual(node_score(node,self.target(170,(0,0,1))),10)
    def test_equatorial_request_resolves_without_moon_network(self):
        q=self.candidate(20)
        with patch('system_ops.prepare_reference',side_effect=AssertionError('Unneeded JPL call')):
            target=resolve_target(q,dict(angle_deg=135,reference_plane='iau_north'),'cache')
        self.assertEqual(target['angle_deg'],135)
        self.assertEqual(target['name'],'IAU north-pole equator')
    def test_selected_moon_reference_uses_jpl_and_original_arrival_epoch(self):
        q=self.candidate(20);opts=dict(angle_deg=5,reference_plane='target_moon',reference_moon_id='801')
        with patch('system_ops.prepare_reference',return_value=dict(name='Triton orbital plane',pole_vector=[0,0,-1])) as load:
            target=resolve_target(q,opts,'cache')
        self.assertEqual(load.call_args.args[1:3],('Neptune',2468756.38))
        self.assertEqual(target['pole_vector'],[0,0,-1]);self.assertEqual(target['angle_deg'],5)
        self.assertEqual(opts['reference_moon_id'],'801')
    def test_malformed_targets_rejected(self):
        for angle in (None,True,-1,181,float('nan')):
            with self.assertRaises((ValueError,TypeError)):self.target(angle)
        with self.assertRaises(ValueError):self.target(0,[0,0,0])
        with self.assertRaises(ValueError):resolve_target(self.candidate(10),dict(angle_deg=1,reference_plane='bogus'),'cache')
    def test_chemical_ranking_and_config_roundtrip_use_specific_target(self):
        cfg=normalize(dict(target='Neptune',search_objective='inclination',arrival_plane_objective=self.target(45)))
        restored=normalize(json.loads(json.dumps(cfg)))
        key=objective_key(restored)
        self.assertLess(key(self.candidate(30)),key(self.candidate(70)))
        self.assertEqual(restored['arrival_plane_objective']['angle_deg'],45)
    def test_electric_neighbors_can_raise_angle_to_match_target(self):
        from test_electric_neighborhood import NeighborhoodTests
        from electric_neighborhood import initial_plan,plane_variants
        ep,seed,search=NeighborhoodTests().fixture();base=initial_plan(seed,search);n=base['nodes'][-1]
        pole=unit(np.cross(n['peri_r_km'],n['peri_v_kms']));target=self.target(60,pole)
        variants=plane_variants(base,ep,target)
        self.assertTrue(variants)
        self.assertLess(node_score(variants[0]['nodes'][-1],target),1e-5)
        self.assertGreater(node_score(n,target),59.99)
        self.assertEqual(variants[0]['nodes'][:-1],base['nodes'][:-1])
        np.testing.assert_allclose(variants[0]['nodes'][-1]['incoming_vinf_kms'],n['incoming_vinf_kms'],atol=1e-10)
    def test_electric_results_rank_target_error_instead_of_raw_angle(self):
        from electric_search import candidate_row,rank_key,normalize_search
        target=self.target(170)
        def row(identifier,v):
            node=dict(body='Neptune',periapsis_jd_tdb=2468756.,peri_r_km=[1,0,0],peri_v_kms=v,vinf_kms=5.)
            plan=dict(nodes=[dict(periapsis_jd_tdb=2460000.),node],sequence='EN',source_seed_id='x')
            report=dict(arrival_vinf_kms=5,launch_c3_km2_s2=30,propellant_kg=100,initial_mass_kg=2000,integrated_thrust_delta_v_kms=1)
            search=normalize_search(dict(target='Neptune',objective='inclination',arrival_plane_objective=target))
            return candidate_row(identifier,plan,report,search)
        a=row('a',[0,1,0]);b=row('b',[0,-1,0])
        self.assertLess(rank_key(b,'inclination'),rank_key(a,'inclination'))
        self.assertEqual(b['arrival_plane_target_result']['inclination_error_deg'],10)
    def test_neighborhood_keeps_baseline_while_improving_target_error(self):
        from test_electric_neighborhood import NeighborhoodTests
        from electric_neighborhood import initial_plan,run
        from electric_propulsion import normalize_options
        ep,seed,search=NeighborhoodTests().fixture();base=initial_plan(seed,search);n=base['nodes'][-1]
        pole=unit(np.cross(n['peri_r_km'],n['peri_v_kms']))
        search['arrival_plane_objective']=self.target(60,pole);search['max_attempts']=2
        def solver(plan,*args):return dict(feasible=True,arrival_vinf_kms=6,launch_c3_km2_s2=20,propellant_kg=100,initial_mass_kg=2000,integrated_thrust_delta_v_kms=1)
        with tempfile.TemporaryDirectory() as tmp,patch('electric_neighborhood.prepare_ephemerides',return_value=ep),patch('electric_neighborhood.solve_plan',side_effect=solver),patch('electric_search.fit_trial',side_effect=ValueError('No date-fit fixture requested')):
            rows=run(search,normalize_options(dict(maxiter=1)),tmp,tmp)
        self.assertTrue(any(row['refinement_baseline'] for row in rows))
        self.assertGreaterEqual(len(rows),2)
        self.assertLess(rows[0]['arrival_plane_target_result']['inclination_error_deg'],1e-5)
    def test_api_passes_target_to_chemical_search_and_can_clear_it(self):
        from gui import App
        from ephemeris import atomic_json
        cfg=normalize(dict(target='Neptune',sequences=['EN'],launch_start='2030-01-01',launch_end='2031-01-01'))
        route=routes_for(cfg)[0];dates=[sum(cfg['launch_jd'])/2,sum(cfg['launch_jd'])/2+4000]
        q=dict(id='123456abcdef',sequence='EN',bodies=['Earth','Neptune'],dates_jd_tdb=dates,x=[.5,.5],branches=[[0,True]],launch_c3_km2_s2=30)
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp);atomic_json(folder/'candidates/123456abcdef.json',q);atomic_json(folder/'run_manifest.json',dict(config=cfg,routes=[route]))
            app=App.__new__(App);app.cache=folder/'cache';app.folder=lambda _:folder;app.start=lambda request:request
            request=app.refine_candidate('fixture',q['id'],20,'inclination_target',False,dict(angle_deg=90,reference_plane='iau_north'))
            self.assertEqual(request['arrival_plane_objective']['angle_deg'],90)
            self.assertEqual(request['search_objective'],'inclination')
            self.assertEqual(request['local_refinement']['dates_jd_tdb'],dates)
            self.assertFalse(request['prefer_outbound_encounters'])
            plain=app.refine_candidate('fixture',q['id'],20,'c3')
            self.assertIsNone(plain['arrival_plane_objective'])

if __name__=='__main__':unittest.main()
