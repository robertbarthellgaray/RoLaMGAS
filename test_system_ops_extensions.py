import math,tempfile,unittest
from unittest.mock import patch
from pathlib import Path
import numpy as np
from ephemeris import BODIES
from arrival_geometry import planet_pole,unit
import system_ops as s


class ExtendedEncounterTests(unittest.TestCase):
    def test_no_fixed_eight_encounter_ceiling(self):
        for count in [9,24,1000]:self.assertEqual(s.normalize_options({'max_encounters':count},'Neptune')['max_encounters'],count)

    def test_blank_limit_and_invalid_inputs(self):
        for count in [None,'']:
            self.assertIsNone(s.normalize_options({'max_encounters':count},'Neptune')['max_encounters'])
        for count in [True,-1,float('nan'),float('inf'),1.5]:
            with self.subTest(count=count),self.assertRaises(ValueError):s.normalize_options({'max_encounters':count},'Neptune')
        with self.assertRaises(ValueError):s.normalize_options({'max_encounters':None,'moon_ids':[]},'Neptune')

    def test_unlimited_search_still_stops_without_feasible_assists(self):
        mu=BODIES['Neptune'][1];date=2460000.;rp=200000.;ra=7000000.
        initial=np.array([rp,0,0,0,math.sqrt(mu*(2/rp-2/(rp+ra))),0])
        moon=s.usable_moons('Neptune')[0]
        with patch.object(s,'_coast_targets',return_value=[]):
            tour=s.search_tour('Neptune',date,initial,[moon],lambda *_:np.array([354759.,0,0,0,4.4,0]),s.normalize_options({'max_encounters':None,'duration_days':1},'Neptune'))
        self.assertEqual(tour['encounters'],[]);self.assertAlmostEqual(tour['arcs'][-1]['end'],date+1)


class IncomingConditionsTests(unittest.TestCase):
    def state(self):
        parent='Neptune';date=2460000.;mu=BODIES[parent][1];rp=BODIES[parent][2]+10000.
        pole=planet_pole(parent,date);radial=unit(np.cross(pole,[1.,0,0]));tangent=np.cross(pole,radial)
        speed=math.sqrt(6.**2+2*mu/rp)
        return parent,date,mu,rp,np.r_[rp*radial,speed*tangent]

    def test_vinf_is_not_capture_burn_floor(self):
        parent,date,mu,rp,state=self.state();c=s.arrival_conditions(state,parent,date,7000000.)
        expected=(math.sqrt(6.**2+2*mu/rp)-math.sqrt(2*mu/rp))*1000
        self.assertAlmostEqual(c['vinf_kms'],6.,places=10);self.assertAlmostEqual(c['escape_capture_threshold_mps'],expected,places=8)
        self.assertLess(c['escape_capture_threshold_mps'],1000.);self.assertLess(c['escape_capture_threshold_mps'],c['vinf_kms']*1000)
        self.assertGreater(c['selected_apoapsis_minimum_capture_mps'],c['escape_capture_threshold_mps'])

    def test_incoming_inclination_uses_planet_equator(self):
        parent,date,mu,rp,state=self.state();c=s.arrival_conditions(state,parent,date)
        self.assertAlmostEqual(c['inclination_deg'],0.,places=5)
        self.assertFalse(c['estimated'])

    def test_selected_orbit_minimum_matches_actual_capture_vector(self):
        parent,date,mu,rp,state=self.state();opts=s.normalize_options({'capture_periapsis_altitude_km':10000.,'capture_apoapsis_km':7000000.,'prefer_low_inclination':False},parent)
        _,burn=s.capture_state(state,parent,date,opts);c=s.arrival_conditions(state,parent,date,7000000.)
        self.assertAlmostEqual(c['selected_apoapsis_minimum_capture_mps'],burn['magnitude_mps'],places=8)

    def test_describe_prefers_validated_finite_state(self):
        parent,date,mu,rp,state=self.state();q={'bodies':['Earth',parent],'dates_jd_tdb':[date-1000,date],'arrival_vinf_kms':9.}
        config={'_system_ops_finite_arrival':{'body':parent,'position_km':state[:3].tolist(),'velocity_kms':state[3:].tolist(),'epoch_jd_tdb':date}}
        with tempfile.TemporaryDirectory() as folder:info=s.describe(q,config,Path(folder))
        self.assertAlmostEqual(info['arrival']['vinf_kms'],6.,places=9)
        self.assertFalse(info['arrival']['estimated']);self.assertIn('Validated',info['arrival']['source'])
