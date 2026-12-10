"""Attempt history must preserve rejected branches and label older coverage."""
import bootstrap  # noqa
import json,tempfile,unittest,math
from pathlib import Path
from unittest.mock import patch
import numpy as np
from ephemeris import atomic_json,BODIES
from system_attempt_log import read


class AttemptLogTests(unittest.TestCase):
    def test_full_log_retains_identical_geometry_trials_and_paginates_latest_first(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);records=[dict(body='Oberon',date='2056-04-17T19:38:25 TDB',passed=False,error='cap',bplane_angle_rad=i) for i in range(4)]
            atomic_json(p/'attempts.json',records);atomic_json(p/'report.json',dict(attempt_log_coverage='complete_finite_attempts'))
            r=read(p,0,2);self.assertEqual(r['total'],4);self.assertEqual([e['bplane_angle_rad'] for e in r['records']],[3,2]);self.assertTrue(r['has_more'])
            r=read(p,r['next_offset'],2);self.assertEqual([e['bplane_angle_rad'] for e in r['records']],[1,0]);self.assertFalse(r['has_more'])

    def test_legacy_examples_recovered_without_claiming_full_history(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);ok=dict(body='Oberon',date='2056-02-24',passed=True);bad=dict(body='Ariel',date='2056-04-15',passed=False,error='inclination')
            atomic_json(p/'attempts.json',[ok]);atomic_json(p/'report.json',dict(counters=dict(branch_diagnostics=[dict(attempt_examples=[ok,bad])])))
            r=read(p);self.assertEqual(r['total'],2);self.assertEqual(r['records'][0]['body'],'Ariel');self.assertEqual(r['coverage'],'saved_examples');self.assertIn('not recorded',r['note'])

    def test_missing_or_malformed_logs_and_bounded_page(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);self.assertEqual(read(p)['total'],0)
            atomic_json(p/'report.json',None);atomic_json(p/'attempts.json',dict(bad=True));self.assertEqual(read(p)['total'],0)
            for a,b in [(-1,10),(0,0),(0,501),('bad',2),(True,2)]:
                with self.assertRaises(ValueError):read(p,a,b)

    def test_beam_retains_failed_attempts_from_branches_that_do_not_win(self):
        import system_ops as s
        from system_ops_beam import search
        start=2460000.;mu=BODIES['Jupiter'][1];y=np.array([1e6,0,0,0,math.sqrt(mu/1e6),0]);o=s.normalize_options(dict(duration_days=10,max_encounters=2,beam_width=2,compute_backend='cpu'),'Jupiter');s.set_reference('Jupiter',start,o)
        arc=s.coast_arc(start,start+10,y,mu)
        def trial(at,to,body):return dict(prefix=[],arcs=[s.coast_arc(at,to,arc['state'](at),mu)],burns=[],encounter=dict(body=body,date='fixture'),end_jd=to,end_state=arc['state'](to),correction_mps=0.)
        def expand(parent,at,state,*args,on_choice=None):
            choices=[trial(at,start+1,'Dead end'),trial(at,start+2,'Chain')] if at==start else [trial(at,start+3,'Final')] if at==start+2 else []
            record=dict(body='Ariel',date=str(at),passed=False,error='hard cap')
            return choices,dict(center_screened=1,finite_shots=1,attempt_records=[record])
        with patch('system_ops._search_tour',side_effect=expand):tour=search('Jupiter',start,y,[],None,o,lambda *a,**k:None,lambda:False,None,[],None)
        self.assertEqual([e['body'] for e in tour['encounters']],['Chain','Final'])
        self.assertEqual(len(tour['attempts']),3);self.assertEqual(tour['counters']['finite_shots'],3)
        self.assertEqual(tour['attempt_log_coverage'],'complete_finite_attempts')
        self.assertTrue(all('attempt_records' not in r for r in tour['counters']['branch_diagnostics']))

    def test_api_uses_validated_job_path(self):
        from gui import App
        with tempfile.TemporaryDirectory() as d,patch('gui.HERE',Path(d)),patch('gui.ensure_data'):
            app=App();p=app.folder('fixture')/'system_ops'/'0123456789ab'/'abcdef012345';p.mkdir(parents=True)
            atomic_json(p/'attempts.json',[dict(body='Titania',date='2056-04-01',passed=True)])
            self.assertEqual(app.system_ops_attempts('fixture','0123456789ab','abcdef012345')['total'],1)
            with self.assertRaises(ValueError):app.system_ops_attempts('fixture','0123456789ab','../escape')


if __name__=='__main__':unittest.main()
