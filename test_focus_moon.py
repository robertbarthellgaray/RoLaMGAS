import bootstrap
import unittest,math
from unittest.mock import patch
import numpy as np
from ephemeris import BODIES
from arrival_geometry import unit
import system_ops as s
from arrival_plane_objective import system_reference
from system_ops_resonance import useful,inclination_angles

class FocusTests(unittest.TestCase):
    def test_focus_overrides_multiple_or_empty_assist_selection(self):
        for ids in ([],['701','702']):
            opts=s.normalize_options(dict(focus_moon_id=703,moon_ids=ids,tour_objective='inclination'),'Uranus')
            self.assertEqual(opts['moon_ids'],['703']);self.assertEqual(opts['focus_moon_id'],'703')
        with self.assertRaises(ValueError):s.normalize_options(dict(focus_moon_id='606'),'Uranus')
        with self.assertRaises(ValueError):s.normalize_options(dict(reference_plane='target_moon'),'Uranus')
    def test_focus_uses_jpl_direction_and_fixed_reference(self):
        y=np.array([435910.,0,0,0,-1.4,3.2]);date=2469639.5
        opts=s.normalize_options(dict(focus_moon_id='703'),'Uranus')
        self.assertIsNone(system_reference('Uranus',date,opts)['pole_vector'])
        ref=s.set_reference('Uranus',date,opts,lambda *args:y)
        self.assertEqual(ref['name'],'Titania orbital plane')
        np.testing.assert_allclose(ref['pole_vector'],unit(np.cross(y[:3],y[3:])))
        # Compare every later state to the same original JPL plane.
        np.testing.assert_allclose(s.reference('Uranus',date+900,opts)['pole_vector'],ref['pole_vector'])
    def test_inclination_objective_requires_actual_assist_improvement(self):
        a=dict(apoapsis_km=5e6,periapsis_km=50000,eccentricity=.98,inclination_deg=60.)
        b=dict(a,inclination_deg=59.,apoapsis_km=5.2e6)
        self.assertTrue(useful(a,b,'inclination'))
        self.assertFalse(useful(a,dict(b,inclination_deg=61.),'inclination'))
        self.assertFalse(useful(a,a,'inclination',observation=True))
    def test_plane_angle_seed_is_not_limited_to_four_quadrants(self):
        from test_system_ops import circular_moon_fixture
        start,state,apo,burn,date,moon,moon_state=circular_moon_fixture()
        opts=s.normalize_options(dict(tour_objective='inclination'),'Jupiter')
        pole=unit([.3,.4,1.]);u=np.array([-2.,-3.,2.])
        angles=inclination_angles('Jupiter',u,date,moon,moon_state,opts,pole)
        self.assertTrue(angles)
        from system_ops import hyperbola,orbit_elements
        from ephemeris import DAY
        center=moon_state(moon['name'],date);soi=np.linalg.norm(center[:3])*(moon['gm']/BODIES['Jupiter'][1])**.4
        def angle_result(a):
            h=hyperbola(u,a,moon['radius_km']+opts['min_moon_altitude_km'],soi,moon['gm'],pole)
            return orbit_elements(moon_state(moon['name'],date+h['dt']/DAY)+h['exit'],BODIES['Jupiter'][1],pole)['inclination_deg']
        self.assertLessEqual(min(map(angle_result,angles)),min(angle_result(a) for a in [0,math.pi/2,math.pi,3*math.pi/2])+1e-5)
    def test_focused_search_keeps_other_moons_in_clearance_audit(self):
        from test_system_ops import circular_moon_fixture
        start,state,*_=circular_moon_fixture();moons=[m for m in s.usable_moons('Jupiter') if m['group']=='main']
        opts=s.normalize_options(dict(focus_moon_id='504',max_encounters=0,compute_backend='cpu'),'Jupiter')
        s.set_reference('Jupiter',start,opts,lambda *a:np.array([1882700.,0,0,0,8.2,0]))
        with patch('system_ops_beam.search',return_value=dict(counters={})) as run:
            s.search_tour('Jupiter',start,state,moons,None,opts)
        args=run.call_args.args
        self.assertEqual([m['id'] for m in args[3]],['504'])
        self.assertEqual(len(args[9]),4)

if __name__=='__main__':unittest.main()
