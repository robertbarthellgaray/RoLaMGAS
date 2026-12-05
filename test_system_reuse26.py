"""Shared arrival identity, missing-only downloads and retained user limits."""
import bootstrap  # noqa
from pathlib import Path
import json,tempfile,unittest,shutil,hashlib
from unittest.mock import patch
import numpy as np
from ephemeris import atomic_json,BODIES
from system_arrival_cache import find,remember,signature,sha


class ArrivalCacheTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name).resolve()
        self.job=self.root/'runs/first/system_ops/0123456789ab/abcdef012345';self.job.mkdir(parents=True)
        atomic_json(self.job/'source_candidate.json',dict(id='0123456789ab',bodies=['Earth','Uranus']))
        atomic_json(self.job/'source_config.json',dict(cache='old/cache',max_dsm_kms=1))
        self.request=dict(candidate_file=str(self.job/'source_candidate.json'),config_file=str(self.job/'source_config.json'),cache=str(self.root/'cache'))
        self.export=self.job/'source_export';self.export.mkdir()
        state=dict(body='Uranus',epoch_jd_tdb=2460000.,position_km=[BODIES['Uranus'][2]+20000.,0,0],velocity_kms=[0,17,0],altitude_km=20000.)
        report=dict(candidate_id='0123456789ab',source_candidate_sha256=sha(self.request['candidate_file']),numerical_validation_passed=True,arrival_state=state)
        atomic_json(self.export/'arrival_state.json',state);atomic_json(self.export/'integration_report.json',report);(self.export/'trajectory.xyzv').write_text('validated fixture')

    def test_adopts_prior_job_and_reuses_across_runs_without_reintegration(self):
        old_bytes={p.name:p.read_bytes() for p in self.export.iterdir()}
        q=find(self.request,'Uranus',20000.);self.assertEqual(q[0],self.export)
        target=self.root/'runs/second/system_ops/0123456789ab/111111111111';target.mkdir(parents=True)
        for n in ('source_candidate.json','source_config.json'):shutil.copy2(self.job/n,target/n)
        request=dict(self.request,candidate_file=str(target/'source_candidate.json'),config_file=str(target/'source_config.json'))
        atomic_json(target/'source_config.json',dict(cache='different/location',max_dsm_kms=1))
        self.assertEqual(signature(request,'Uranus',20000),signature(self.request,'Uranus',20000))
        self.assertEqual(find(request,'Uranus',20000)[0],self.export)
        from system_ops import _baseline
        with patch('system_ops.subprocess.Popen',side_effect=AssertionError('No cruise integration needed')):
            folder,state=_baseline(request,target,'Uranus',dict(capture_periapsis_altitude_km=20000.),lambda *a,**k:None,lambda:False)
        self.assertEqual(folder,self.export)
        for n,data in old_bytes.items():self.assertEqual(data,(self.export/n).read_bytes())

    def test_changed_altitude_source_or_config_cannot_reuse(self):
        remember(self.export,self.request,'Uranus',20000)
        self.assertIsNone(find(self.request,'Uranus',21000))
        atomic_json(self.job/'source_config.json',dict(max_dsm_kms=2));self.assertIsNone(find(self.request,'Uranus',20000))
        second=self.root/'other.json';atomic_json(second,dict(max_dsm_kms=3))
        self.assertIsNone(find(dict(self.request,config_file=str(second)),'Uranus',20000))
        atomic_json(self.job/'source_candidate.json',dict(id='0123456789ab',bodies=['Earth','Uranus'],changed=True))
        self.assertIsNone(find(self.request,'Uranus',20000))

    def test_corrupt_or_different_state_and_unvalidated_export_rejected(self):
        remember(self.export,self.request,'Uranus',20000)
        state=json.loads((self.export/'arrival_state.json').read_text());state['velocity_kms'][1]=99;atomic_json(self.export/'arrival_state.json',state)
        self.assertIsNone(find(self.request,'Uranus',20000))
        with self.assertRaisesRegex(ValueError,'differs'):remember(self.export,self.request,'Uranus',20000)


class LimitsTests(unittest.TestCase):
    def test_truncate_inherits_saved_limits_or_keeps_new_form_edits(self):
        from test_system_limits24 import TruncateTests
        from system_ops_truncate import truncate
        fixture=TruncateTests();fixture.setUpClass();fixture.setUp();self.addCleanup(fixture.tearDown)
        r=json.loads((fixture.old/'report.json').read_text());r['options'].update(max_inclination_deg=40,max_apoapsis_km=13e6);atomic_json(fixture.old/'report.json',r)
        result=truncate(fixture.old,fixture.new,1);self.assertEqual(result['options']['max_inclination_deg'],40)
        result=truncate(fixture.old,fixture.root/'different',1,limits=dict(max_inclination_deg=16,max_apoapsis_km=2.5e6))
        self.assertEqual(result['options']['max_inclination_deg'],16);self.assertEqual(result['options']['max_apoapsis_km'],2.5e6)
        self.assertNotIn('leg_limits',result) # Configuration is not a claim about old history.
        self.assertEqual(json.loads((fixture.old/'report.json').read_text())['options']['max_inclination_deg'],40)


class GapTests(unittest.TestCase):
    def test_concurrent_cache_fill_is_rechecked_without_network(self):
        from relative_ephemeris import cached_vectors
        from ephemeris import JD0
        class Ready:manifest={'Uranus':[]}
        with tempfile.TemporaryDirectory() as d,patch('relative_ephemeris.Ephemerides',side_effect=[ValueError('missing'),Ready(),Ready()]),patch('relative_ephemeris.missing_ranges',return_value=[]),patch('relative_ephemeris.fetch',side_effect=AssertionError('Already cached')):
            self.assertIn('Uranus',cached_vectors(d,'Uranus',JD0,JD0+1,.1,lambda *a,**k:None,lambda:False,799).manifest)

    def test_missing_intervals_retain_cached_blocks_and_reject_wrong_center_or_density(self):
        from relative_ephemeris import missing_ranges
        from ephemeris import JD0
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            for name,a,b,center,step in [('a',0,4,799,.1),('b',6,10,799,.1),('wrong',4,6,699,.1),('coarse',4,6,799,1.)]:
                atomic_json(p/('Uranus_'+name+'.json'),dict(center_id=center,max_step_days=step,start_jd=JD0+a,end_jd=JD0+b))
            self.assertEqual(missing_ranges(p,'Uranus',JD0,JD0+10,.1,799),[(JD0+4,JD0+6)])

    def test_downloader_requests_only_hole_not_entire_surrounding_chunk(self):
        from relative_ephemeris import cached_vectors
        from ephemeris import JD0
        class Ready:manifest={'Uranus':[]}
        available=False;calls=[]
        def reader(folder,bodies,a,b,step,**kw):
            if not available and a<JD0+6 and b>JD0+4:raise ValueError('missing')
            return Ready()
        def downloader(folder,body,a,b,step,**kw):
            nonlocal available
            calls.append((a,b));available=True
        with tempfile.TemporaryDirectory() as d,patch('relative_ephemeris.Ephemerides',side_effect=reader),patch('relative_ephemeris.fetch',side_effect=downloader),patch('relative_ephemeris.missing_ranges',return_value=[(JD0+4,JD0+6)]):
            cached_vectors(d,'Uranus',JD0,JD0+10,.1,lambda *a,**kw:None,lambda:False,799)
        self.assertEqual(calls,[(JD0+4,JD0+6)])


if __name__=='__main__':unittest.main()
