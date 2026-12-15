"""Offline regression tests for guided chemical and finite Moon searches."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from dynamics import Model
from extensive_search import plan, lunar_controls
from guided_search import (roots, LunarRetries, lunar_base, recall, remember,
                           arrival_bounds, solar_candidates)
from mission_search import normalize, routes_for, job_search, planned_jobs
from test_hard_c3_generation import CircularStates


class GuidedTests(unittest.TestCase):
    def test_find_other_roots_without_connecting_singularities(self):
        fn = lambda x:(x-2.21)*(x-18.9)
        np.testing.assert_allclose(list(roots(fn,0,25)),[2.21,18.9])
        self.assertEqual(list(roots(lambda x:-1 if x<1.244 else 1,0,2)),[])
        self.assertEqual(list(roots(lambda x:x-2,2,2)),[2.])
        with self.assertRaises(InterruptedError):list(roots(fn,0,25,cancel=lambda:True))

    def test_new_run_preserves_constraints_and_dsm_layout(self):
        c=normalize(dict(target='Saturn',sequences=['EMoEVEES'],min_c3=3,max_c3=25,
            max_dsm_kms=0,max_years=14,search_objective='time',
            arrival_date='2045-01-01',arrival_tolerance_days=2,minimum_altitude_km={'Earth':320}))
        p=plan(c,Path('.'),guided=True)
        retry=normalize(p['request'])
        self.assertEqual(p['changes']+p['added_sequences'],[])
        self.assertEqual([k for k in c if c[k]!=retry.get(k)],['seed','guided_search'])
        self.assertTrue(retry['guided_search'])
        self.assertEqual(routes_for(c),routes_for(retry))
        self.assertFalse(c['guided_search'])
        with self.assertRaises(ValueError):normalize(dict(guided_search='yes'))

    def test_repair_recenters_last_leg_and_preserves_moon_and_prior_burn(self):
        c=normalize(dict(target='Jupiter',sequences=['EdvMoEVEEJ'],guided_search=True))
        r=routes_for(c)[0]
        ref=dict(bodies=r['bodies'],dates_jd_tdb=[1,800,1000,1450,2200,3000],branches=[[0,True]]*5)
        m=SimpleNamespace(reference=ref,dates=np.array(ref['dates_jd_tdb'][2:],float),
            primary_dimension=10,dsm_legs=[0],constraints=c,cancel=lambda:False,
            solar=lambda b,t:np.zeros(6),trial=lambda x:dict(launch_date=1,dates=[1000,1450,2200,3000],
                arcs=[dict(arrival_velocity=np.ones(3)),{}]))
        controls=np.arange(14,dtype=float)
        retry=LunarRetries(m,r)
        with patch('guided_search.matches',return_value=[(700,np.ones(3),-2.),(660,np.ones(3),3.)]):
            [(trial,seed)]=retry.alternatives(controls)
            self.assertEqual(retry.alternatives(controls),[])
        self.assertEqual(trial.dates[-1],2860)
        self.assertEqual(trial.reference['dates_jd_tdb'][-1],2860)
        self.assertEqual(seed[9],0.)
        np.testing.assert_equal(seed[:9],controls[:9])
        np.testing.assert_equal(seed[10:],controls[10:])
        self.assertEqual(ref['dates_jd_tdb'][-1],3000)
        self.assertEqual(m.dates[-1],3000)
        c['guided_search']=False
        self.assertEqual(LunarRetries(m,r).alternatives(controls),[])

    def test_fixed_arrival_is_never_shifted(self):
        c=normalize(dict(target='Jupiter',sequences=['EJ'],arrival_date='2031-05-02'))
        date=c['arrival_window_jd'][0]
        self.assertEqual(arrival_bounds(c,routes_for(c)[0],date-400,date-400),(400,400))

    def test_available_but_unsuccessful_lunar_starters_do_not_block_fresh_search(self):
        from guided_search import lunar_starters
        ref=dict(branches=[[0,True]],dates_jd_tdb=[1,2])
        new=dict(ref,dates_jd_tdb=[1,3])
        def run(connected):
            return list(lunar_starters([ref],dict(guided_search=True),dict(id='EMoV'),
                        None,None,lambda:False,lambda msg:None,lambda:connected))
        with patch('guided_search.lunar_base',return_value=[ref,new]) as fresh:
            self.assertEqual(run(True),[(1,1,ref)])
            fresh.assert_not_called()
            self.assertEqual(run(False),[(1,1,ref),(2,2,new)])
            fresh.assert_called_once()

    def test_solar_child_reused_across_dsm_variants(self):
        c=normalize(dict(target='Saturn',sequences=['EMoEVEES','EdvMoEVEES']))
        a,b=routes_for(c)
        with tempfile.TemporaryDirectory() as folder,patch('mission_search.run') as run:
            root=Path(folder);child=root/'paired_source_EEVEES';child.mkdir()
            (child/'results.json').write_text(json.dumps(dict(candidates=[],near_misses=[])))
            for route in (a,b):self.assertEqual(lunar_base(c,route,None,root,lambda:False,lambda _:None),[])
            run.assert_not_called()

    def test_recalled_seeds_are_physical_dates_and_current_c3_is_rechecked(self):
        c=normalize(dict(target='Jupiter',sequences=['EJ'],max_c3=1e6,guided_search=True,
            max_arrival_vinf_kms=1000,max_years=100,launch_start='2030-01-01',launch_end='2031-01-01'))
        r=routes_for(c)[0];ep=CircularStates()
        q=Model(r,c,ep).evaluate([.4,.5],[[0,True]])
        q.update(status='passes_configured_patched_conic_screen')
        with tempfile.TemporaryDirectory() as folder,patch('mission_search.HERE',Path(folder)):
            old=Path(folder)/'runs'/'old';old.mkdir(parents=True)
            remember(old,[q],c)
            self.assertFalse(recall(old,['EJ']))
            [control]=recall(old.parent/'new',['EJ'])
            self.assertNotIn('segments',control)
            from community import record_variables
            edited=normalize(dict(c,launch_start='2029-01-01',max_c3=.000001))
            model=Model(r,edited,ep)
            x,branches=record_variables(control,model)
            self.assertNotAlmostEqual(x[0],.4)
            np.testing.assert_allclose(model.dates(x),q['dates_jd_tdb'])
            accepted,near=solar_candidates(model,[dict(x=x,branches=branches)],lambda:False,lambda _:None,catalog=[])
            self.assertFalse(accepted+near)

    def test_guided_job_returns_real_replayable_results(self):
        c=normalize(dict(target='Jupiter',sequences=['EJ'],guided_search=True,launch_start='2032-01-01',
            launch_end='2032-01-01',max_c3=1e5,max_arrival_vinf_kms=150,max_years=40))
        r=routes_for(c)[0];ep=CircularStates()
        job=next(planned_jobs(c,[r]))
        with patch('mission_search._WORKER_EP',ep),patch('guided_search.bundled_routes',return_value=[]):
            result=job_search(job)
        self.assertTrue(result['accepted'])
        m=Model(r,c,ep)
        for q in result['accepted']:
            self.assertTrue(m.accepted(m.evaluate(q['x'],q['branches'])))

    def test_lunar_memory_does_not_keep_previews_or_failed_controls(self):
        c=normalize(dict(target='Jupiter',sequences=['EMoEVEEJ'],guided_search=True))
        r=routes_for(c)[0]
        ref=dict(bodies=r['bodies'],dates_jd_tdb=[1,800,1000,1450,2200,3000],branches=[[0,True]]*5)
        q=dict(sequence=r['id'],status='passes_screening',dates_jd_tdb=[1,799,800,1000,1450,2200,3000],
            branches=ref['branches'],lunar_departure=dict(numerical_audit=dict(passed=True),reference=ref,
            model_kind='lunar_earth_pair',controls=[0.]*10,dsm_legs=[],arcs=['large']))
        with tempfile.TemporaryDirectory() as folder,patch('mission_search.HERE',Path(folder)):
            old=Path(folder)/'runs'/'old';old.mkdir(parents=True)
            remember(old,[dict(q,status='near_miss'),q],c)
            items=recall(old.parent/'new',[r['id']])
            self.assertEqual(len(items),1)
            self.assertNotIn('arcs',items[0]['lunar_departure'])
            (old/'guided_lunar_sources.json').write_text(json.dumps(items))
            self.assertEqual(len(lunar_controls(old,ref,[],paired=True)),1)
            self.assertEqual(lunar_controls(old,ref,[],paired=False),[])


if __name__=='__main__':
    unittest.main()
