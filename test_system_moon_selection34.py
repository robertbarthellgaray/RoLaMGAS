import json,math,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
import system_ops as s
from arrival_plane_objective import system_reference,regular_pole
from arrival_geometry import unit
from system_scene import SystemScenes
from test_system_scene23 import moon_state


class ReferenceSeparationTests(unittest.TestCase):
    def test_triton_plane_does_not_replace_other_assist_moons(self):
        o=s.normalize_options(dict(reference_plane='target_moon',reference_moon_id='801',moon_ids=['801','808','802']),'Neptune')
        self.assertEqual(o['moon_ids'],['801','808','802']);self.assertIsNone(o['focus_moon_id'])
        y=np.array([354759.,0,0,0,-3.8,1.2]);ref=s.set_reference('Neptune',2460000.,o,lambda name,t:y)
        np.testing.assert_allclose(ref['pole_vector'],unit(np.cross(y[:3],y[3:])))
        self.assertEqual(ref['name'],'Triton orbital plane')
    def test_reference_moon_need_not_be_an_encounter_target(self):
        o=s.normalize_options(dict(reference_plane='target_moon',reference_moon_id='801',moon_ids=['808']),'Neptune')
        self.assertEqual(o['moon_ids'],['808'])
        calls=[]
        def load(cache,parent,moons,start,end,*args):
            calls.append((moons,start,end));return moon_state,{}
        with patch('system_ops_ephemerides.load',side_effect=load):s.prepare_reference('unused','Neptune',2460000.,o,lambda *a,**k:None,lambda:False)
        self.assertEqual([m['id'] for m in calls[0][0]],['801']);self.assertEqual(calls[0][1],2460000.)
        self.assertAlmostEqual(calls[0][2]-calls[0][1],.1)
        # Later reports and finite assists may only have Proteus vectors.
        # The original Triton pole is already fixed and must need no lookup.
        def selected_only(name,date):
            if name!='Proteus':raise KeyError('Reference moon deliberately absent from encounter ephemerides')
            return moon_state(name,date)
        later=s.reference('Neptune',2460100.,o,selected_only)
        self.assertEqual(later['name'],'Triton orbital plane')
        np.testing.assert_allclose(later['pole_vector'],o['_reference_pole'])
    def test_automatic_does_not_infer_triton_from_assist_selection(self):
        ref=system_reference('Neptune',2460000.,dict(reference_plane='auto',moon_ids=['801']))
        self.assertEqual(ref['name'],'Regular-moon equator')
        np.testing.assert_allclose(ref['pole_vector'],regular_pole('Neptune',2460000.))
    def test_legacy_explicit_triton_and_focused_options_are_readable(self):
        old=s.normalize_options(dict(reference_plane='Triton',moon_ids=['808']),'Neptune')
        self.assertEqual(old['reference_plane'],'target_moon');self.assertEqual(old['reference_moon_id'],'801');self.assertEqual(old['moon_ids'],['808'])
        focused=s.normalize_options(dict(reference_plane='target_moon',focus_moon_id='808'),'Neptune')
        self.assertEqual(focused['reference_moon_id'],'808');self.assertEqual(focused['moon_ids'],['808'])
        for values in [dict(reference_plane='target_moon'),dict(reference_plane='target_moon',reference_moon_id='703')]:
            with self.assertRaises(ValueError):s.normalize_options(values,'Neptune')
    def test_viewer_list_contains_other_neptunian_moons(self):
        names={m['name'] for m in s.viewable_moons('Neptune')}
        self.assertTrue({'Triton','Proteus','Nereid','Larissa'}.issubset(names))


class GentleEncounterTests(unittest.TestCase):
    def test_optional_bound_counts_targeting_inclination(self):
        y=np.array([5e5,0,0,0,20.,0]);angle=math.radians(4.)
        post=np.array([5e5,0,0,0,20*math.cos(angle),20*math.sin(angle)])
        opts=dict(_reference_pole=[0,0,1],max_encounter_inclination_change_deg=5)
        self.assertAlmostEqual(s.check_encounter_inclination(y,post,'Jupiter',opts),4.,places=9)
        with self.assertRaisesRegex(ValueError,'including targeting'):s.check_encounter_inclination(y,post,'Jupiter',dict(opts,max_encounter_inclination_change_deg=3))
        self.assertIsNone(s.check_encounter_inclination(y,post,'Jupiter',{}))
    def test_bound_is_validated_and_survives_normalization(self):
        self.assertEqual(s.normalize_options(dict(max_encounter_inclination_change_deg=2),'Neptune')['max_encounter_inclination_change_deg'],2)
        self.assertIsNone(s.normalize_options(dict(max_encounter_inclination_change_deg=''),'Neptune')['max_encounter_inclination_change_deg'])
        for value in [-1,181,float('nan'),True]:
            with self.assertRaises(ValueError):s.normalize_options(dict(max_encounter_inclination_change_deg=value),'Neptune')
    def test_farther_passes_stay_inside_the_physical_moon_patch(self):
        moon=dict(radius_km=100);base=dict(min_moon_altitude_km=200)
        self.assertEqual(s.encounter_altitudes(moon,10000,base),[200])
        altitudes=s.encounter_altitudes(moon,10000,dict(base,max_encounter_inclination_change_deg=2))
        self.assertEqual(altitudes,[200,1400,3900])
        self.assertTrue(all(100+a<.6*10000 for a in altitudes))
        near=s.hyperbola(np.array([0,3,1.]),0,300,10000,100,[0,0,1])
        far=s.hyperbola(np.array([0,3,1.]),0,4000,10000,100,[0,0,1])
        self.assertLess(far['turn_deg'],near['turn_deg'])


class DisplayMoonTests(unittest.TestCase):
    def setUp(self):
        lighting=patch('system_ops_ephemerides.illumination',return_value=(moon_state.sun_state,{}));lighting.start();self.addCleanup(lighting.stop)
    def ready(self,scenes,result):
        for _ in range(300):
            status=scenes.status(result['key'])
            if status['state']!='running':return status
            time.sleep(.01)
        self.fail('Scene did not finish')
    def test_selected_small_moons_and_cache_are_independent_of_solver_selection(self):
        with tempfile.TemporaryDirectory() as tmp,patch('system_ops_ephemerides.load',return_value=(moon_state,{})) as load:
            scenes=SystemScenes(Path(tmp)/'scenes',Path(tmp)/'cache')
            result=self.ready(scenes,scenes.start('Neptune',2460000.,display_moon_ids=['801','808','802']))
            self.assertEqual(result['state'],'finished');self.assertEqual({m['name'] for m in result['preview']['moon_tracks']},{'Triton','Proteus','Nereid'})
            calls=load.call_count;self.assertEqual(scenes.start('Neptune',2460000.,display_moon_ids=['808','802','801'])['state'],'finished');self.assertEqual(load.call_count,calls)
            other=self.ready(scenes,scenes.start('Neptune',2460000.,display_moon_ids=['801']))
            self.assertNotEqual(result['key'],other['key']);self.assertEqual(len(other['preview']['moon_tracks']),1)
    def test_unavailable_moon_does_not_hide_remaining_moons(self):
        def load(cache,parent,moons,*args):
            if moons[0]['id']=='802':raise ValueError('No coverage at this date')
            return moon_state,{}
        with tempfile.TemporaryDirectory() as tmp,patch('system_ops_ephemerides.load',side_effect=load):
            scenes=SystemScenes(tmp,tmp);r=self.ready(scenes,scenes.start('Neptune',2460000.,display_moon_ids=['801','802','808']))
            self.assertEqual(r['state'],'finished');self.assertEqual({m['id'] for m in r['preview']['moon_tracks']},{'801','808'})
            self.assertIn('Nereid',r['message']);self.assertIn('No coverage',r['message'])
    def test_empty_display_and_invalid_cross_system_ids(self):
        with tempfile.TemporaryDirectory() as tmp,patch('system_ops_ephemerides.load',side_effect=AssertionError('empty selection downloaded')):
            scenes=SystemScenes(tmp,tmp);r=self.ready(scenes,scenes.start('Neptune',2460000.,display_moon_ids=[]))
            self.assertEqual(r['preview']['moon_tracks'],[])
            for value in [['703'],'801']:
                with self.assertRaises(ValueError):scenes.start('Neptune',2460000.,display_moon_ids=value)


if __name__=='__main__':unittest.main()
