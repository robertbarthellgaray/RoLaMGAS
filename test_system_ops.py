"""Scientific and interface checks for the finite moon-tour prototype."""
import math,tempfile,unittest
from pathlib import Path
import numpy as np
from scipy.integrate import solve_ivp
from scipy.optimize import brentq
from ephemeris import BODIES,DAY
from arrival_geometry import planet_pole
import system_ops as s


def circular_moon_fixture():
    parent='Jupiter';mu=BODIES[parent][1];start=2464668.5;rp=500000.;ra=12000000.
    y=np.array([rp,0.,0.,0.,math.sqrt(mu*(2/rp-2/(rp+ra))),0.])
    orbit=s.orbit_elements(y,mu);period=orbit['period_days'];rb=1882700.
    arc=s.coast_arc(start,start+period,y,mu)
    crossing=brentq(lambda dt:np.linalg.norm(arc['state'](start+dt)[:3])-rb,period/2,period-1e-5,xtol=1e-10)
    intercept=start+crossing;position=arc['state'](intercept)[:3]
    n=math.sqrt(mu/rb**3);phase=math.atan2(position[1],position[0])-n*crossing*DAY
    def moon_state(name,date):
        theta=phase+n*(date-start)*DAY
        return np.array([rb*math.cos(theta),rb*math.sin(theta),0.,-rb*n*math.sin(theta),rb*n*math.cos(theta),0.])
    moon=dict(id='504',name='Callisto',gm=7179.28340,radius_km=2410.30)
    apo=start+period/2
    return start,y,apo,arc['state'](apo),intercept,moon,moon_state


class OptionTests(unittest.TestCase):
    def test_default_encounter_count_is_unlimited_but_explicit_old_settings_survive(self):
        self.assertIsNone(s.normalize_options({},'Saturn')['max_encounters'])
        self.assertEqual(s.normalize_options({'max_encounters':3},'Saturn')['max_encounters'],3)
        self.assertEqual(s.normalize_options({},'Venus')['max_encounters'],0)

    def test_supported_systems(self):
        for parent in s.SUPPORTED:
            o=s.normalize_options({},parent);self.assertEqual(parent,o['parent'])
            self.assertTrue(o['moon_ids'] or o['max_encounters']==0)

    def test_aliases(self):
        o=s.normalize_options(dict(periapsis_altitude_km=200000,apoapsis_radius_km=2e7,max_flybys=1,
            minimum_moon_altitude_km=500,moons=['504'],low_inclination=False),'Jupiter')
        self.assertEqual(o['max_encounters'],1);self.assertEqual(o['moon_ids'],['504']);self.assertFalse(o['prefer_low_inclination'])

    def test_reject_ranges(self):
        for key,value in [('duration_days',float('nan')),('duration_days',-1),('max_encounters',1.2),
                          ('min_moon_altitude_km',0),('correction_cap_mps',9000),('moon_ids',['9999'])]:
            with self.subTest(key=key):
                with self.assertRaises(ValueError):s.normalize_options({key:value},'Jupiter')

    def test_apo_not_below_peri(self):
        with self.assertRaises(ValueError):s.normalize_options(dict(capture_apoapsis_km=300000,capture_periapsis_altitude_km=500000),'Jupiter')

    def test_inner_supported(self):
        self.assertEqual(s.normalize_options({},'Earth')['moon_ids'],['301'])

    def test_zero_moons_allowed_capture_only(self):
        self.assertEqual(s.normalize_options(dict(moon_ids=[],max_encounters=0),'Jupiter')['moon_ids'],[])


class CaptureTests(unittest.TestCase):
    def incoming(self):
        mu=BODIES['Jupiter'][1];r=500000.;speed=math.sqrt(6.**2+2*mu/r)
        return np.array([r,0,0,0,speed*math.cos(.1),speed*math.sin(.1)])

    def test_bound_and_exact_apo(self):
        incoming=self.incoming();o=s.normalize_options(dict(prefer_low_inclination=False,capture_burn_cap_mps=4000),'Jupiter')
        y,b=s.capture_state(incoming,'Jupiter',2464668.5,o);orbit=s.orbit_elements(y,BODIES['Jupiter'][1])
        np.testing.assert_array_equal(y[:3],incoming[:3]);self.assertAlmostEqual(orbit['apoapsis_km'],o['capture_apoapsis_km'],places=5)
        np.testing.assert_allclose(y[3:]-incoming[3:],b['delta_v_kms'],atol=1e-13)

    def test_tilt_is_included(self):
        incoming=self.incoming();o=s.normalize_options(dict(capture_burn_cap_mps=3000),'Jupiter')
        y,b=s.capture_state(incoming,'Jupiter',2464668.5,o)
        self.assertLessEqual(b['magnitude_mps'],3000+1e-8)
        self.assertAlmostEqual(np.linalg.norm(y[3:]-incoming[3:])*1000,b['magnitude_mps'])
        self.assertGreaterEqual(b['magnitude_mps'],b['minimum_cost_capture_mps']-1e-8)

    def test_budget_rejects_insertion(self):
        with self.assertRaisesRegex(ValueError,'Capture alone needs'):
            s.capture_state(self.incoming(),'Jupiter',2464668.5,s.normalize_options(dict(capture_burn_cap_mps=1),'Jupiter'))

    def test_surface_rejected(self):
        with self.assertRaises(ValueError):s.capture_state([10000,0,0,0,40,0],'Jupiter',2464668.5,s.normalize_options({},'Jupiter'))

    def test_fixed_position_plane_floor(self):
        incoming=self.incoming();angle=.3;incoming[:3]=500000*np.array([math.cos(angle),0,math.sin(angle)])
        incoming[3:]=[0,24,0];o=s.normalize_options(dict(capture_burn_cap_mps=15000),'Jupiter')
        y,b=s.capture_state(incoming,'Jupiter',2464668.5,o);pole=planet_pole('Jupiter',2464668.5)
        lower=math.degrees(math.asin(abs(s.unit(y[:3])@pole)))
        self.assertAlmostEqual(s.orbit_elements(y,BODIES['Jupiter'][1],pole)['inclination_deg'],lower,places=7)


class HyperbolaTests(unittest.TestCase):
    def setUp(self):self.h=s.hyperbola(np.array([3.,2.,.4]),1.2,3000.,50000.,7179.2834,[0.,0.,1.])

    def test_energy_conserved(self):
        for state in [self.h[k] for k in ('entry','peri_state','exit')]:
            energy=state[3:]@state[3:]/2-7179.2834/np.linalg.norm(state[:3])
            self.assertAlmostEqual(energy,self.h['incoming_vinf_kms']**2/2,places=10)

    def test_soi_and_peri_radii(self):
        self.assertAlmostEqual(np.linalg.norm(self.h['entry'][:3]),50000,places=7)
        self.assertAlmostEqual(np.linalg.norm(self.h['exit'][:3]),50000,places=7)
        self.assertAlmostEqual(np.linalg.norm(self.h['peri_state'][:3]),3000,places=7)

    def test_independent_numerical_replay(self):
        mu=7179.2834;h=self.h
        sol=solve_ivp(lambda t,y:np.r_[y[3:],-mu*y[:3]/np.linalg.norm(y[:3])**3],
            (-h['dt'],h['dt']),h['entry'],method='DOP853',rtol=1e-12,atol=1e-10)
        self.assertLess(np.linalg.norm(sol.y[:3,-1]-h['exit'][:3]),1e-5)
        self.assertLess(np.linalg.norm(sol.y[3:,-1]-h['exit'][3:]),1e-8)

    def test_equal_vinf(self):self.assertEqual(self.h['incoming_vinf_kms'],self.h['outgoing_vinf_kms'])


class FiniteEncounterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture=circular_moon_fixture();start,y,apo,at_apo,enc,moon,fn=cls.fixture
        options=s.normalize_options(dict(correction_cap_mps=150,capture_burn_cap_mps=4000),'Jupiter')
        outcomes=[]
        for angle in (0.,math.pi,math.pi/2,3*math.pi/2):
            try:outcomes.append(s.finite_encounter('Jupiter',apo,at_apo,enc,moon,fn,options,angle))
            except (ValueError,RuntimeError):pass
        if not outcomes:raise AssertionError('Exact synthetic moon geometry found no safe finite assist')
        cls.trial=min(outcomes,key=lambda t:t['encounter']['after_orbit']['apoapsis_km'])

    def test_finite_shoot_continuity(self):
        t=self.trial;e=t['encounter'];self.assertLess(e['entry_position_residual_km'],.01)
        self.assertLess(e['entry_velocity_residual_mps'],.01)
        entry=t['arcs'][0]['state'](t['arcs'][0]['end']);patched=t['arcs'][1]['state'](t['arcs'][1]['start'])
        delta=sum((np.array(b['delta_v_kms']) for b in t['burns'] if b['kind']=='moon_patch_join'),np.zeros(3))
        np.testing.assert_allclose(patched[3:]-entry[3:],delta,atol=1e-7)

    def test_actual_shrink_and_burn_cap(self):
        e=self.trial['encounter'];self.assertLess(e['after_orbit']['apoapsis_km'],e['before_orbit']['apoapsis_km'])
        self.assertLessEqual(self.trial['correction_mps'],150);self.assertTrue(e['unpowered']);self.assertEqual(e['moon_burn_mps'],0)

    def test_no_zero_radius_flyby(self):
        e=self.trial['encounter'];self.assertGreater(e['periapsis_radius_km'],2410.3);self.assertEqual(e['altitude_km'],200.)

    def test_output_join_counted_and_rows_monotonic(self):
        start,y,apo,at_apo,enc,moon,fn=self.fixture;t=self.trial
        opts=s.normalize_options(dict(duration_days=120),'Jupiter');arcs=[s.coast_arc(start,apo,y,BODIES['Jupiter'][1])]+t['arcs']
        arcs.append(s.coast_arc(t['end_jd'],start+120,t['end_state'],BODIES['Jupiter'][1]))
        tour=dict(arcs=arcs,burns=t['burns'],encounters=[t['encounter']],correction_mps=t['correction_mps'])
        cap=dict(magnitude_mps=1200.,kind='planet_capture',body='Jupiter',julian_date_tdb=start,date='fixture',
            position_km=y[:3].tolist(),delta_v_kms=[0.,-1.2,0.])
        with tempfile.TemporaryDirectory() as folder:
            report=s.write_solution(folder,'Jupiter',start,y,cap,tour,[moon],fn,opts,complete=False)
            self.assertTrue(report['numerical_validation_passed']);self.assertEqual(report['moon_assists'],1)
            rows=np.loadtxt(Path(folder)/'trajectory.xyzv');self.assertTrue((np.diff(rows[:,0])>0).all())
            self.assertTrue((Path(folder)/'preview.json').is_file())


if __name__=='__main__':unittest.main()
