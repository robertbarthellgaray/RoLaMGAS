"""System-tour jobs are isolated, cancellable and recoverable without sharing."""
import bootstrap  # noqa: F401
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.request
from unittest.mock import Mock,patch
from ephemeris import atomic_json

ID='123456abcdef'
JOB='abcdef123456'


class SystemOpsApiTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name).resolve()
        self.here=patch('gui.HERE',self.root);self.here.start()
        self.data=patch('gui.ensure_data');self.data.start()
        from gui import App
        self.app=App();self.run=self.app.folder('fixture');(self.run/'candidates').mkdir(parents=True)
        self.candidate=self.run/'candidates'/(ID+'.json')
        atomic_json(self.candidate,dict(id=ID,bodies=['Earth','Jupiter'],propulsion_mode='chemical'))
        atomic_json(self.run/'request.json',dict(target='Jupiter',cache='old'))
        self.module=types.ModuleType('system_ops')
        self.module.describe=Mock(return_value=dict(supported=True,ready=True,parent='Jupiter',moons=[],defaults={}))
        self.module.normalize_options=Mock(side_effect=lambda options,parent:dict(options,parent=parent))
        self.module.prepare_reference=Mock()  # Reference preparation is a separate, covered boundary.
        self.modules=patch.dict(sys.modules,system_ops=self.module);self.modules.start()

    def tearDown(self):
        self.modules.stop();self.data.stop();self.here.stop();self.temp.cleanup()

    def process(self):
        proc=Mock();proc.poll.return_value=None;proc.wait.return_value=0
        return proc

    def test_info_accepts_chemical_and_electric_without_mutating_source(self):
        before=self.candidate.read_bytes()
        self.assertEqual(self.app.system_ops_info('fixture',ID)['parent'],'Jupiter')
        atomic_json(self.candidate,dict(id=ID,bodies=['Earth','Jupiter'],propulsion_mode='electric'))
        self.assertTrue(self.app.system_ops_info('fixture',ID)['ready'])
        self.assertEqual(self.module.describe.call_args.args[1]['cache'],str(self.app.cache))
        self.assertEqual(json.loads(before)['propulsion_mode'],'chemical')

    def test_normal_stop_retains_last_saved_checkpoint(self):
        out=self.run/'system_ops'/ID/JOB;out.mkdir(parents=True)
        atomic_json(out/'status.json',dict(state='running',phase='moon_beam_search'))
        checkpoint='a'*32
        atomic_json(out/'report.json',dict(complete=False,checkpoint_id=checkpoint))
        with patch.object(self.app,'system_ops_status',return_value=dict(state='running',phase='moon_beam_search',report={'checkpoint_id':checkpoint})):
            self.app.stop_system_ops('fixture',ID,JOB)
        self.assertEqual((out/'keep.request').read_text(),checkpoint)
        self.assertTrue((out/'stop.request').exists())

    def test_stop_during_final_checks_does_not_cancel_audit(self):
        out=self.run/'system_ops'/ID/JOB;out.mkdir(parents=True)
        with patch.object(self.app,'system_ops_status',return_value=dict(state='running',phase='clearance_audit')):
            self.assertTrue(self.app.stop_system_ops('fixture',ID,JOB)['stopping'])
        self.assertFalse((out/'stop.request').exists())

    def test_identifiers_and_missing_candidates_rejected(self):
        for run,candidate in [('../outside',ID),('fixture','../x'),('fixture','0'*12)]:
            with self.assertRaises(ValueError):self.app.system_ops_info(run,candidate)
        for job in ('../outside','ABCDEF123456',12):
            with self.assertRaises(ValueError):self.app.system_ops_status('fixture',ID,job)

    def test_start_snapshots_source_and_does_not_call_public_sharing(self):
        original=self.candidate.read_bytes();proc=self.process()
        with patch('gui.subprocess.Popen',return_value=proc) as launch,patch.object(self.app,'share_export',side_effect=AssertionError('No sharing')):
            state=self.app.start_system_ops('fixture',ID,dict(duration_days=45))
        out=self.run/state['file_base'];request=json.loads((out/'request.json').read_text())
        self.assertEqual(self.candidate.read_bytes(),original)
        self.assertEqual(Path(request['candidate_file']).read_bytes(),original)
        self.assertEqual(request['source_candidate_sha256'],hashlib.sha256(original).hexdigest())
        self.assertEqual(request['options']['duration_days'],45)
        self.assertEqual(request['options']['parent'],'Jupiter')
        self.assertEqual(state['state'],'running')
        self.assertIn('system_ops_worker.py',' '.join(launch.call_args.args[0]))
        self.assertTrue(Path(request['config_file']).is_file())

    def test_reuses_only_checksum_validated_baseline(self):
        baseline=self.run/'exports'/ID;baseline.mkdir(parents=True);(baseline/'trajectory.xyzv').write_text('fixture')
        for digest,expected in [('wrong',False),(hashlib.sha256(self.candidate.read_bytes()).hexdigest(),True)]:
            atomic_json(baseline/'integration_report.json',dict(numerical_validation_passed=True,source_candidate_sha256=digest))
            with patch('gui.subprocess.Popen',return_value=self.process()):state=self.app.start_system_ops('fixture',ID,{})
            output=self.run/state['file_base'];request=json.loads((output/'request.json').read_text())
            self.assertEqual('baseline_folder' in request,expected)
            atomic_json(output/'status.json',dict(state='finished'))

    def test_second_system_job_blocked_but_main_search_is_independent(self):
        self.app.process=self.process();self.app.electric_processes[('other',JOB)]=self.process()
        with patch('gui.subprocess.Popen',return_value=self.process()):self.app.start_system_ops('fixture',ID,{})
        with self.assertRaisesRegex(ValueError,'already running'):self.app.start_system_ops('fixture',ID,{})

    def test_worker_start_failure_persists_failed_status(self):
        with patch('gui.subprocess.Popen',side_effect=OSError('launch fixture')):
            with self.assertRaisesRegex(OSError,'launch fixture'):self.app.start_system_ops('fixture',ID,{})
        self.assertEqual(self.app.system_ops_status('fixture',ID)['state'],'failed')

    def test_completed_job_reopens_latest_with_report_preview_and_download_paths(self):
        for i in (1,2):
            out=self.run/'system_ops'/ID/f'{i:012x}';out.mkdir(parents=True)
            atomic_json(out/'status.json',dict(state='finished',started_unix=i))
            atomic_json(out/'report.json',dict(moon_assists_found=0,numerical_validation_passed=False))
            atomic_json(out/'preview.json',dict(frame='Jupiter-centered'))
            (out/'trajectory.xyzv').write_text('fixture',encoding='utf-8')
        state=self.app.system_ops_status('fixture',ID)
        self.assertEqual(state['job'],'000000000002')
        self.assertEqual(state['report']['moon_assists_found'],0)
        self.assertFalse(state['report']['numerical_validation_passed'])
        self.assertEqual(state['preview']['frame'],'Jupiter-centered')
        self.assertIn('trajectory.xyzv',state['files'])
        self.assertEqual(len(state['histories']),2)

    def test_unexpected_exit_is_visible_and_releases_slot(self):
        out=self.run/'system_ops'/ID/JOB;out.mkdir(parents=True)
        atomic_json(out/'status.json',dict(state='running'))
        proc=self.process();proc.poll.return_value=1;self.app.system_jobs[('fixture',ID,JOB)]=proc
        self.assertEqual(self.app.system_ops_status('fixture',ID,JOB)['state'],'failed')

    def test_restart_requests_stop_and_marks_stale_job_interrupted(self):
        out=self.run/'system_ops'/ID/JOB;out.mkdir(parents=True)
        atomic_json(out/'status.json',dict(state='running',started_unix=time.time(),updated_unix=time.time()))
        self.assertEqual(self.app.system_ops_status('fixture',ID,JOB)['state'],'stopping')
        self.assertTrue((out/'stop.request').is_file())
        atomic_json(out/'status.json',dict(state='running',started_unix=0,updated_unix=0))
        self.assertEqual(self.app.system_ops_status('fixture',ID,JOB)['state'],'failed')

    def test_stop_is_explicit_and_never_deletes_candidate(self):
        proc=self.process();proc.wait.side_effect=lambda timeout:0
        with patch('gui.subprocess.Popen',return_value=proc):state=self.app.start_system_ops('fixture',ID,{})
        reply=self.app.stop_system_ops('fixture',ID,state['job'])
        self.assertTrue(reply['stopping']);self.assertTrue((self.run/state['file_base']/'stop.request').is_file())
        self.assertTrue(self.candidate.is_file())

    def test_http_routes_keep_token_protection_and_return_download_base(self):
        from gui import Handler,ThreadingHTTPServer
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler);server.app=self.app;server.instance_id='fixture'
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        base=f'http://127.0.0.1:{server.server_port}'
        def fetch(path,data=None,token=None):
            headers={'Content-Type':'application/json'}
            if token:headers['X-Explorer-Token']=token
            request=urllib.request.Request(base+path,data=None if data is None else json.dumps(data).encode(),headers=headers)
            with urllib.request.urlopen(request,timeout=3) as response:return json.load(response)
        try:
            info=fetch('/api/system-ops/info?run=fixture&candidate='+ID)
            self.assertEqual(info['parent'],'Jupiter')
            self.assertEqual(fetch('/api/system-ops/status?run=fixture&candidate='+ID)['state'],'none')
            with self.assertRaises(urllib.error.HTTPError) as error:fetch('/api/system-ops/start',dict(run='fixture',candidate=ID))
            self.assertEqual(error.exception.code,403)
            with patch('gui.subprocess.Popen',return_value=self.process()):
                state=fetch('/api/system-ops/start',dict(run='fixture',candidate=ID,options={}),self.app.token)
            self.assertTrue(state['file_base'].startswith('system_ops/'+ID+'/'))
            status=self.run/state['file_base']/'status.json';atomic_json(status,dict(state='finished'))
            self.assertEqual(fetch('/api/system-ops/status?run=fixture&candidate='+ID)['job'],state['job'])
        finally:
            server.shutdown();server.server_close();thread.join(timeout=3)


class SystemOpsWorkerTests(unittest.TestCase):
    def inputs(self,folder):
        root=Path(folder);candidate=root/'candidate.json';config=root/'config.json'
        atomic_json(candidate,dict(id=ID));atomic_json(config,{})
        request=root/'request.json';atomic_json(request,dict(candidate_file=str(candidate),config_file=str(config),options={}))
        return root,request

    def test_capture_only_report_is_saved_without_claiming_assist_pass(self):
        from system_ops_worker import execute
        with tempfile.TemporaryDirectory() as folder:
            root,request=self.inputs(folder)
            def runner(q,out,progress,cancel):
                progress('No safe moon encounter found',tested=8)
                return dict(moon_assists_found=0,passes_requested_tour=False)
            report=execute(request,runner,.01)
            status=json.loads((root/'status.json').read_text())
            self.assertEqual(status['state'],'finished');self.assertEqual(report['moon_assists_found'],0)
            self.assertFalse(json.loads((root/'report.json').read_text())['passes_requested_tour'])
            self.assertEqual(status['tested'],8)

    def test_heartbeat_updates_during_long_numerical_step(self):
        from system_ops_worker import execute
        with tempfile.TemporaryDirectory() as folder:
            root,request=self.inputs(folder);observed=[]
            def runner(q,out,progress,cancel):
                deadline=time.monotonic()+2.
                elapsed=0.
                while elapsed<=.025 and time.monotonic()<deadline:
                    time.sleep(.01)
                    elapsed=json.loads((out/'status.json').read_text())['elapsed_seconds']
                observed.append(elapsed);return {}
            execute(request,runner,.01)
            self.assertGreater(observed[0],.025)

    def test_cooperative_cancellation_preserves_partial_files(self):
        from system_ops_worker import execute
        with tempfile.TemporaryDirectory() as folder:
            root,request=self.inputs(folder)
            def runner(q,out,progress,cancel):
                (out/'partial.csv').write_text('partial');(out/'stop.request').touch()
                self.assertTrue(cancel());raise InterruptedError('Stopped fixture')
            self.assertIsNone(execute(request,runner,.01))
            self.assertEqual(json.loads((root/'status.json').read_text())['state'],'stopped')
            self.assertTrue((root/'partial.csv').exists())

    def test_error_and_traceback_visible(self):
        from system_ops_worker import execute
        with tempfile.TemporaryDirectory() as folder:
            root,request=self.inputs(folder)
            def runner(*args):raise ValueError('Physics fixture failure')
            with self.assertRaisesRegex(ValueError,'Physics fixture'):execute(request,runner,.01)
            self.assertEqual(json.loads((root/'status.json').read_text())['state'],'failed')
            self.assertIn('Physics fixture',json.loads((root/'error.json').read_text())['traceback'])

    def test_checksum_mismatch_never_reaches_calculator(self):
        from system_ops_worker import execute
        with tempfile.TemporaryDirectory() as folder:
            root,request=self.inputs(folder);q=json.loads(request.read_text());q['source_candidate_sha256']='wrong';atomic_json(request,q)
            runner=Mock()
            with self.assertRaisesRegex(ValueError,'checksum'):execute(request,runner,.01)
            runner.assert_not_called()

    def test_worker_command_exits_with_persisted_failure_instead_of_hanging(self):
        from app_paths import worker_command
        with tempfile.TemporaryDirectory() as folder:
            root,request=self.inputs(folder);q=json.loads(request.read_text());q['candidate_file']=str(root/'absent.json');atomic_json(request,q)
            result=subprocess.run(worker_command('system_ops_worker','--request',str(request)),capture_output=True,text=True,timeout=20)
            self.assertNotEqual(result.returncode,0)
            self.assertEqual(json.loads((root/'status.json').read_text())['state'],'failed')
            self.assertIn('candidate_file not found',json.loads((root/'error.json').read_text())['message'])


if __name__=='__main__':unittest.main()
