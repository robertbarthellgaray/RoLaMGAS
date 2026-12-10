"""Finite lunar stages replay offline, including their moving-frame joins."""
import copy,json,math,unittest
from pathlib import Path
import numpy as np
from lunar_departure import EARTH_MU,EARTH_RADIUS,perigee_time,audit_departure,DepartureProblem
from moon_flyby_bridge import propagate


class LunarDepartureTests(unittest.TestCase):
    def test_parking_recovery_for_bound_parabolic_and_escaping_launches(self):
        radius=EARTH_RADIUS+200.
        for c3 in [-1.,0.,8.]:
            initial=np.array([radius,0.,0.,0.,math.sqrt(c3+2*EARTH_MU/radius),0.])
            state=propagate(initial,100000.,EARTH_MU)
            rp,elapsed,energy=perigee_time(state)
            self.assertAlmostEqual(rp,radius,places=5)
            self.assertAlmostEqual(elapsed,100000.,places=3)
            self.assertAlmostEqual(energy,c3,places=9)

    def test_inward_state_cannot_be_used_as_parking_departure(self):
        with self.assertRaises(ValueError):perigee_time([20000.,0.,0.,-3.,2.,0.])

    def test_stop_interrupts_the_optimizer_between_evaluations(self):
        model=DepartureProblem(dict(bodies=['Earth','Venus'],branches=[(0,True)],dates_jd_tdb=[2460000.,2460100.]),
            None,None,cancel=lambda:True)
        with self.assertRaises(InterruptedError):model.residual(np.zeros(6))

    def fixture(self):
        data=json.loads((Path(__file__).parent/'test_fixtures/lunar_departure_2037.json').read_text(encoding='utf-8'))
        def lookup(kind,t):
            for date,state in data['states'][kind].items():
                if abs(float(date)-t)<1e-8:return np.asarray(state)
            raise AssertionError('Unexpected reference epoch')
        return data['result'],lambda t:lookup('earth',t),lambda t:lookup('moon',t),lambda body,t:lookup('targets',t)

    def test_independent_replay_and_moon_energy_gain(self):
        q,earth,moon,solar=self.fixture();audit=audit_departure(q,earth,moon,solar)
        self.assertTrue(audit['passed'])
        self.assertLess(max(a['position_error_km'] for a in audit['arcs']),.01)
        p=q['patch'];self.assertGreater(p['escape_c3_km2_s2'],p['launch_c3_km2_s2'])
        self.assertAlmostEqual(audit['moon_periapsis_altitude_km'],100.,places=6)
        self.assertLess(audit['frame_join_state_error'],1e-7)

    def test_hidden_moon_boundary_impulse_fails_audit(self):
        q,earth,moon,solar=self.fixture();q=copy.deepcopy(q)
        q['patch']['moon']['exit'][3]+=.001
        self.assertFalse(audit_departure(q,earth,moon,solar)['passed'])

    def test_wrong_solar_arrival_fails_independent_replay(self):
        q,earth,moon,solar=self.fixture()
        def displaced(body,t):
            y=solar(body,t).copy();y[0]+=10.;return y
        self.assertFalse(audit_departure(q,earth,moon,displaced)['passed'])


if __name__=='__main__':unittest.main()
