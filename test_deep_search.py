"""Physical constraints and orchestration for the systematic deep retry."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch,Mock

import numpy as np
from deep_search import launch_windows,bracket_grid,candidates,initial_pairs
from extensive_search import plan
from mission_search import normalize,routes_for
from search_options import export_options,import_options
from test_hard_c3_generation import CircularStates


class DeepTests(unittest.TestCase):
    def test_reviewed_expansion_never_changes_hard_mission_limits(self):
        raw=dict(target='Jupiter',sequences=['EMEJ'],launch_start='2044-01-01',launch_end='2045-01-01',
            min_c3=10,max_c3=35,max_years=5,max_dsm_kms=0,max_single_dsm_kms=0,
            arrival_date='2049-06-01',arrival_tolerance_days=12,
            minimum_altitude_km={'Mars':300,'Earth':250},
            route_overrides=dict(EMEJ=dict(leg_days=[[100,600],[100,700],[300,1800]],branch_options=[[[0,True]]]*3)))
        before=copy.deepcopy(raw);p=plan(raw,Path('.'),deep=True)
        c=normalize(raw);retry=normalize(p['request'])
        for k in ('launch_start','launch_end','launch_jd','min_c3','max_c3','max_years','max_dsm_kms',
                  'max_single_dsm_kms','arrival_date','arrival_window_jd','minimum_altitude_km','sequences'):
            self.assertEqual(c[k],retry[k],k)
        self.assertEqual(raw,before)
        self.assertTrue(p['route_changes'])
        self.assertEqual(p['added_sequences'],[])
        route=routes_for(retry)[0]
        self.assertEqual(route['dsm_legs'],[])
        self.assertIn([1,True],route['branch_options'][1])
        frozen=plan(raw,Path('.'),deep=True,expand=False)
        self.assertEqual(routes_for(normalize(frozen['request'])),routes_for(c))
        self.assertEqual(frozen['route_changes'],[])
        self.assertTrue(frozen['available_route_changes'])
        shared=import_options(export_options(retry)['document'])['config']
        self.assertTrue(shared['deep_search'])

    def test_explicit_windows_and_retrograde_choices_survive(self):
        raw=dict(target='Jupiter',sequences=['EMEJ'],transfer_direction='retrograde',
                 event_windows=[[d,d] for d in ['2044-07-10','2046-01-31','2046-05-23','2048-12-24']])
        p=plan(raw,Path('.'),deep=True)
        self.assertEqual(p['request']['event_windows'],raw['event_windows'])
        self.assertFalse(any(r['kind']=='Coast days' for r in p['route_changes']))
        for opts in routes_for(normalize(p['request']))[0]['branch_options']:
            self.assertTrue(all(not b[2] for b in opts))
        with self.assertRaises(ValueError):plan(raw,Path('.'),deep=True,expand='yes')

    def test_windows_cover_the_launch_range_without_a_tiny_final_job(self):
        spans=list(launch_windows(1000,1731))
        self.assertEqual(spans,[(1000,1731)])
        self.assertEqual(list(launch_windows(4,4)),[(4,4)])
        spans=list(launch_windows(0,3652.5))
        self.assertEqual(spans[0][0],0)
        self.assertEqual(spans[-1][1],3652.5)
        self.assertTrue(all(a[1]==b[0] for a,b in zip(spans,spans[1:])))

    def test_cpu_prefix_screen_matches_its_lambert_speeds_and_cancels(self):
        c=normalize(dict(target='Jupiter',sequences=['EMEJ'],min_c3=0,max_c3=100000,
                         launch_start='2030-01-01',launch_end='2031-01-01'))
        from dynamics import Model,lambert
        r=routes_for(c)[0];m=Model(r,c,CircularStates())
        a=c['launch_jd'][0];pairs=np.array([[a,a+180],[a+20,a+240]])
        durations,errors,valid,backend=bracket_grid(m,pairs,np.linspace(0,1,5),[[0,True],[0,True]],None,lambda:False)
        self.assertEqual(backend,'CPU')
        for i,j in np.argwhere(valid):
            t0,t1=pairs[i];t2=t1+durations[i,j]
            a,b,z=[m.ep.state(body,t) for body,t in zip(m.bodies,[t0,t1,t2])]
            _,incoming=lambert(a[:3],b[:3],t1-t0,[0,True])
            outgoing,_=lambert(b[:3],z[:3],t2-t1,[0,True])
            self.assertAlmostEqual(errors[i,j],np.linalg.norm(incoming-b[3:])-np.linalg.norm(outgoing-b[3:]),places=10)
        self.assertTrue(valid.any())
        with self.assertRaises(InterruptedError):
            bracket_grid(m,pairs,np.linspace(0,1,5),[[0,True],[0,True]],None,lambda:True)

    def test_deep_start_stages_the_old_run_and_preserves_its_configuration(self):
        from gui import App
        with tempfile.TemporaryDirectory() as folder,patch('gui.HERE',Path(folder)):
            app=App();root=app.folder('old');root.mkdir(parents=True)
            raw=dict(target='Jupiter',sequences=['EMEJ'],max_c3=35,max_dsm_kms=0,launch_start='2044-01-01',launch_end='2045-01-01')
            c=normalize(raw);r=routes_for(c)
            for file,data in [('request.json',raw),('run_manifest.json',dict(config=c,routes=r)),('results.json',dict(candidates=[],near_misses=[]))]:
                (root/file).write_text(json.dumps(data))
            child=Mock();child.poll.return_value=None
            with patch('gui.subprocess.Popen',return_value=child) as spawn:
                result=app.extensive_search('old',True,deep=True,expand=False)
            new=app.folder(result['run'])
            config=normalize(json.loads((new/'request.json').read_text()))
            self.assertTrue(config['deep_search'])
            self.assertEqual(config['max_c3'],35)
            self.assertEqual(config['max_dsm_kms'],0)
            self.assertEqual(json.loads((root/'request.json').read_text()),raw)
            self.assertIn('--local-search',spawn.call_args.args[0])
            self.assertTrue((new/'extensive_seed_results.json').exists())
