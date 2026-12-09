"""Moon onward controls validate identities and provide a cancellable worker."""
import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch,Mock
from gui import App
from ephemeris import jd

class MoonBridgeBackendTests(unittest.TestCase):
    def test_request_keeps_source_and_resolved_target_and_can_stop(self):
        with tempfile.TemporaryDirectory() as folder,patch('gui.HERE',Path(folder)):
            app=App();root=app.folder('bridge');(root/'candidates').mkdir(parents=True)
            candidate='a'*12;q=dict(id=candidate,bodies=['Earth','Jupiter','Uranus'],dates_jd_tdb=[jd('2035-07-11'),jd('2036-11-16'),jd('2041-11-03')])
            (root/'candidates'/(candidate+'.json')).write_text(json.dumps(q));(root/'request.json').write_text(json.dumps(dict(target='Uranus',sequences=['EJU'])))
            target=dict(name='Test KBO',id='20999999',command='999999;',kind='small_body');app.targets['test']=target
            process=Mock();process.poll.return_value=None
            with patch('gui.subprocess.Popen',return_value=process) as popen:
                result=app.start_moon_bridge('bridge',candidate,'701','2052-09-09',target_object=target,moon_date='2041-11-01')
            output=root/'moon_bridges'/candidate/result['branch'];request=json.loads((output/'request.json').read_text())
            self.assertEqual(request['target_object'],target);self.assertEqual(request['moon_date'],'2041-11-01')
            self.assertEqual(request['parent'],'Uranus');self.assertIn('moon_bridge_worker',str(popen.call_args.args[0]))
            app.moon_bridge_status('bridge',candidate,result['branch'],True);self.assertTrue((output/'stop.request').exists())
            self.assertEqual(json.loads((root/'candidates'/(candidate+'.json')).read_text()),q)

    def test_unresolved_target_and_out_of_window_moon_dates_are_rejected(self):
        with tempfile.TemporaryDirectory() as folder,patch('gui.HERE',Path(folder)):
            app=App();root=app.folder('bridge');(root/'candidates').mkdir(parents=True);candidate='b'*12
            (root/'candidates'/(candidate+'.json')).write_text(json.dumps(dict(bodies=['Earth','Uranus'],dates_jd_tdb=[jd('2035-01-01'),jd('2041-11-01')])))
            with self.assertRaisesRegex(ValueError,'Resolve'):
                app.start_moon_bridge('bridge',candidate,'701','2052-09-09',target_object=dict(id='1',name='unconfirmed'))
            with self.assertRaisesRegex(ValueError,'30 days'):
                app.start_moon_bridge('bridge',candidate,'701','2052-09-09',body='Neptune',moon_date='2042-01-01')

if __name__=='__main__':unittest.main()
