import bootstrap
import json,math,tempfile,unittest
from pathlib import Path
import numpy as np
from ephemeris import AU,DAY,calendar
from electric_propulsion import normalize_options
from electric_reporting import write_electric_report

class ElectricReportTests(unittest.TestCase):
    def test_scaled_reference_preserves_acceleration_and_fuel_fraction(self):
        from electric_propulsion import scale_vehicle,vehicle_presets
        from low_thrust import ElectricVehicle,integrate_adaptive
        original=ElectricVehicle(**vehicle_presets()['probe']['vehicle']);scaled=ElectricVehicle(**scale_vehicle('probe',3000.))
        state=[AU,0,0,0,29.78,0];edges=np.array([0.,15.,30.]);controls=np.array([[.1,.2,0],[0,.1,.1]])
        _,a=integrate_adaptive(state,edges,controls,original);_,b=integrate_adaptive(state,edges,controls,scaled)
        np.testing.assert_allclose(a[:,:6],b[:,:6],rtol=1e-12,atol=1e-7)
        np.testing.assert_allclose(a[:,6]*2,b[:,6],rtol=1e-12)
        self.assertAlmostEqual(a[-1,7],b[-1,7],places=10)
        self.assertEqual(scaled.bus_power_w,2*original.bus_power_w)
        self.assertEqual(scaled.minimum_ep_power_w,2*original.minimum_ep_power_w)

    def test_catalog_covers_each_planet_and_seed_proxy_keeps_physical_c3(self):
        from unittest.mock import patch
        from electric_propulsion import study_presets,node_from_asymptotes
        from electric_seeds import preset_plan
        from test_electric_propulsion import CircularEphemerides
        planets={'Mercury','Venus','Earth','Mars','Jupiter','Saturn','Uranus','Neptune'}
        self.assertTrue(planets.issubset({m['events'][-1]['body'] for m in study_presets()}))
        ep=CircularEphemerides();node=node_from_asymptotes('Earth',2451545.,None,[math.sqrt(28),0,0],ep,200.,'departure')
        p=dict(id='proxy',events=[dict(body='Earth',jd_tdb=2451545.),dict(body='Jupiter',jd_tdb=2452500.)],name='Proxy test',sequence='EdvJ',notes='',sources=[],launch_c3_km2_s2=20.3,impulsive_seed=dict(launch_c3_km2_s2=28.))
        with patch('electric_seeds.study_presets',return_value=[p]),patch('electric_seeds.prepare_ephemerides',return_value=ep),patch('electric_seeds.candidate_plan',return_value=dict(nodes=[node])):
            plan,_,_=preset_plan('proxy',Path('unused'),{})
        self.assertAlmostEqual(plan['nodes'][0]['vinf_kms']**2,20.3,places=8)
        self.assertEqual(p['impulsive_seed']['launch_c3_km2_s2'],28.)

    def case(self,outward=True):
        start=2451544.5
        nodes=[dict(body='Earth',periapsis_jd_tdb=start,exit_jd_tdb=start+1,vinf_kms=3.,altitude_km=200.),dict(body='Jupiter',periapsis_jd_tdb=start+12,entry_jd_tdb=start+11,vinf_kms=5.,altitude_km=10000.)]
        radii=np.linspace(2.,5.,41) if outward else np.ones(41)
        dates=np.linspace(start+1,start+11,41);states=np.zeros((41,8));states[:,0]=radii*AU;states[:,3]=(radii[-1]-radii[0])*AU/(10*DAY);states[:,6]=1500
        report=dict(feasible=True,initial_mass_kg=1500.,propellant_kg=1.,launch_c3_km2_s2=9.,legs=[dict(from_body='Earth',to_body='Jupiter',propellant_kg=1.,integrated_thrust_delta_v_kms=.01)])
        commands=[dict(leg=1,start_jd_tdb=start+1,end_jd_tdb=start+11,capacity_fraction=.5,ux=.5,uy=0.,uz=0.)]
        return dict(name='<script>unsafe title</script>',nodes=nodes),normalize_options(dict(vehicle_preset='probe')),report,[(dates,states)],commands

    def test_power_shutdown_is_an_actual_off_event_not_a_commanded_burn(self):
        with tempfile.TemporaryDirectory() as temp:
            args=self.case();r=write_electric_report(Path(temp),*args)
            expected=2451544.5+1+10*(math.sqrt(15)-2)/3
            off=next(e for e in r['events'] if e['event']=='Engine OFF')
            self.assertLess(abs(off['jd_tdb']-expected)*DAY,1.)
            self.assertEqual(off['calendar_tdb'],calendar(off['jd_tdb']))
            self.assertAlmostEqual(r['thrust_on_days']+r['thrust_off_days'],12.)
            self.assertTrue(any(e['engine_state']=='OFF' and 'solar power' in e['reason'] for e in r['propulsion_timeline']))
            text=(Path(temp)/'electric_report.html').read_text(encoding='utf-8')
            self.assertIn('&lt;script&gt;',text);self.assertNotIn('<script>',text)
            self.assertTrue((Path(temp)/'mission_events.csv').is_file())

    def test_command_switch_does_not_invent_an_engine_off(self):
        with tempfile.TemporaryDirectory() as temp:
            plan,options,r,h,s=self.case(False);a=s[0]['start_jd_tdb'];b=s[0]['end_jd_tdb'];mid=(a+b)/2
            s=[dict(s[0],end_jd_tdb=mid),dict(s[0],start_jd_tdb=mid,ux=0.,uy=.5)]
            r=write_electric_report(Path(temp),plan,options,r,h,s)
            self.assertEqual(len([e for e in r['events'] if e['event']=='Engine ON']),1)
            self.assertEqual(len([e for e in r['events'] if e['event']=='Engine OFF']),1)
            self.assertEqual(len([e for e in r['propulsion_timeline'] if e['engine_state']=='ON']),1)

    def test_disabled_engine_and_failed_plan_are_explicit(self):
        with tempfile.TemporaryDirectory() as temp:
            plan,options,r,h,s=self.case(False);r['feasible']=False;options['vehicle']['duty_cycle']=0.
            result=write_electric_report(Path(temp),plan,options,r,h,s)
            self.assertEqual(result['thrust_on_days'],0.)
            self.assertIn('diagnostic',result['timeline_scope'])
            self.assertIn('NOT CONNECTED',(Path(temp)/'electric_report.html').read_text(encoding='utf-8'))

    def test_duplicate_absolute_jd_samples_do_not_break_reporting(self):
        with tempfile.TemporaryDirectory() as temp:
            plan,options,r,h,s=self.case(False);dates,states=h[0]
            h=[(np.insert(dates,10,dates[10]),np.insert(states,10,states[10],axis=0))]
            result=write_electric_report(Path(temp),plan,options,r,h,s)
            self.assertAlmostEqual(result['thrust_on_days']+result['thrust_off_days'],12.)

if __name__=='__main__':unittest.main()
