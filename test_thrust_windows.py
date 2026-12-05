from pathlib import Path
import sys,os,unittest,copy,tempfile
from types import SimpleNamespace
from unittest.mock import patch
import numpy as np
import bootstrap
from electric_propulsion import normalize_options,allowed_thrust_windows,node_from_asymptotes
from low_thrust import ElectricVehicle,solve_arc,integrate_adaptive
from ephemeris import AU

class ThrustWindows(unittest.TestCase):
    def test_validation_and_cutoff_intersections(self):
        for value in ['bad',[[[.8,.2]]],[[[-.1,.2]]],[[[0,.6],[.5,1]]],[[[0,float('nan')]]]]:
            with self.assertRaises(ValueError):normalize_options(dict(thrust_windows_fraction=value))
        o=normalize_options(dict(thrust_windows_fraction=[[[0,.25],[.75,1]],[]],coast_days=2,cutoff_jd_tdb=1080))
        self.assertEqual(allowed_thrust_windows(o,dict(exit_jd_tdb=1000),dict(entry_jd_tdb=1100),0),[[2,25],[75,80]])
        self.assertEqual(allowed_thrust_windows(o,dict(exit_jd_tdb=1000),dict(entry_jd_tdb=1100),1),[])
        # Fractional schedules stretch with the re-solved leg; guard is in days.
        o['cutoff_jd_tdb']=None
        self.assertEqual(allowed_thrust_windows(o,dict(exit_jd_tdb=2000),dict(entry_jd_tdb=2200),0),[[2,50],[150,198]])

    def test_illegal_warm_history_cannot_bypass_coast(self):
        v=ElectricVehicle();s=np.array([AU,0,0,0,29.7,0.]);edges=np.array([0.,1.,2.,3.]);u=np.array([[.1,0,0],[.1,0,0],[.1,0,0]])
        _,truth=integrate_adaptive(s,edges,u,v)
        r=solve_arc(s,truth[-1,:6],3.,v,windows=[[0,1],[2,3]],segment_days=.5,step_days=.125,maxiter=1,initial_controls=dict(edges_days=edges.tolist(),controls=u.tolist()))
        coast=(r['edges'][:-1]>=1-1e-9)&(r['edges'][1:]<=2+1e-9)
        self.assertTrue(coast.any());np.testing.assert_array_equal(r['controls'][coast],0)
        self.assertNotEqual(r['report']['optimizer'].get('message'),'Existing finite-thrust history independently revalidated')

    def test_search_polynomials_cannot_fill_coast(self):
        from electric_search import fit_trial,normalize_search
        from test_electric_propulsion import CircularEphemerides
        ep=CircularEphemerides();t=2451545.
        nodes=[node_from_asymptotes('Earth',t,None,[4,1,0],ep,200,'departure'),node_from_asymptotes('Earth',t+730.5,[7,1,0],None,ep,500,'arrival')]
        d=nodes[1]['entry_jd_tdb']-nodes[0]['exit_jd_tdb']
        seed=dict(id='test',name='test',sequence='EdvE',vehicle_preset='probe',thrust_windows_fraction=[[[0,.25],[.75,1]]],warm_plan=dict(nodes=nodes,warm_controls=[dict(edges_days=[0,d],controls=[[.1,.1,.1]])]))
        options=normalize_options(dict(vehicle_preset='probe',method='fixed'))
        query=normalize_search(dict(target='Earth',start_jd_tdb=t,end_jd_tdb=t,minimum_c3=16,maximum_c3=18,max_flight_years=3,search_iterations=5))
        def fit(fun,x,**kw):
            x=x.copy();x[-18:]=.02;return SimpleNamespace(x=x,success=False,message='Test polynomial perturbation')
        with patch('electric_search.least_squares',side_effect=fit):plan,out=fit_trial(seed,t,ep,options,query)
        self.assertEqual(out['thrust_windows_fraction'],seed['thrust_windows_fraction'])
        w=plan['warm_controls'][0];e=np.array(w['edges_days']);u=np.array(w['controls']);d=e[-1]
        coast=(e[:-1]>=.25*d-1e-8)&(e[1:]<=.75*d+1e-8)
        self.assertTrue(coast.any());np.testing.assert_array_equal(u[coast],0)

    def test_joint_cannot_silently_ignore_explicit_windows(self):
        from electric_multiple_shooting import solve_joint
        with self.assertRaisesRegex(ValueError,'joint shooting does not support'):
            solve_joint({},normalize_options(dict(thrust_windows_fraction=[[]])),Path(tempfile.gettempdir()),None)

if __name__=='__main__':unittest.main(verbosity=2)

