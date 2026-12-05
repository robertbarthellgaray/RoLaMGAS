import bootstrap
import copy,json,math,tempfile,unittest
from pathlib import Path
from unittest.mock import patch,MagicMock
import numpy as np
from ephemeris import AU,DAY,BODIES,atomic_json
from dynamics import kepler
from electric_propulsion import normalize_options,node_from_asymptotes,node_from_osculating,solve_plan,planet_patch_dates,preset_options,connection_failures
from electric_multiple_shooting import encode_nodes,decode_nodes,batch_propagate
from low_thrust import ElectricVehicle,initial_state,_propagate

class CircularEphemerides:
    def state(self,body,date):
        a={'Earth':1.,'Venus':.723,'Mercury':.387,'Jupiter':5.2}.get(body,1.);angle=(date-2451545.)*2*math.pi/(365.25*a**1.5);rate=2*math.pi/(365.25*a**1.5)/DAY
        return np.array([AU*a*math.cos(angle),AU*a*math.sin(angle),0,-AU*a*rate*math.sin(angle),AU*a*rate*math.cos(angle),0])

class ElectricGeometryTests(unittest.TestCase):
    def test_departure_arrival_and_flyby_round_trip(self):
        ep=CircularEphemerides();v=np.array([5.,2.,.5]);out=np.array([3.,4.,.5])
        nodes=[node_from_asymptotes('Earth',2451545.,None,v,ep,200.,'departure'),node_from_asymptotes('Earth',2451900.,v,out,ep,200.),node_from_asymptotes('Jupiter',2453000.,out,None,ep,10000.,'arrival')]
        z,lo,hi,slices=encode_nodes(nodes,ep);decoded=decode_nodes(z,nodes,slices,ep)
        for a,b in zip(nodes,decoded):
            self.assertLess(np.linalg.norm(np.array(a['peri_r_km'])-b['peri_r_km']),1e-5)
            self.assertLess(np.linalg.norm(np.array(a['peri_v_kms'])-b['peri_v_kms']),1e-9)
            self.assertLess(abs(np.linalg.norm(b['incoming_vinf_kms'])-np.linalg.norm(b['outgoing_vinf_kms'])),1e-10)
            self.assertLess(abs(np.dot(b['peri_r_km'],b['peri_v_kms'])),1e-6)

    def test_osculating_seed_recovers_periapsis(self):
        ep=CircularEphemerides();n=node_from_asymptotes('Earth',2451545.,[5,1,0],[4,3,0],ep,500.)
        relative=np.r_[n['peri_r_km'],n['peri_v_kms']];q=node_from_osculating('Earth',n['periapsis_jd_tdb'],relative,ep)
        self.assertAlmostEqual(q['altitude_km'],n['altitude_km'],places=6)
        self.assertAlmostEqual(q['periapsis_jd_tdb'],n['periapsis_jd_tdb'],places=8)

    def test_captured_state_is_not_disguised_as_hyperbola(self):
        ep=CircularEphemerides();r=BODIES['Earth'][2]+200;v=math.sqrt(BODIES['Earth'][1]/r)
        with self.assertRaisesRegex(ValueError,'captured'):node_from_osculating('Earth',2451545.,[r,0,0,0,v,0],ep)

    def test_user_limits_are_validated(self):
        with self.assertRaises(ValueError):normalize_options(dict(step_days=0))
        with self.assertRaises(ValueError):normalize_options(dict(vehicle=dict(minimum_mass_kg=-1)))
        with self.assertRaises(ValueError):normalize_options(dict(method='free-burns'))
        self.assertEqual(normalize_options(dict(method='fixed'))['method'],'fixed')

    def test_jupiter_preset_defaults_do_not_silently_select_uop_vehicle(self):
        options=preset_options({},'earth_sep_jupiter_2038')
        self.assertEqual(options['vehicle_preset'],'probe')
        self.assertEqual(options['vehicle']['initial_mass_kg'],1500.)
        self.assertEqual(options['vehicle']['minimum_mass_kg'],1100.)
        self.assertEqual(options['method'],'fixed')
        connected=preset_options({},'earth_sep_jupiter_connected')
        self.assertEqual(connected['method'],'fixed')

    def test_explicit_spacecraft_edits_survive_mission_defaults(self):
        options=preset_options(dict(vehicle_preset='uop',vehicle=dict(initial_mass_kg=9300.),method='joint'),'earth_sep_jupiter_2038')
        self.assertEqual(options['vehicle_preset'],'uop')
        self.assertEqual(options['vehicle']['initial_mass_kg'],9300.)
        self.assertEqual(options['method'],'joint')

    def test_custom_seed_replays_demonstrated_spacecraft_without_overriding_user(self):
        mission=dict(id='custom_uranus',vehicle_preset='flagship',recommended_method='fixed',
            recommended_vehicle=dict(initial_mass_kg=6000.,minimum_mass_kg=2800.))
        with patch('electric_propulsion.study_presets',return_value=[mission]):
            default=preset_options({},'custom_uranus')
            self.assertEqual(default['vehicle']['minimum_mass_kg'],2800.)
            changed=preset_options(dict(vehicle=dict(minimum_mass_kg=3000.)),'custom_uranus')
            self.assertEqual(changed['vehicle']['minimum_mass_kg'],3000.)
            other=preset_options(dict(vehicle_preset='probe'),'custom_uranus')
            self.assertEqual(other['vehicle']['initial_mass_kg'],1500.)
            self.assertEqual(other['vehicle']['minimum_mass_kg'],1100.)

    def test_failed_connection_explains_fuel_and_endpoint_constraints(self):
        r=dict(feasible=False,from_body='Earth',to_body='Jupiter',final_mass_kg=1000.,vehicle=dict(minimum_mass_kg=1100.),position_error_km=5000.,velocity_error_mps=8.)
        message=' '.join(connection_failures([r],2))
        self.assertIn('Earth → Jupiter',message);self.assertIn('xenon allowance exceeded',message)
        self.assertIn('5,000.0 km',message);self.assertIn('8.00 m/s',message)
        self.assertIn('Only 1 of 2 legs',message)

    def test_fast_earth_flyby_xyzv_interpolation_clears_surface(self):
        from scipy.interpolate import CubicHermiteSpline
        from integrate_export import hyperbolic_state
        mu=BODIES['Earth'][1];rp=BODIES['Earth'][2]+200.;r=np.array([rp,0.,0.]);v=np.array([0.,math.sqrt(13.**2+2*mu/rp),0.]);date=2451545.
        node=dict(body='Earth',periapsis_jd_tdb=date,peri_r_km=r.tolist(),peri_v_kms=v.tolist())
        dates=planet_patch_dates(node,date-2,date+2);seconds=(dates-date)*DAY
        states=np.array([hyperbolic_state(mu,r,v,float(t)) for t in seconds]);spline=CubicHermiteSpline(seconds,states[:,:3],states[:,3:])
        samples=np.linspace(-3600,3600,201);truth=np.array([kepler(r,v,float(t),mu)[0] for t in samples]);preview=spline(samples)
        self.assertLess(np.linalg.norm(preview-truth,axis=1).max(),.1)
        self.assertGreater(np.linalg.norm(preview,axis=1).min()-BODIES['Earth'][2],199.9)
        self.assertIn(date,dates)

class ElectricWorkflowTests(unittest.TestCase):
    def test_coast_export_matches_an_independent_kepler_solution(self):
        options=normalize_options(dict(method='fixed',vehicle_preset='bepi',cutoff_jd_tdb=2451500.,maxiter=1));state=np.array([AU,0,0,0,29.78,.5]);r,v=kepler(state[:3],state[3:],60*DAY);target=np.r_[r,v].tolist()
        # Synthetic boundary states test the exporter, not a real Earth/Jupiter mission.
        nodes=[dict(body='Earth',periapsis_jd_tdb=2451545.,exit_jd_tdb=2451546.,entry_state_km_kms=state.tolist(),exit_state_km_kms=state.tolist(),vinf_kms=5.),dict(body='Jupiter',periapsis_jd_tdb=2451607.,entry_jd_tdb=2451606.,entry_state_km_kms=target,vinf_kms=5.)]
        with tempfile.TemporaryDirectory() as directory:
            out=Path(directory);report=solve_plan(dict(nodes=nodes,name='Synthetic exporter test',sequence='EJ'),options,out)
            self.assertTrue(report['feasible']);self.assertEqual(report['propellant_kg'],0.)
            csv=np.loadtxt(out/'trajectory.csv',delimiter=',',skiprows=1);xyzv=np.loadtxt(out/'trajectory.xyzv')
            self.assertTrue(np.all(np.diff(csv[:,0])>0));np.testing.assert_allclose(csv[:,:7],xyzv,atol=1e-7,rtol=1e-12)
            self.assertLess(np.linalg.norm(csv[-1,1:4]-r),.01);self.assertTrue((out/'thrust_history.csv').is_file())

    def test_mass_carries_forward_and_failure_does_not_export_a_joined_path(self):
        options=normalize_options(dict(method='fixed',vehicle_preset='bepi',maxiter=1));v=ElectricVehicle(**options['vehicle']);calls=[]
        def arc(start,target,days,vehicle,**kw):
            calls.append(vehicle.initial_mass_kg);states=np.tile(np.r_[start,vehicle.initial_mass_kg,0.],(2,1));states[-1,6]-=2;states[-1,7]=.02
            return dict(report=dict(feasible=False,propellant_kg=2.,integrated_thrust_delta_v_kms=.02,position_error_km=100.,velocity_error_mps=5.),times_days=np.array([0.,days]),states_km_kms_kg=states,edges=np.array([0.,days]),controls=np.zeros((1,3)))
        state=[AU,0,0,0,29.,0];nodes=[dict(body='Earth',periapsis_jd_tdb=2451545.+100*i,entry_jd_tdb=2451544.+100*i,exit_jd_tdb=2451546.+100*i,entry_state_km_kms=state,exit_state_km_kms=state,vinf_kms=5.) for i in range(3)]
        with tempfile.TemporaryDirectory() as directory,patch('electric_propulsion.solve_arc',side_effect=arc),patch('electric_propulsion.plot_result'):
            p=Path(directory);(p/'trajectory.xyzv').write_text('stale export')
            r=solve_plan(dict(nodes=nodes,name='Test',sequence='EdvEdvJ'),options,p)
            self.assertEqual(calls,[v.initial_mass_kg,v.initial_mass_kg-2]);self.assertFalse(r['feasible']);self.assertFalse((p/'trajectory.xyzv').exists());self.assertEqual(r['hidden_patch_burn_kms'],0.)

    def test_gui_job_can_be_stopped_and_reloaded(self):
        from gui import App
        with tempfile.TemporaryDirectory() as directory,patch('gui.HERE',Path(directory)),patch('gui.ensure_data'),patch('gui.subprocess.Popen') as popen:
            app=App();root=app.folder('saved');(root/'candidates').mkdir(parents=True);identifier='a'*12;atomic_json(root/'candidates'/(identifier+'.json'),dict(id=identifier))
            process=MagicMock();process.poll.return_value=None;popen.return_value=process
            job=app.start_electric(dict(method='fixed',maxiter=1),'saved',identifier)
            self.assertEqual(app.electric_status(job['run'],job['job'])['state'],'running')
            with self.assertRaisesRegex(ValueError,'running'):app.start_electric({},'saved',identifier)
            self.assertEqual(app.cancel_electric(job['run'],job['job'])['state'],'cancelled');process.terminate.assert_called_once()
            self.assertEqual(app.electric_catalog()[0]['job'],job['job'])
            self.assertTrue((root/'candidates'/(identifier+'.json')).is_file())

if __name__=='__main__':unittest.main()
