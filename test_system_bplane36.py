import json,math,tempfile,shutil,unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from ephemeris import AU,BODIES,JD0,atomic_json
from arrival_geometry import closest_plane_axis,validate_plane_target,inclination_bounds,unit
from integrate_export import planet_pieces
import system_ops as s
from system_arrival_cache import signature,validate,remember,find
from test_system_reuse26 import ArrivalCacheTests

TARGET=dict(mode='minimize_reference_inclination',pole_vector=[-.5812748378499364,.5190375662915602,-.6266734138773278],name='Triton orbital plane')
class Planet:
    def state(self,body,date):return np.array([30*AU,0,0,0,5.4,0])

class PlaneTests(unittest.TestCase):
    def test_plane_normal_is_globally_closest_to_reference_for_fixed_asymptote(self):
        rng=np.random.default_rng(724)
        for _ in range(16):
            u=unit(rng.normal(size=3));k=unit(rng.normal(size=3));h=closest_plane_axis(u,k)
            self.assertAlmostEqual(h@u,0.,places=13)
            self.assertAlmostEqual(math.degrees(math.acos(np.clip(h@k,-1,1))),inclination_bounds(u,k)[0],places=10)
            b=unit(np.cross(u,h))
            for angle in np.linspace(0,2*np.pi,101):self.assertGreaterEqual(h@k+1e-12,(math.cos(angle)*h+math.sin(angle)*b)@k)
    def test_neptune_patch_can_be_retrograde_and_preserve_incoming_energy(self):
        incoming=np.array([3.,-5.,1.]);node=planet_pieces('Neptune',2468756.38,Planet(),uin=incoming,altitude=10000,terminal=True,arrival_plane_target=TARGET)
        r,v=node['peri_position'],node['peri_in_velocity'];h=unit(np.cross(r,v));pole=unit(TARGET['pole_vector'])
        from arrival_geometry import planet_pole
        self.assertLess(h@planet_pole('Neptune',2468756.38),0)
        self.assertAlmostEqual(math.degrees(math.acos(np.clip(h@pole,-1,1))),inclination_bounds(incoming,pole)[0],places=10)
        self.assertAlmostEqual(v@v-2*BODIES['Neptune'][1]/np.linalg.norm(r),incoming@incoming,places=9)
        self.assertEqual(node['arrival_plane_target']['name'],TARGET['name'])
    def test_modes_and_degenerate_plane_rejected(self):
        self.assertIsNone(validate_plane_target(None))
        canonical=validate_plane_target(TARGET)
        for _ in range(20):self.assertEqual(validate_plane_target(canonical),canonical)
        for value in [{},dict(TARGET,pole_vector=[0,0,0]),dict(TARGET,pole_vector=[float('nan'),0,0]),dict(TARGET,mode='reverse_time')]:
            with self.assertRaises(ValueError):validate_plane_target(value)
        with self.assertRaises(ValueError):closest_plane_axis([0,0,1],[0,0,1])
        with self.assertRaises(ValueError):planet_pieces('Neptune',JD0,Planet(),uin=np.array([3.,1,2]),terminal=True,arrival_plane_target=TARGET,arrival_inclination_deg=90)
        for value in [1,'yes',None]:
            with self.assertRaises(ValueError):s.normalize_options(dict(retarget_arrival_plane=value),'Neptune')
        self.assertTrue(s.normalize_options({},'Neptune')['retarget_arrival_plane'])
        self.assertFalse(s.normalize_options(dict(retarget_arrival_plane=False),'Neptune')['retarget_arrival_plane'])
        self.assertTrue(s.normalize_options(dict(retarget_arrival_plane=True),'Neptune')['retarget_arrival_plane'])
    def test_finite_coast_matching_preserves_reference_plane_constraint(self):
        from test_finite_targeting import CircularPlanets
        from dynamics import lambert
        from finite_targeting import match_finite_patches
        ep=CircularPlanets();a=ep.state('Earth',JD0);b=ep.state('Venus',JD0+160);va,vb=lambert(a[:3],b[:3],160,(0,True));u=va-a[3:]
        target=dict(mode='minimize_reference_inclination',pole_vector=[0,0,-1],name='Test retrograde plane')
        nodes=[planet_pieces('Earth',JD0,ep,uout=u,departure=True),planet_pieces('Venus',JD0+160,ep,uin=vb-b[3:],altitude=300,terminal=True,arrival_plane_target=target)]
        q=dict(dsms=[],segments=[dict(r=a[:3].tolist(),v=va.tolist(),start_jd=JD0,end_jd=JD0+160)],branches=[[0,True]])
        config=dict(min_c3=5.,max_c3=float(u@u)*1.2,minimum_altitude_km={'Earth':200,'Venus':300})
        new,_,report=match_finite_patches(nodes,q,config,ep,max_nfev=30,max_epoch_shift_days=0)
        self.assertLessEqual(report['matched_cruise_delta_v_kms'],report['baseline_cruise_delta_v_kms'])
        terminal=new[-1];r=terminal['peri_position'];v=terminal['peri_in_velocity'];mu=BODIES['Venus'][1];rp=np.linalg.norm(r);ni2=v@v-2*mu/rp;alpha=math.asin(1/(1+rp*ni2/mu));direction=math.sin(alpha)*unit(r)+math.cos(alpha)*unit(v)
        expected=math.cos(math.radians(inclination_bounds(direction,[0,0,-1])[0]))
        self.assertAlmostEqual(float(unit(np.cross(r,v))@np.array([0,0,-1])),expected,places=12)
        self.assertTrue(any(row['node_index']==1 for row in report['parameter_schema']))

class PlaneCacheTests(unittest.TestCase):
    def setUp(self):
        self.fixture=ArrivalCacheTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
    def test_default_cache_cannot_satisfy_retargeted_request(self):
        f=self.fixture;remember(f.export,f.request,'Uranus',20000)
        request=dict(f.request,_arrival_plane_target=TARGET)
        self.assertNotEqual(signature(request,'Uranus',20000),signature(f.request,'Uranus',20000))
        self.assertIsNone(find(request,'Uranus',20000))
        with self.assertRaisesRegex(ValueError,'B-plane'):validate(f.export,request,'Uranus',20000)
    def test_retargeted_cache_only_reuses_matching_pole(self):
        f=self.fixture;report=json.loads((f.export/'integration_report.json').read_text(encoding='utf-8'));report['arrival_plane_target_option']=validate_plane_target(TARGET);atomic_json(f.export/'integration_report.json',report)
        request=dict(f.request,_arrival_plane_target=TARGET);remember(f.export,request,'Uranus',20000)
        self.assertEqual(find(request,'Uranus',20000)[0],f.export)
        other=dict(TARGET,pole_vector=[0,0,1]);self.assertIsNone(find(dict(request,_arrival_plane_target=other),'Uranus',20000))
        self.assertIsNone(find(f.request,'Uranus',20000))

if __name__=='__main__':unittest.main()
