"""Reference direction, physical weak-moon handling, resonances and branch retention."""
import bootstrap  # noqa: F401
import math,unittest,tempfile,json,hashlib
from pathlib import Path
from unittest.mock import patch
import numpy as np
from ephemeris import BODIES,DAY
from arrival_geometry import planet_pole,unit
from arrival_plane_objective import regular_pole,system_reference,candidate_inclination
import system_ops as s


class ReferenceTests(unittest.TestCase):
    def test_uranus_follows_regular_satellites_not_iau_north(self):
        np.testing.assert_allclose(regular_pole('Uranus',2469639.5),-planet_pole('Uranus',2469639.5))
        date=2469639.5;y=np.array([-4806.828538531371,29564.251002842182,-19164.862197315844,-8.979563102994922,8.105686660876518,14.756264473384553])
        opts=s.normalize_options(dict(capture_periapsis_altitude_km=10000.,capture_burn_cap_mps=1100.,capture_apoapsis_km=6e6),'Uranus')
        after,burn=s.capture_state(y,'Uranus',date,opts);pole=regular_pole('Uranus',date)
        before=s.orbit_elements(y,BODIES['Uranus'][1],pole)['inclination_deg'];result=s.orbit_elements(after,BODIES['Uranus'][1],pole)['inclination_deg']
        self.assertAlmostEqual(before,60.87582526147517,places=6);self.assertLess(result,before)
        self.assertLessEqual(burn['magnitude_mps'],1100.+1e-6);np.testing.assert_array_equal(y[:3],after[:3])
    def test_triton_reference_uses_its_retrograde_angular_momentum(self):
        state=np.array([354759.,0,0,0,-3.8,1.2])
        ref=system_reference('Neptune',2460000.,dict(reference_plane='target_moon',reference_moon_id='801',moon_ids=['801']),lambda name,date:state)
        np.testing.assert_allclose(ref['pole_vector'],unit(np.cross(state[:3],state[3:])))
        self.assertEqual(ref['name'],'Triton orbital plane')
    def test_objective_uses_target_equator_and_asymptote_bound(self):
        date=2460000.;pole=regular_pole('Uranus',date);equator=unit(np.cross(pole,[1,0,0]))
        q=dict(bodies=['Earth','Uranus'],dates_jd_tdb=[date-1000,date],events=[{},dict(planet_state_km_kms=[1,0,0,0,0,0])],arrival_vinf_vector_kms=(6*equator).tolist())
        self.assertAlmostEqual(candidate_inclination(q),0.,places=8)
        q['arrival_vinf_vector_kms']=(6*(equator*math.cos(math.radians(30))+pole*.5)).tolist()
        self.assertAlmostEqual(candidate_inclination(q),30.,places=8)


class SmallMoonsTests(unittest.TestCase):
    def test_small_moons_have_explicit_physics_and_separate_group(self):
        moons={m['name']:m for m in s.usable_moons('Uranus')}
        self.assertEqual(moons['Puck']['radius_km'],81.)
        self.assertEqual(moons['Puck']['gm'],0.);self.assertTrue(moons['Puck']['observation_only']);self.assertEqual(moons['Puck']['group'],'small')
        self.assertNotIn('715',s.normalize_options({},'Uranus')['moon_ids'])
        self.assertIn('Proteus',{m['name'] for m in s.usable_moons('Neptune')})
    def test_unknown_mass_pass_has_no_fabricated_gravity_assist(self):
        from test_system_ops import circular_moon_fixture
        from system_ops_observation import encounter
        start,initial,apo,state,date,moon,moon_state=circular_moon_fixture();moon=dict(moon,gm=0.,radius_km=83.)
        options=s.normalize_options(dict(reference_plane='regular_moons',compute_backend='cpu'),'Jupiter');s.set_reference('Jupiter',start,options,moon_state)
        trial=encounter('Jupiter',apo,state,date,moon,moon_state,options)
        self.assertFalse(trial['encounter']['gravity_assist']);self.assertEqual(trial['encounter']['kind'],'moon_observation')
        self.assertGreaterEqual(trial['encounter']['altitude_km'],200.-.001)
        np.testing.assert_allclose(trial['arcs'][0]['state'](apo)[3:]-state[3:],trial['burns'][0]['delta_v_kms'],atol=1e-10)


class TourSearchTests(unittest.TestCase):
    def test_circularization_accepts_periapsis_raise_without_apoapsis_drop(self):
        from system_ops_resonance import useful
        before=dict(apoapsis_km=6e6,periapsis_km=50000.,eccentricity=.98)
        after=dict(apoapsis_km=6e6,periapsis_km=150000.,eccentricity=.95)
        self.assertTrue(useful(before,after,'circularize'));self.assertFalse(useful(before,after,'shrink_apoapsis'))
    def test_resonant_return_epochs_follow_real_moon_period(self):
        from test_system_ops import circular_moon_fixture
        from system_ops_resonance import moon_period,return_dates
        start,state,apo,_,date,moon,moon_state=circular_moon_fixture();period=moon_period('Jupiter',moon_state,moon['name'],date)
        dates=return_dates('Jupiter',moon,date+.01,date+3.5*period,moon_state,dict(body=moon['name'],julian_date_tdb=date))
        self.assertTrue(any(abs(t-(date+period))<1e-8 for t in dates));self.assertTrue(any(abs(t-(date+3*period))<1e-8 for t in dates))
    def test_beam_avoids_a_locally_good_dead_end(self):
        from system_ops_beam import search
        start=2460000.;mu=BODIES['Jupiter'][1];initial=np.array([1e6,0,0,0,math.sqrt(mu/1e6),0])
        options=s.normalize_options(dict(duration_days=10,max_encounters=2,beam_width=2,compute_backend='cpu'),'Jupiter');s.set_reference('Jupiter',start,options)
        base=s.coast_arc(start,start+10,initial,mu)
        def trial(at,to,body):return dict(prefix=[],arcs=[s.coast_arc(at,to,base['state'](at),mu)],burns=[],encounter=dict(body=body,julian_date_tdb=to,date='fixture'),end_jd=to,end_state=base['state'](to),correction_mps=0.)
        def expand(parent,at,state,*args,on_choice=None):
            if at==start:out=[trial(start,start+1,'Dead end'),trial(start,start+2,'Return chain')]
            elif abs(at-(start+2))<1e-8:out=[trial(at,start+3,'Second encounter')]
            else:out=[]
            return out,dict(center_screened=1,finite_shots=1)
        with patch('system_ops._search_tour',side_effect=expand):
            tour=search('Jupiter',start,initial,[],None,options,lambda *a,**kw:None,lambda:False,None,[],None)
        self.assertEqual([e['body'] for e in tour['encounters']],['Return chain','Second encounter'])
        self.assertEqual(tour['arcs'][-1]['end'],start+10)
    def test_gpu_coast_batch_agrees_with_cpu_over_many_revolutions(self):
        from system_ops_batch import CoastBatch,cpu_coasts
        mu=BODIES['Uranus'][1];state=np.array([60000.,0,0,0,math.sqrt(mu*(2/60000.-2/6060000.)),0]);days=np.linspace(.1,999.,256)
        batch=CoastBatch('gpu')
        try:
            actual=batch.states(state,days,mu);truth=cpu_coasts(state,days,mu)
            self.assertLess(np.max(np.linalg.norm(actual[:,:3]-truth[:,:3],axis=1)),.01)
        finally:batch.close()


if __name__=='__main__':unittest.main()
