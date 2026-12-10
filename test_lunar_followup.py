"""Regression checks for coupled returns, portable controls and circularization."""
import json,unittest
from pathlib import Path
import numpy as np
from candidate_status import red_reason
from mission_search import load_database,resolve_route,normalize
from system_ops_resonance import moon_orbit_distance


class LunarFollowupTests(unittest.TestCase):
    def test_moe_is_a_coupled_return_not_an_early_departure(self):
        for s in ['EMoEJ','EMoEVEEJ','EMoEVVJ','EMoEVVEJ']:
            self.assertEqual(resolve_route(s,load_database())['lunar_mode'],'paired_return')
        self.assertEqual(resolve_route('EMoVEEJ',load_database())['lunar_mode'],'early_departure')
        self.assertIn('Legacy',red_reason(dict(sequence='EMoEVEEJ',lunar_departure={})))
        paired=dict(sequence='EMoEVEEJ',lunar_departure=dict(model_kind='lunar_earth_pair',patch=dict(pair_gap_hours=2*365.25*24)))
        self.assertIn('time limit',red_reason(paired))
        paired['lunar_departure']['patch']['pair_gap_hours']=24+41/60
        self.assertIsNone(red_reason(paired))

    def test_moon_radius_goal_raises_periapsis_and_does_not_shrink_below_moon(self):
        target=dict(periapsis_km=900000.,apoapsis_km=1100000.)
        circular=dict(periapsis_km=1000000.,apoapsis_km=1000000.)
        self.assertEqual(moon_orbit_distance(circular,target),0.)
        raised=dict(periapsis_km=400000.,apoapsis_km=2000000.)
        lowered=dict(periapsis_km=100000.,apoapsis_km=1000000.)
        self.assertLess(moon_orbit_distance(raised,target),moon_orbit_distance(lowered,target))
        self.assertGreater(moon_orbit_distance(dict(periapsis_km=500000.,apoapsis_km=500000.),target),0.)

    def test_solar_dsm_has_a_real_velocity_impulse_and_reaches_target(self):
        from lunar_dsm import leg
        from dynamics import kepler
        from ephemeris import MU_SUN,AU,DAY
        r=np.array([AU,0.,0.]);v=np.array([0.,np.sqrt(MU_SUN/AU),0.])
        start=2460000.5;end=start+120.;target=np.r_[kepler(r,v,(end-start)*DAY)[0],np.zeros(3)]
        coast,burn=leg(start,np.r_[r,v],end,target,[0,True],'Venus',0,np.array([.5,.02,-.01,0.]))
        a,b=coast['pieces'];point,before=kepler(np.asarray(a['r']),np.asarray(a['v']),(a['end_jd']-a['start_jd'])*DAY)
        self.assertLess(np.linalg.norm(point-b['r']),1e-5)
        np.testing.assert_allclose(np.asarray(b['v'])-before,burn['delta_v_kms'],atol=1e-10)
        self.assertGreater(burn['magnitude_kms'],.001)
        reached,_=kepler(np.asarray(b['r']),np.asarray(b['v']),(b['end_jd']-b['start_jd'])*DAY)
        self.assertLess(np.linalg.norm(reached-target[:3]),.01)
        self.assertEqual(resolve_route('EModvVEEJ',load_database())['dsm_legs'],[0])
        self.assertEqual(resolve_route('EdvMoEVEEJ',load_database())['dsm_legs'],[0])
        self.assertEqual(resolve_route('EdvMoEVEEJ',load_database())['lunar_mode'],'paired_return')
        self.assertEqual(resolve_route('EMoEdvVEEJ',load_database())['dsm_legs'],[1])

    def test_actual_lunar_controls_round_trip_without_search(self):
        from trajectory_transfer import checked_record,materialize
        from ephemeris import Ephemerides
        case=Path('docs/data/cases/5b065899731b.json')
        if not case.exists() or not Path('cache/system_relative/399').exists():self.skipTest('Local JPL replay cache unavailable')
        d=json.loads(case.read_text(encoding='utf-8'));r=d['desktop_record'];r['lunar_solution']['private_path']='must not survive'
        r=checked_record(r);self.assertNotIn('private_path',r['lunar_solution'])
        c=normalize(dict(target=d['target'],sequences=[d['sequence']],launch_start=d['launch_date'],launch_end=d['launch_date']+'T23:59:59',max_c3=30,max_years=30,cache=str(Path('cache').resolve())))
        ep=Ephemerides(c['cache'],list(dict.fromkeys(b for b in d['bodies'] if b!='Moon')),d['start']-2,d['end']+2,1.)
        q=materialize(r,c,resolve_route(d['sequence'],load_database()),ep)
        self.assertTrue(q['lunar_departure']['numerical_audit']['passed'])
        self.assertLess(max(abs(a-b) for a,b in zip(q['dates_jd_tdb'],r['dates_jd_tdb'])),1e-7)
        self.assertEqual(q['bodies'][1],'Moon')


if __name__=='__main__':unittest.main()
