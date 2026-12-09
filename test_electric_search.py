import bootstrap
from pathlib import Path
import copy,json,math,tempfile,unittest
from unittest.mock import patch,MagicMock
import numpy as np
from ephemeris import jd,atomic_json
from electric_search import normalize_search,seed_pool,make_trials,transport_seed,candidate_row,local_seeds,YEAR
from electric_propulsion import node_from_asymptotes,normalize_options
from test_electric_propulsion import CircularEphemerides

class ElectricSearchTests(unittest.TestCase):
    def test_search_bounds_and_hard_c3_floor(self):
        for change in [dict(minimum_c3=-1),dict(minimum_c3=30,maximum_c3=20),dict(launch_start='2040-01-01',launch_end='2030-01-01'),dict(target='Pluto'),dict(max_attempts=0)]:
            with self.assertRaises(ValueError):normalize_search(dict(dict(target='Jupiter'),**change))
        q=normalize_search(dict(target='Jupiter',minimum_c3=20.3,maximum_c3=20.3))
        self.assertEqual(q['minimum_c3'],q['maximum_c3'])
        for energy in (0.,.01,1.,4.99):
            self.assertEqual(normalize_search(dict(target='Jupiter',launch_c3=energy))['launch_c3'],energy)
            self.assertEqual(normalize_search(dict(target='Jupiter',minimum_c3=energy,maximum_c3=4.99))['minimum_c3'],energy)

    def test_launch_queue_covers_years_without_near_duplicate_starts(self):
        q=normalize_search(dict(target='Jupiter',launch_start='2038-01-01',launch_end='2040-12-31',launch_step_days=90,max_attempts=20))
        seed=dict(events=[dict(jd_tdb=jd('2038-12-30'))])
        trials=make_trials(q,[seed]);dates=[t for _,t in trials]
        self.assertTrue(all(q['start_jd_tdb']<=t<=q['end_jd_tdb'] for t in dates))
        self.assertLessEqual(len(dates),20)
        self.assertTrue(any(t>jd('2040-01-01') for t in dates))
        self.assertGreaterEqual(min(abs(a-b) for i,a in enumerate(dates) for b in dates[i+1:]),10.)

    def test_transport_rotates_geometry_and_recomputes_new_planet_states(self):
        ep=CircularEphemerides();date=2451545.;nodes=[node_from_asymptotes('Earth',date,None,[4,1,0],ep,200.,'departure'),node_from_asymptotes('Earth',date+730.5,[7,1,0],None,ep,500.,'arrival')]
        seed=dict(name='Reference',id='test',sequence='EdvE',warm_plan=dict(nodes=nodes))
        original=copy.deepcopy(seed);plan=transport_seed(seed,date+30,ep,normalize_options({}))
        self.assertEqual(seed,original)
        self.assertAlmostEqual(plan['nodes'][0]['vinf_kms']**2,nodes[0]['vinf_kms']**2,places=8)
        self.assertAlmostEqual(plan['nodes'][0]['altitude_km'],200.,places=7)
        self.assertGreater(np.linalg.norm(np.array(plan['nodes'][0]['exit_state_km_kms'][:3])-nodes[0]['exit_state_km_kms'][:3]),1e6)
        self.assertAlmostEqual(plan['nodes'][-1]['periapsis_jd_tdb']-plan['nodes'][0]['periapsis_jd_tdb'],730.5)

    def test_soft_preferences_are_yellow_after_physical_connection(self):
        plan=dict(nodes=[dict(periapsis_jd_tdb=2451545.),dict(periapsis_jd_tdb=2451545.+4*365.25)],sequence='EdvJ',source_seed_id='seed')
        report=dict(arrival_vinf_kms=12.,launch_c3_km2_s2=20.,propellant_kg=100.,initial_mass_kg=1500.,integrated_thrust_delta_v_kms=2.)
        row=candidate_row('a'*12,plan,report,dict(target='Jupiter',max_flight_years=3,max_arrival_vinf_kms=5))
        self.assertEqual(row['status'],'yellow');self.assertEqual(len(row['warnings']),2)

    def test_unavailable_family_has_a_clear_error(self):
        with patch('electric_search.local_seeds',return_value=[]):
            with self.assertRaisesRegex(ValueError,'No connected starting family'):seed_pool(normalize_search(dict(target='Earth',families=['EEJX'])))

    def test_local_history_ignores_nonhex_paths(self):
        with tempfile.TemporaryDirectory() as temp,patch('electric_search.DATA_ROOT',Path(temp)):
            folder=Path(temp)/'runs/r/electric/j';folder.mkdir(parents=True)
            atomic_json(folder/'candidates.json',[dict(target='Jupiter',id='../bad/path!')])
            self.assertEqual(local_seeds('Jupiter'),[])

    def test_batch_backend_can_select_finished_candidates_and_stop(self):
        from gui import App
        with tempfile.TemporaryDirectory() as temp,patch('gui.HERE',Path(temp)),patch('gui.ensure_data'),patch('gui.subprocess.Popen') as popen:
            process=MagicMock();process.poll.return_value=None;popen.return_value=process;app=App()
            job=app.start_electric_search(dict(vehicle_preset='probe'),dict(target='Jupiter',launch_start='2038-12-01',launch_end='2039-01-01',max_attempts=2))
            output=app.folder(job['run'])/'electric'/job['job'];case=output/'candidates'/('a'*12);case.mkdir(parents=True)
            atomic_json(output/'candidates.json',[dict(id='a'*12)]);atomic_json(case/'electric_report.json',dict(feasible=True));(case/'trajectory.xyzv').write_text('trajectory')
            result=app.electric_status(job['run'],job['job'],'a'*12)
            self.assertTrue(result['batch']);self.assertIn('trajectory.xyzv',result['files']);self.assertEqual(result['output_subdir'],'candidates/'+'a'*12+'/')
            with self.assertRaisesRegex(ValueError,'Unknown electric'):app.electric_status(job['run'],job['job'],'../outside')
            with self.assertRaisesRegex(ValueError,'running'):app.start_electric_search({},dict(target='Jupiter'))
            self.assertEqual(app.cancel_electric(job['run'],job['job'])['state'],'cancelled');process.terminate.assert_called_once()

if __name__=='__main__':unittest.main()
