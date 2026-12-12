import tempfile,time,json,unittest,threading
from pathlib import Path
from unittest.mock import patch
import numpy as np
from ephemeris import atomic_json,DAY
from system_scene import SystemScenes,tracks,preview_range
from system_tour_index import TourIndex


def moon_state(name,date):
    angle=(date-2460000)*2*np.pi/8
    return np.array([4e5*np.cos(angle),4e5*np.sin(angle),0,-4e5*2*np.pi/8/DAY*np.sin(angle),4e5*2*np.pi/8/DAY*np.cos(angle),0])
moon_state.batch=lambda name,dates:np.array([moon_state(name,t) for t in dates])
moon_state.sun_state=lambda date:np.array([1e9,0,0,0,0,0])


class SceneTests(unittest.TestCase):
    def test_preview_handles_long_saved_tours_and_single_state_checkpoints(self):
        start=2460000.
        self.assertEqual(preview_range(start,start+5000),(start,start+5000))
        self.assertEqual(preview_range(start,start),(start,start+20))
        self.assertEqual(preview_range(start,start+.01),(start,start+.01))
        for end in (start-1,float('inf'),float('nan'),start+36526):
            with self.assertRaises(ValueError):preview_range(start,end)
    def test_long_scene_request_runs_in_background(self):
        with tempfile.TemporaryDirectory() as tmp:
            scenes=SystemScenes(tmp,tmp);result=scenes.start('Jupiter',2460000.,2465000.,display_moon_ids=[])
            for _ in range(100):
                ready=scenes.status(result['key'])
                if ready['state']!='running':break
                time.sleep(.01)
            self.assertEqual(ready['state'],'finished');self.assertEqual(ready['preview']['end_jd_tdb'],2465000.)
    def setUp(self):
        lighting=patch('system_ops_ephemerides.illumination',return_value=(moon_state.sun_state,{}));lighting.start();self.addCleanup(lighting.stop)
    def test_background_preview_has_major_moons_without_any_tour(self):
        with tempfile.TemporaryDirectory() as tmp,patch('system_ops_ephemerides.load',return_value=(moon_state,{})):
            scenes=SystemScenes(Path(tmp)/'scenes',Path(tmp)/'cache');result=scenes.start('Uranus',2460000.)
            for _ in range(100):
                ready=scenes.status(result['key'])
                if ready['state']!='running':break
                time.sleep(.01)
            self.assertEqual(ready['state'],'finished');p=ready['preview']
            self.assertTrue(p['scene_only']);self.assertEqual(p['paths'],[])
            self.assertEqual({m['name'] for m in p['moon_tracks']},{'Ariel','Umbriel','Titania','Oberon','Miranda'})
            self.assertGreater(len(p['sunlight']),1)
            with patch('system_ops_ephemerides.load',side_effect=AssertionError('cached scene downloaded again')):
                self.assertEqual(scenes.start('Uranus',2460000.)['state'],'finished')
    def test_tracks_use_jpl_six_states_at_dated_epochs(self):
        p=tracks('Uranus',[dict(name='Titania',id='703',radius_km=789)],moon_state,2460000.,2460010.)
        m=p['moon_tracks'][0]
        np.testing.assert_array_equal(m['states_km_kms'][10],moon_state('Titania',m['dates_jd_tdb'][10]))
    def test_scene_key_cannot_escape_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):SystemScenes(tmp,tmp).status('../outside')
    def test_moon_spacing_is_slower_for_titania_but_finer_for_miranda(self):
        from system_ops_ephemerides import sampling_step
        class Ep:
            def __init__(self,r):self.r=r
            def state(self,*args):return np.array([self.r,0,0,0,np.sqrt(5793950.6103/self.r),0])
        with patch('system_ops_ephemerides.Ephemerides',return_value=Ep(436000.)):
            titania=sampling_step('unused','Uranus',dict(name='Titania'),2460000,None,lambda *a,**kw:None,lambda:False)
        with patch('system_ops_ephemerides.Ephemerides',return_value=Ep(129390.)):
            miranda=sampling_step('unused','Uranus',dict(name='Miranda'),2460000,None,lambda *a,**kw:None,lambda:False)
        self.assertGreater(titania*1440,120);self.assertLess(miranda,titania);self.assertLess(miranda*1440,90)


class NextLegTests(unittest.TestCase):
    def test_duration_and_correction_budget_apply_to_added_leg(self):
        from test_system_tour_continuation import ContinuationTests
        from system_ops_continuation import run
        from system_ops import coast_arc
        fixture=ContinuationTests();fixture.setUp();self.addCleanup(fixture.tearDown);seen={}
        request=dict(candidate_file=str(fixture.old/'source_candidate.json'),continuation_folder=str(fixture.old),cache='unused',options=dict(fixture.options,duration_days=3,max_total_correction_mps=10,correction_budget_scope='additional_leg'))
        def search(parent,start,state,moons,moon_state,options,*args):
            seen.update(options)
            return dict(arcs=[coast_arc(start,start+options['duration_days'],state,fixture.mu)],burns=[],encounters=[],attempts=[],correction_mps=0.)
        with patch('system_ops.capture_state',side_effect=AssertionError('A continuation must not recapture')),patch('system_ops.usable_moons',return_value=[]),patch('system_ops_ephemerides.load',return_value=(None,{})),patch('system_ops.search_tour',side_effect=search):
            result=run(request,fixture.new,lambda *a,**kw:None,lambda:False)
        self.assertEqual(seen['max_total_correction_mps'],10);self.assertEqual(seen['duration_days'],3)
        self.assertEqual(result['total_duration_days'],4)
        self.assertTrue((fixture.new/'trajectory.csv').read_bytes().startswith((fixture.old/'trajectory.csv').read_bytes()))


class OwnershipTests(unittest.TestCase):
    def saved(self,root,run,candidate,job,flybys=3,state='finished'):
        folder=root/run/'system_ops'/candidate/job
        atomic_json(folder/'source_candidate.json',dict(id=candidate,bodies=['Earth','Uranus'],sequence='EdvU',dates_jd_tdb=[2460000.,2461000.],propellant_kg=1371.319,arrival_inclination_deg=54.005))
        atomic_json(folder/'status.json',dict(state=state,started_unix=10))
        atomic_json(folder/'report.json',dict(count=flybys,complete=True,numerical_validation_passed=True,final_inclination_deg=30))
        return folder
    def test_similar_mass_or_dates_do_not_transfer_ownership(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);self.saved(root,'old','a'*12,'c'*12)
            index=TourIndex(root);self.assertEqual(index.summary('a'*12)['validated'],1)
            self.assertEqual(index.summary('b'*12)['total'],0)
            related=index.related(dict(id='b'*12,bodies=['Earth','Uranus'],dates_jd_tdb=[2460000.,2461000.]))
            self.assertEqual(related[0]['candidate'],'a'*12);self.assertEqual(related[0]['run'],'old')
    def test_capture_only_and_running_are_distinguished(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);self.saved(root,'run','a'*12,'c'*12,0);self.saved(root,'run','a'*12,'d'*12,0,'running')
            q=TourIndex(root).summary('a'*12)
            self.assertEqual(q['capture_only'],1);self.assertEqual(q['running'],1);self.assertEqual(q['validated'],0)
    def test_candidate_file_mismatch_is_not_attributed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);folder=self.saved(root,'run','a'*12,'c'*12)
            atomic_json(folder/'source_candidate.json',dict(id='b'*12))
            self.assertEqual(TourIndex(root).summary('a'*12)['total'],0)


if __name__=='__main__':unittest.main()
