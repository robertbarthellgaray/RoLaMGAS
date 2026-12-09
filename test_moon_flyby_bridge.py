"""Offline JPL CALYPSO replay: a moving moon assist with a physical onward arc."""
from pathlib import Path
import json,unittest
import numpy as np
from moon_flyby_bridge import BridgeSystem,encounter_patch,bridge_trial,propagate
from ephemeris import DAY,BODIES

ROOT=Path(__file__).resolve().parent
def curve(rows):
    def state(t):return np.array(next(r['state'] for r in rows if abs(r['t']-t)<1e-7))
    return state

class MoonFlybyBridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data=json.loads((ROOT/'test_fixtures/calypso_moon_bridge.json').read_text(encoding='utf-8'))
        cls.system=BridgeSystem(BODIES['Uranus'][1],BODIES['Uranus'][2],83.5,578.9)

    def test_saved_calypso_is_continuous_and_charges_its_correction(self):
        d=self.data;r=d['result'];q=bridge_trial(np.array(r['controls']),d['segment'],d['nominal_encounter'],d['nominal_arrival'],450.,curve(d['parent_states']),curve(d['moon_states']),curve(d['target_states']),self.system)
        self.assertLess(np.linalg.norm(q['boundary_velocity_residual_kms'])*1000,1e-4)
        self.assertAlmostEqual(q['correction_kms']*1000,39.191713425,places=4)
        self.assertGreater(np.linalg.norm(q['burn_vector_kms']),.03)

    def test_actual_moon_periapsis_tangency_speed_and_boundary_translations(self):
        d=self.data;r=d['result'];z=r['controls'];patch=encounter_patch(r['patch']['epoch'],z[1:4],z[4],450.,curve(d['parent_states']),curve(d['moon_states']),self.system)
        peri=patch['peri_state'];self.assertAlmostEqual(np.linalg.norm(peri[:3])-self.system.moon_radius_km,450.,places=8)
        self.assertAlmostEqual(float(peri[:3]@peri[3:]),0.,places=8)
        energy=lambda y:float(y[3:]@y[3:]/2-self.system.moon_mu/np.linalg.norm(y[:3]))
        for key in ('inbound','outbound'):
            b=patch[key];self.assertAlmostEqual(energy(b['moon_local_state']),z[4]**2/2,places=8)
            np.testing.assert_allclose(b['heliocentric_state'],r['patch'][key]['heliocentric_state'],atol=1e-4,rtol=1e-13)

    def test_collision_and_non_escaping_inputs_do_not_become_assists(self):
        from moon_flyby_bridge import crossing_time
        with self.assertRaisesRegex(ValueError,'escaping'):
            crossing_time(np.array([200000.,0.,0.,0.,.1,0.]),1e6,self.system.parent_mu,1)
        d=self.data;r=d['result'];z=r['controls']
        with self.assertRaisesRegex(ValueError,'above the surface'):
            encounter_patch(r['patch']['epoch'],z[1:4],z[4],-1.,curve(d['parent_states']),curve(d['moon_states']),self.system)

if __name__=='__main__':unittest.main()
