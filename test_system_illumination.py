"""Lighting must not wait for moon downloads or disappear on saved tours."""
from pathlib import Path
import math,tempfile,unittest
from unittest.mock import patch
import numpy as np
from ephemeris import BODIES,JD0
from system_ops_ephemerides import illumination,sample_sunlight,repair_preview_lighting

class Planet:
    def __init__(self,*args,**kwargs):pass
    def state(self,body,date):return np.array([2e8,3e7,1e7,-2.,20.,.1])

class IlluminationTests(unittest.TestCase):
    def test_mars_uses_cached_heliocentric_vectors_without_moon_data(self):
        with patch('system_ops_ephemerides.Ephemerides',Planet),patch('relative_ephemeris.cached_vectors',side_effect=AssertionError('No download needed')):
            direction,_=illumination('cache','Mars',JD0,JD0+365)
            rows=sample_sunlight(direction,JD0,JD0+365)
        np.testing.assert_array_equal(rows[0]['to_sun_km'],[-2e8,-3e7,-1e7])
        self.assertEqual(rows[-1]['jd_tdb'],JD0+365)
    def test_saved_empty_or_short_lighting_is_repaired_without_download(self):
        for old in ([],[dict(jd_tdb=JD0,to_sun_km=[1e8,0.,0.])]):
            original=dict(parent='Mars',start_jd_tdb=JD0,end_jd_tdb=JD0+365,sunlight=old)
            with patch('system_ops_ephemerides.Ephemerides',Planet),patch('relative_ephemeris.cached_vectors',side_effect=AssertionError('UI may not download')):
                repaired=repair_preview_lighting(original,'cache')
            self.assertGreater(len(repaired['sunlight']),2);self.assertEqual(repaired['sunlight'][-1]['jd_tdb'],JD0+365)
            self.assertIs(original['sunlight'],old)
    def test_no_cache_keeps_neutral_preview_without_network(self):
        original=dict(parent='Mars',start_jd_tdb=JD0,end_jd_tdb=JD0+365,sunlight=[])
        with patch('system_ops_ephemerides.Ephemerides',side_effect=ValueError('not cached')),patch('relative_ephemeris.cached_vectors',side_effect=AssertionError('UI may not download')):
            self.assertIs(repair_preview_lighting(original,'cache'),original)
    def test_deselecting_all_moons_still_lights_the_planet(self):
        from system_scene import SystemScenes
        with tempfile.TemporaryDirectory() as temp,patch('system_ops_ephemerides.Ephemerides',Planet),patch('system_ops_ephemerides.load',side_effect=AssertionError('No moon should load')):
            scenes=SystemScenes(Path(temp)/'scenes',Path(temp)/'cache');state=scenes.start('Mars',JD0,JD0+20,display_moon_ids=[])
            scenes.jobs[state['key']]['thread'].join(3);state=scenes.status(state['key'])
        self.assertEqual(state['state'],'finished');self.assertGreater(len(state['preview']['sunlight']),1)
    def test_initial_capture_preview_can_be_lit_before_loading_any_moons(self):
        import system_ops as ops
        parent='Mars';mu=BODIES[parent][1];r=BODIES[parent][2]+200.;initial=np.array([r,0.,0.,0.,math.sqrt(mu/r),0.])
        options=ops.normalize_options(dict(max_encounters=0,moon_ids=[]),'Mars')
        tour=dict(arcs=[ops.coast_arc(JD0,JD0+1,initial,mu)],burns=[],encounters=[],attempts=[],counters={},correction_mps=0.)
        light=sample_sunlight(lambda date:np.array([1e8,0,0]),JD0,JD0+1)
        with tempfile.TemporaryDirectory() as temp:
            ops.write_solution(temp,parent,JD0,initial,dict(magnitude_mps=0.),tour,[],None,options,sunlight=light)
            import json
            preview=json.loads((Path(temp)/'preview.json').read_text())
        self.assertEqual(preview['sunlight'],light);self.assertEqual(preview['moon_tracks'],[])

if __name__=='__main__':unittest.main()
