"""Reactor power, mass flow, GPU parity and orbit-capable arrival constraints."""
import json,math,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from dataclasses import replace
from low_thrust import ElectricVehicle,thrust_capacity,G0,integrate_adaptive,initial_state,_propagate
from ephemeris import AU,DAY,MU_SUN,jd
from electric_propulsion import vehicle_presets,scale_vehicle,normalize_options,capture_estimate,power_description,node_from_asymptotes
from electric_search import normalize_search,arrival_speed_limit,seed_pool,transport_seed
from horizons_targets import pluto_identity,register_target
from test_electric_objects import ObjectEphemerides,OBJECT


class NuclearElectricTests(unittest.TestCase):
    def test_neptune_has_its_own_braking_initializations_without_small_body_mode(self):
        from electric_nep_seeds import seeds
        options=normalize_options(dict(vehicle_preset='nep_explorer'))
        search=normalize_search(dict(target='Neptune',launch_start='2030-01-01',launch_end='2030-01-01',max_flight_years=16,launch_c3=30))
        rows=seeds(search,options)
        self.assertEqual(len(rows),3)
        self.assertTrue(all(row['events'][-1]['body']=='Neptune' for row in rows))
        self.assertTrue(all(row['initialization']=='nep_dates' for row in rows))

    def reference(self):return ElectricVehicle(**vehicle_presets()['nep_jimo']['vehicle'])

    def test_reactor_startup_shutdown_and_clock_across_legs(self):
        v=ElectricVehicle(array_power_1au_w=0,constant_power_w=20000,bus_power_w=0,minimum_ep_power_w=0,array_power_cap_w=20000,thrust_limit_n=10.,reactor_start_days=2.,reactor_stop_days=5.)
        force=thrust_capacity(30.,3.,v.vector())
        self.assertGreater(force,0.)
        for t in (0.,2.,5.,100.):self.assertEqual(thrust_capacity(30.,t,v.vector()),0.)
        self.assertAlmostEqual(thrust_capacity(30.,2.5,v.vector()),force/2)
        self.assertAlmostEqual(thrust_capacity(30.,4.5,v.vector()),force/2)
        self.assertEqual(thrust_capacity(30.,0.,replace(v,array_age_days=3.).vector()),force)
        with self.assertRaises(ValueError):replace(v,reactor_stop_days=1.)

    def test_zero_power_coast_does_not_skip_a_future_reactor_start(self):
        v=ElectricVehicle(array_power_1au_w=0,constant_power_w=10000,bus_power_w=0,minimum_ep_power_w=0,reactor_start_days=2.,reactor_stop_days=8.)
        state=np.array([30*AU,0,0,1.,3.,0.]);edges=np.array([0.,10.]);commands=np.array([[.3,.2,0.]])
        fast,_,_=_propagate(initial_state(state,v),edges,commands,v.vector(),.125,MU_SUN*DAY**2/AU**3)
        slow,_,_=_propagate(initial_state(state,v),edges,commands,v.vector(),.125,MU_SUN*DAY**2/AU**3,False)
        np.testing.assert_allclose(fast,slow,atol=1e-13,rtol=1e-13)
        self.assertLess(fast[6],1.)

    def test_gpu_reactor_activation_matches_cpu_across_the_same_interval(self):
        from gpu_propagation import GPUPropagator
        try:gpu=GPUPropagator()
        except (OSError,RuntimeError) as exc:self.skipTest(str(exc))
        v=ElectricVehicle(array_power_1au_w=0,constant_power_w=10000,bus_power_w=0,minimum_ep_power_w=0,reactor_start_days=2.,reactor_stop_days=8.)
        state=np.array([30*AU,0,0,1.,3.,0.]);edges=np.array([0.,10.]);u=np.array([[.3,.2,0.]])
        expected,_,_=_propagate(initial_state(state,v),edges,u,v.vector(),.125,MU_SUN*DAY**2/AU**3)
        with gpu:actual,_=gpu.propagate([[dict(state=state,edges_days=edges,controls=u,age_days=0.)]],v.vector(),.125,MU_SUN*DAY**2/AU**3)
        np.testing.assert_allclose(actual[0,0],expected,rtol=2e-12,atol=1e-12)

    def test_paper_force_and_mass_flow_independent_of_distance(self):
        v=self.reference()
        for radius in (1.,5.2,30.,100.):
            for days in (0.,6000.):self.assertAlmostEqual(thrust_capacity(radius,days,v.vector()),2.26)
        self.assertAlmostEqual(2.26/(G0*6000)*1e6,38.4093,places=3)

    def test_combined_power_bus_cap_efficiency_and_degradation(self):
        v=ElectricVehicle(array_power_1au_w=10000,constant_power_w=4000,bus_power_w=1000,array_power_cap_w=7000,minimum_ep_power_w=0,thrust_limit_n=10.,duty_cycle=1.,array_degradation_per_year=.1)
        self.assertAlmostEqual(thrust_capacity(1.,0.,v.vector()),2*v.efficiency*6000/(G0*v.isp_s))
        self.assertAlmostEqual(thrust_capacity(10.,365.25,v.vector()),2*v.efficiency*3090/(G0*v.isp_s))
        with self.assertRaises(ValueError):replace(v,constant_power_w=-1.)
        self.assertEqual(power_description(v)['mode'],'hybrid')

    def test_legacy_json_remains_solar_and_new_power_scales_with_mass(self):
        old=dict(vehicle_presets()['probe']['vehicle']);old.pop('constant_power_w')
        self.assertEqual(ElectricVehicle(**old).constant_power_w,0.)
        scaled=ElectricVehicle(**scale_vehicle('nep_jimo',10000))
        self.assertEqual(scaled.constant_power_w,47500.)
        self.assertAlmostEqual(thrust_capacity(40.,0.,scaled.vector())/scaled.initial_mass_kg,2.26/20000)

    def test_deep_space_replay_obeys_rocket_equation(self):
        v=self.reference();duration=20.;state=np.array([40*AU,0,0,0,0,0.])
        _,h=integrate_adaptive(state,np.array([0.,duration]),np.array([[-1.,0,0]]),v,mu_sun=0.)
        mass=v.initial_mass_kg-2.26*duration*DAY/(G0*v.isp_s)
        self.assertAlmostEqual(h[-1,6],mass,places=7)
        self.assertAlmostEqual(-h[-1,3],G0*v.isp_s*math.log(v.initial_mass_kg/mass)/1000,places=10)

    def test_arrival_cap_covers_circular_capture_and_rejects_unknown_gravity(self):
        register_target(pluto_identity());search=normalize_search(dict(target_object=pluto_identity(),arrival_goal='capture',arrival_altitude_km=1000,max_capture_dv_kms=.5))
        limit=arrival_speed_limit(search)
        node=node_from_asymptotes('Pluto',jd('2030-01-01'),[limit,0,0],None,ObjectEphemerides(),1000.,'arrival')
        result=capture_estimate(node)
        self.assertAlmostEqual(result['delta_v_kms'],.5,places=10);self.assertFalse(result['applied'])
        search['max_capture_dv_kms']=.001
        with self.assertRaisesRegex(ValueError,'near-parabolic'):arrival_speed_limit(search)
        unknown=normalize_search(dict(target_object=OBJECT,arrival_goal='capture'))
        with self.assertRaisesRegex(ValueError,'measured'):arrival_speed_limit(unknown)

    def test_nep_adds_dated_initial_guesses_without_inherited_pass(self):
        from electric_nep_seeds import seeds,materialize
        q=normalize_search(dict(target_object=pluto_identity(),launch_start='2030-01-01',launch_end='2030-01-01',max_flight_years=14,arrival_goal='capture',max_arrival_vinf_kms=.5))
        options=normalize_options(dict(vehicle_preset='nep_explorer'))
        values=seeds(q,options);self.assertEqual(len(values),3)
        self.assertAlmostEqual(values[-1]['events'][-1]['jd_tdb']-values[-1]['events'][0]['jd_tdb'],14*365.25)
        self.assertFalse(any(p.get('warm_plan') for p in values))
        self.assertEqual(seeds(q,normalize_options({})),[])
        ep=ObjectEphemerides();p=materialize(values[-1],q['start_jd_tdb'],ep,options,q)
        self.assertEqual(len(p['warm_plan']['warm_controls']),1)
        self.assertLessEqual(p['warm_plan']['nodes'][-1]['vinf_kms'],.5)
        self.assertTrue(all(np.linalg.norm(u)<=.85000001 for u in p['warm_plan']['warm_controls'][0]['controls']))

    def test_gpu_and_cpu_match_with_constant_power_and_carried_mass(self):
        from gpu_propagation import GPUPropagator
        try:gpu=GPUPropagator()
        except (OSError,RuntimeError) as exc:self.skipTest(str(exc))
        v=self.reference();state=np.array([30*AU,0,0,0,5.,.3]);jobs=[];expected=[];mass=v.initial_mass_kg
        for age in (0.,3000.):
            edges=np.array([0.,8.,20.]);u=np.array([[.5,.2,.1],[-.2,.1,0]])
            cur=replace(v,initial_mass_kg=mass,array_age_days=age)
            y,r,_=_propagate(initial_state(state,cur),edges,u,cur.vector(),.25,MU_SUN*DAY**2/AU**3)
            expected.append(y);mass=y[6]*mass
            jobs.append(dict(state=state,edges_days=edges,controls=u,age_days=age))
        with gpu:actual,_=gpu.propagate([jobs],v.vector(),.25,MU_SUN*DAY**2/AU**3)
        np.testing.assert_allclose(actual[0],expected,rtol=2e-12,atol=1e-12)


if __name__=='__main__':unittest.main(verbosity=2)
