"""Analytic mechanics, power limits and independent numerical replay tests."""
import unittest
import numpy as np
from low_thrust import ElectricVehicle,G0,grid,initial_state,integrate_adaptive,_propagate,thrust_capacity,solve_arc
from ephemeris import AU,DAY,MU_SUN
from dynamics import kepler

class ElectricCruiseTests(unittest.TestCase):
    def test_power_and_hardware_caps(self):
        v=ElectricVehicle();p=v.vector()
        self.assertAlmostEqual(thrust_capacity(1.,0.,p),.225)
        expected=.9*2*.62*(10000/9-500)/(G0*4000)
        self.assertAlmostEqual(thrust_capacity(3.,0.,p),expected)
        self.assertEqual(thrust_capacity(5.,0.,p),0.)

    def test_constant_force_mass_and_rocket_equation(self):
        v=ElectricVehicle(thrust_limit_n=.1,duty_cycle=1.,minimum_mass_kg=3000.)
        start=np.array([AU,0,0,0,0,0]);duration=10.;u=np.array([[1.,0,0]])
        _,h=integrate_adaptive(start,np.array([0.,duration]),u,v,mu_sun=0.)
        mf=v.initial_mass_kg-.1*duration*DAY/(G0*v.isp_s)
        dv=G0*v.isp_s*np.log(v.initial_mass_kg/mf)/1000
        self.assertAlmostEqual(h[-1,6],mf,places=8)
        self.assertAlmostEqual(h[-1,3],dv,places=10)
        self.assertAlmostEqual(h[-1,7],dv,places=10)

    def test_coast_matches_kepler(self):
        v=ElectricVehicle();start=np.array([AU,0,0,0,29.7846918,1.]);duration=120.
        _,h=integrate_adaptive(start,np.array([0.,duration]),np.zeros((1,3)),v)
        r,w=kepler(start[:3],start[3:],duration*DAY)
        self.assertLess(np.linalg.norm(h[-1,:3]-r),.01)
        self.assertLess(np.linalg.norm(h[-1,3:6]-w),1e-8)
        self.assertEqual(h[-1,6],v.initial_mass_kg)
        self.assertEqual(h[-1,7],0.)

    def test_mesh_refinement_agrees_with_adaptive(self):
        v=ElectricVehicle();start=np.array([AU,0,0,0,29.,1.]);edges=np.array([0.,30.,60.]);u=np.array([[.2,.1,0],[-.1,.2,.05]])
        _,history=integrate_adaptive(start,edges,u,v);truth=history[-1,:3]
        errors=[]
        for dt in [1.,.5,.25]:
            y,_,_=_propagate(initial_state(start,v),edges,u,v.vector(),dt,MU_SUN*DAY**2/AU**3)
            errors.append(np.linalg.norm(y[:3]*AU-truth))
        self.assertLess(errors[1],errors[0]/10)
        self.assertLess(errors[2],errors[1]/10)
        self.assertLess(errors[-1],.01)

    def test_exact_coast_boundaries(self):
        edges,active=grid(100.,[[7.,41.],[60.,93.]],20.)
        self.assertEqual(list(edges),[0.,7.,24.,41.,60.,76.5,93.,100.])
        self.assertEqual(list(active),[False,True,True,False,True,True,False])
        with self.assertRaises(ValueError):grid(100.,[[7,40],[30,60]])

    def test_invalid_vehicle_rejected(self):
        for changes in [dict(initial_mass_kg=1),dict(isp_s=0),dict(duty_cycle=2),dict(thrust_limit_n=-1),dict(efficiency=float('nan'))]:
            with self.assertRaises(ValueError):ElectricVehicle(**changes)

    def test_optimizer_recovers_independently_generated_endpoint(self):
        v=ElectricVehicle();start=np.array([AU,0,0,0,29.7,1.])
        _,known=integrate_adaptive(start,np.array([0.,20.,40.]),np.array([[.2,.1,.05],[.1,.3,-.03]]),v)
        r=solve_arc(start,known[-1,:6],40.,v,segment_days=20.,step_days=.125,maxiter=60)
        self.assertTrue(r['report']['feasible'],r['report'])
        self.assertLess(r['report']['position_error_km'],1.)
        self.assertGreater(r['report']['propellant_kg'],0.)
        self.assertLessEqual(r['report']['maximum_command_norm'],1.000001)

    def test_underresolved_control_rejected(self):
        v=ElectricVehicle();start=np.array([AU,0,0,0,29.7,1.])
        with self.assertRaisesRegex(ValueError,'at least two'):solve_arc(start,start,10.,v)

    def test_a_valid_saved_control_history_is_replayed_without_optimization(self):
        v=ElectricVehicle();start=np.array([AU,0,0,0,29.7,1.]);edges=np.array([0.,20.,40.]);u=np.array([[.1,.2,0],[.2,-.1,.01]])
        _,h=integrate_adaptive(start,edges,u,v);r=solve_arc(start,h[-1,:6],40.,v,initial_controls=dict(edges_days=edges.tolist(),controls=u.tolist()))
        self.assertTrue(r['report']['feasible']);self.assertEqual(r['report']['optimizer']['iterations'],0)

    def test_endpoint_refinement_preserves_existing_thrust_switch_times(self):
        v=ElectricVehicle();start=np.array([AU,0,0,0,29.7,1.]);edges=np.array([0.,7.,26.,60.]);u=np.array([[.2,.1,.05],[-.1,.2,.03],[.15,-.1,0.]])
        desired=u.copy();desired[-1]+=[.001,.0015,.0002]
        _,h=integrate_adaptive(start,edges,desired,v)
        r=solve_arc(start,h[-1,:6],60.,v,initial_controls=dict(edges_days=edges.tolist(),controls=u.tolist()),segment_days=25.,step_days=.125,maxiter=20,position_tolerance_km=1.)
        self.assertTrue(r['report']['feasible'],r['report'])
        for t in edges:self.assertTrue(np.any(np.abs(r['edges']-t)<1e-9))

    def test_low_power_taper_never_creates_thrust_below_minimum_power(self):
        v=ElectricVehicle(array_power_1au_w=1500.,power_taper_w=200.)
        self.assertAlmostEqual(thrust_capacity(np.sqrt(1.5),0,v.vector()),0.,places=12)
        self.assertEqual(thrust_capacity(2.,0,v.vector()),0.)
        radius=np.sqrt(1500./1050.);fraction=.25**2*(3-2*.25);expected=fraction*.9*2*.62*550/(G0*4000)
        self.assertAlmostEqual(thrust_capacity(radius,0,v.vector()),expected)

if __name__=='__main__':unittest.main()
