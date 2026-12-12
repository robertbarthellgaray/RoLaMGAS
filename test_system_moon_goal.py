import math,unittest,tempfile,json
from pathlib import Path
from unittest.mock import patch
import numpy as np
from scipy.integrate import solve_ivp
from ephemeris import BODIES,DAY
import system_ops as s
from system_ops_moon_goal import insertion_estimate,jupiter_penalty,raise_candidates


class MoonGoalTests(unittest.TestCase):
    def test_automatic_prefers_verified_flyby_without_trying_orbit_shaping(self):
        from system_ops_beam import search
        start,y,*_,moon,states=self.fixture()
        o=s.normalize_options(dict(planner_mode='automatic',automatic_goal='encounters',duration_days=100),'Jupiter')
        o.update(max_encounters=1);s.set_reference('Jupiter',start,o)
        trial=dict(end_jd=start+1,end_state=y,prefix=[],arcs=[s.coast_arc(start,start+1,y,BODIES['Jupiter'][1])],burns=[],correction_mps=20,
            encounter=dict(body='Europa',date='fixture',julian_date_tdb=start+.5))
        with patch('system_ops._search_tour',return_value=([trial],dict(center_screened=1,finite_shots=1))),patch('system_ops_moon_goal.raise_candidates',side_effect=AssertionError('Automatic must search connected flybys first')):
            result=search('Jupiter',start,y,[moon],states,o,lambda *a,**k:None,lambda:False,None,[],None)
        self.assertEqual(result['encounters'][0]['body'],'Europa');self.assertFalse(result['burns'])
    def test_automatic_fallback_raise_is_small_even_with_large_targeting_cap(self):
        start,y,*_,moon,states=self.fixture()
        o=s.normalize_options(dict(planner_mode='automatic',automatic_goal='moon_capture',priority_moon_id='504',duration_days=400),'Jupiter')
        o['max_total_correction_mps']=200.;s.set_reference('Jupiter',start,o,states)
        trials=raise_candidates('Jupiter',start,y,start+400,[moon],states,o,[],lambda:False)
        self.assertTrue(trials);self.assertTrue(all(t['correction_mps']<=10.000001 for t in trials))
    def test_trial_pool_keeps_inner_moon_despite_many_better_local_outer_scores(self):
        from system_ops_moon_goal import diverse_choices
        choices=[dict(score=i,encounter=dict(body='Callisto')) for i in range(20)]
        inner=dict(score=30,encounter=dict(body='Europa'));choices.append(inner)
        result=diverse_choices(choices,8)
        self.assertIn(inner,result);self.assertEqual(len(result),8)
        self.assertEqual([t['score'] for t in result],sorted(t['score'] for t in result))
    def fixture(self):
        from test_system_ops import circular_moon_fixture
        return circular_moon_fixture()

    def test_new_defaults_and_saved_explicit_choices(self):
        default=s.normalize_options({},'Jupiter')
        self.assertTrue(default['retarget_arrival_plane'])
        self.assertTrue(default['prefer_outer_jovian_moons'])
        self.assertTrue(default['allow_periapsis_raise'])
        old=s.normalize_options(dict(retarget_arrival_plane=False,allow_periapsis_raise=False,prefer_outer_jovian_moons=False),'Jupiter')
        self.assertFalse(old['retarget_arrival_plane']);self.assertFalse(old['allow_periapsis_raise'])
        with self.assertRaisesRegex(ValueError,'priority'):s.normalize_options(dict(tour_objective='moon_capture'),'Jupiter')

    def test_matching_radius_but_wrong_plane_is_expensive(self):
        *_,moon,states=self.fixture();mu=BODIES['Jupiter'][1]
        y=states('Callisto',2464668.5);reverse=np.r_[y[:3],-y[3:]]
        aligned=insertion_estimate('Jupiter',y,y,moon,25)
        retro=insertion_estimate('Jupiter',reverse,y,moon,25)
        self.assertLess(aligned['relative_speed_lower_bound_kms'],1e-6)
        self.assertAlmostEqual(retro['relative_speed_lower_bound_kms'],2*np.linalg.norm(y[3:]),places=7)
        self.assertGreater(retro['match_score'],aligned['match_score']+1)
        self.assertGreater(retro['circular_insertion_lower_bound_mps'],aligned['circular_insertion_lower_bound_mps'])
        self.assertFalse(aligned['insertion_executed'])

    def test_distant_non_crossing_orbit_cannot_look_like_rendezvous(self):
        *_,moon,states=self.fixture();y=states('Callisto',2464668.5);mu=BODIES['Jupiter'][1]
        outer=y.copy();outer[:3]*=5;outer[3:]/=math.sqrt(5)
        a=insertion_estimate('Jupiter',outer,y,moon,25);b=insertion_estimate('Jupiter',y,y,moon,25)
        self.assertFalse(a['orbit_crosses_target_radius']);self.assertGreater(a['insertion_score'],b['insertion_score'])

    def test_outer_jovian_preference_is_destination_specific_and_optional(self):
        self.assertGreater(jupiter_penalty('Jupiter','Io',{}),jupiter_penalty('Jupiter','Callisto',{}))
        self.assertEqual(jupiter_penalty('Saturn','Io',{}),0)
        self.assertEqual(jupiter_penalty('Jupiter','Io',dict(prefer_outer_jovian_moons=False)),0)

    def test_paid_raise_keeps_apoapsis_and_independent_coast_matches(self):
        start,y,apo,_,_,moon,states=self.fixture();mu=BODIES['Jupiter'][1]
        o=s.normalize_options(dict(priority_moon_id='504',tour_objective='match_moon',duration_days=400,correction_cap_mps=50,max_total_correction_mps=40),'Jupiter')
        s.set_reference('Jupiter',start,o)
        trials=raise_candidates('Jupiter',start,y,start+400,[moon],states,o,[],lambda:False)
        self.assertTrue(trials);before=s.orbit_elements(y,mu)
        for trial in trials:
            self.assertAlmostEqual(trial['date'],apo,places=6)
            self.assertLessEqual(trial['correction_mps'],40+1e-7)
            after=s.orbit_elements(trial['state'],mu)
            self.assertGreater(after['periapsis_km'],before['periapsis_km'])
            self.assertAlmostEqual(after['apoapsis_km']/before['apoapsis_km'],1.,places=8)
            burn=trial['burn'];dv=np.array(burn['delta_v_kms'])
            self.assertAlmostEqual(np.linalg.norm(dv)*1000,burn['magnitude_mps'],places=9)
            incoming=np.array(burn['incoming_state_km_kms']);np.testing.assert_allclose(trial['state'][3:]-incoming[3:],dv,atol=1e-12)
        trial=trials[-1];post=s.coast_arc(trial['date'],trial['date']+1,trial['state'],mu)
        estimate_before=insertion_estimate('Jupiter',y,states('Callisto',start),moon,25)
        estimate_after=insertion_estimate('Jupiter',trial['state'],states('Callisto',trial['date']),moon,25)
        self.assertLess(estimate_after['match_score'],estimate_before['match_score'])
        def rhs(t,y):return np.r_[y[3:],-mu*y[:3]/np.linalg.norm(y[:3])**3]
        replay=solve_ivp(rhs,[0,DAY],trial['state'],rtol=1e-11,atol=1e-10).y[:,-1]
        self.assertLess(np.linalg.norm(post['state'](trial['date']+1)[:3]-replay[:3]),.01)
        with patch('system_ops.close_approaches',return_value=[dict(altitude_km=-1)]):
            self.assertEqual(raise_candidates('Jupiter',start,y,start+400,[moon],states,o,[moon],lambda:False),[])
        o['max_apoapsis_km']=1e6
        self.assertEqual(raise_candidates('Jupiter',start,y,start+400,[moon],states,o,[],lambda:False),[])

    def test_beam_retains_burn_without_inventing_encounters_or_losing_budget(self):
        from system_ops_beam import search
        start,y,*_,moon,states=self.fixture()
        o=s.normalize_options(dict(priority_moon_id='504',tour_objective='match_moon',duration_days=400,max_encounters=1,correction_cap_mps=50,max_total_correction_mps=40),'Jupiter');s.set_reference('Jupiter',start,o)
        with patch('system_ops._search_tour',return_value=([],dict(center_screened=0,finite_shots=0))):
            result=search('Jupiter',start,y,[moon],states,o,lambda *a,**k:None,lambda:False,None,[],None)
        self.assertEqual(len(result['burns']),1);self.assertEqual(result['encounters'],[])
        self.assertAlmostEqual(result['correction_mps'],result['burns'][0]['magnitude_mps'])
        self.assertEqual(result['arcs'][0]['start'],start)
        before,after=result['arcs'][:2];t=after['start']
        np.testing.assert_allclose(before['state'](t)[:3],after['state'](t)[:3],atol=1e-6)
        np.testing.assert_allclose(after['state'](t)[3:]-before['state'](t)[3:],result['burns'][0]['delta_v_kms'],atol=1e-9)

    def test_equal_orbit_jovian_branches_prefer_outer_moon(self):
        from system_ops_beam import search
        start,y,*_,moon,states=self.fixture()
        o=s.normalize_options(dict(duration_days=100,max_encounters=1,allow_periapsis_raise=False),'Jupiter');s.set_reference('Jupiter',start,o)
        def trial(name):
            return dict(end_jd=start+1,end_state=y,prefix=[],arcs=[s.coast_arc(start,start+1,y,BODIES['Jupiter'][1])],burns=[],correction_mps=0,
                encounter=dict(body=name,date='fixture',julian_date_tdb=start+.5))
        with patch('system_ops._search_tour',return_value=([trial('Io'),trial('Callisto')],dict(center_screened=0,finite_shots=0))):
            result=search('Jupiter',start,y,[moon],states,o,lambda *a,**k:None,lambda:False,None,[],None)
        self.assertEqual(result['encounters'][0]['body'],'Callisto')


if __name__=='__main__':unittest.main()
