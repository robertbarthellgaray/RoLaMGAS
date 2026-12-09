"""Numerical CPU/CUDA agreement on branches, DSMs, burns and hard bounds."""
import unittest
from unittest.mock import patch
import numpy as np
from scipy.interpolate import CubicHermiteSpline
from dynamics import Model,lambert
from ephemeris import AU,DAY,JD0,MU_SUN
from mission_search import normalize,routes_for
from chemical_gpu import ChemicalGPU,evaluate_batch,screening


class PlanetStates:
    def __init__(self):
        self.splines={}
        t=np.arange(10950.,26000.,.5)*DAY
        for i,(body,radius) in enumerate(dict(Earth=1.,Venus=.723,Mercury=.387,Mars=1.524,Jupiter=5.2,Saturn=9.54,Uranus=19.2,Neptune=30.).items()):
            r=radius*AU;w=np.sqrt(MU_SUN/r**3);a=.7*i+t*w;z=.02*np.sin(.3*a)
            positions=np.column_stack([r*np.cos(a),r*np.sin(a),r*z]);velocities=np.column_stack([-r*w*np.sin(a),r*w*np.cos(a),r*.006*w*np.cos(.3*a)])
            self.splines[body]=CubicHermiteSpline(t,positions,velocities,extrapolate=False)
    def state(self,body,date):
        t=(date-JD0)*DAY;s=self.splines[body]
        if not s.x[0]<=t<=s.x[-1]:raise ValueError('coverage')
        return np.r_[s(t),s(t,1)]


class ChemicalGPUChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:cls.gpu=ChemicalGPU()
        except (RuntimeError,OSError) as exc:raise unittest.SkipTest(str(exc))
        cls.ep=PlanetStates()
    @classmethod
    def tearDownClass(cls):cls.gpu.close()
    def model(self,sequence='EVEEJ',**options):
        target={'J':'Jupiter','U':'Uranus','S':'Saturn','M':'Mars','N':'Neptune','E':'Earth'}[sequence[-1]]
        c=normalize(dict(target=target,sequences=[sequence],launch_start='2030-01-01',launch_end='2035-01-01',max_c3=10000,max_venus_c3=None,max_years=40,**options))
        return Model(routes_for(c)[0],c,self.ep)
    def compare(self,model,x,branches):
        result=evaluate_batch(self.gpu,model,x,branches)
        expected=np.array([model.residual(row,branches) for row in x]);good=result['status']==0
        self.assertTrue(np.allclose(result['residuals'][good],expected[good],atol=3e-7,rtol=3e-7),f'max residual error {np.max(np.abs(result["residuals"][good]-expected[good])) if good.any() else "none"}')
        # Out-of-bounds chains are deliberately pruned before later Lambert solves.
        self.assertTrue(np.all(np.max(np.abs(expected[result['status']==1]),axis=1)>=1e5))
        self.assertTrue(np.all([not model.c3_in_bounds(model.launch_c3(row,branches)) for row in x[result['status']==2]]))
        return result
    def test_random_multi_revolution_and_retrograde_chains(self):
        rng=np.random.default_rng(712)
        for seq in ('EVEEJ','EVEES','EJU','EMJN'):
            model=self.model(seq);x=rng.uniform(.01,.99,(128,model.dimension))
            for m in (0,1,2):
                for low in (True,False):
                    for prograde in (True,False):
                        branch=[[m,low,prograde]]+[[0,True,prograde]]*(model.n-2)
                        with self.subTest(sequence=seq,M=m,low=low,prograde=prograde):self.compare(model,x,branch)
    def test_designed_dsms_and_powered_flyby_scoring(self):
        rng=np.random.default_rng(713)
        for seq in ('EdvEJ','EVdvEEJ','EdvM'):
            for powered in (False,True):
                model=self.model(seq,powered_flybys=powered);x=rng.uniform(.1,.9,(40,model.dimension))
                for j in range(len(model.dsm_legs)):x[:,model.n+4*j+1:model.n+4*j+4]=rng.uniform(.47,.53,(len(x),3))
                with self.subTest(sequence=seq,powered=powered):self.compare(model,x,[[0,True]]*(model.n-1))
    def test_c3_bounds_and_missing_branch_are_not_fatal(self):
        model=self.model('EVEEJ');model.config.update(min_c3=10,effective_min_c3=10,max_c3=18)
        x=np.random.default_rng(714).uniform(.01,.99,(128,model.dimension))
        result=self.compare(model,x,[[0,True]]*(model.n-1));self.assertGreater(np.count_nonzero(result['status']==2),0)
        result=self.compare(model,x,[[20,True]]*(model.n-1));self.assertTrue(np.all(result['status']==1))
    def test_historical_connected_reconstructions(self):
        from proposal_replays import references
        from test_proposal_reconstructions import EventStates
        from pathlib import Path
        import json
        for row in references():
            q=row['record']
            c=normalize(json.loads((Path(__file__).parent/'examples'/('reconstructed_'+row['source_proposal_id']+'.json')).read_text(encoding='utf-8')))
            route=routes_for(c)[0]
            model=Model(route,c,EventStates(row['reference_events']))
            # Use exact stored JDs; printed dates can round sub-second epochs.
            model.config['event_windows_jd']=[[t,t] for t in q['dates_jd_tdb']]
            from community import record_variables
            x,branches=record_variables(q,model)
            with self.subTest(name=row['name']):self.compare(model,np.array([x]),branches)

    def test_small_body_turnaround_is_an_explicit_impulse(self):
        base=self.model('EM');base.ep.splines['Test rock']=base.ep.splines['Venus']
        route=dict(id='EXM',bodies=['Earth','Test rock','Mars'],leg_days=[[100,500],[100,800]],dsm_legs=[])
        model=Model(route,base.config,base.ep)
        self.compare(model,np.random.default_rng(715).uniform(.1,.9,(64,3)),[[0,True]]*2)

    def test_job_search_uses_gpu_ranking_and_same_refinement_starts(self):
        import mission_search
        model=self.model('EVEEJ');config=dict(model.config,historical_mission_seeds=False,earth_return_seeds=False,mercury_resonant_seeds=False,max_nfev=1)
        starts={};results={}
        for mode in ('cpu','gpu'):
            calls=[]
            def refine(model,x,branch,**options):calls.append(np.array(x));return None
            with patch.object(mission_search,'_WORKER_EP',self.ep),patch.object(mission_search,'_PROGRESS_QUEUE',None),patch('earth_return_seeds.seed_departures',return_value=([],{})),patch('historical_seeds.seed_missions',return_value=([],{'missions':[]})),patch('resonant_shooting_seeds.seed_venus_returns',return_value=([],{})),patch('cost_refinement.feasibility_refine',side_effect=refine):
                results[mode]=mission_search.job_search((model.route,dict(config,chemical_backend=mode),[[0,True]]*(model.n-1),716,384,4,'gpu-test'))
            starts[mode]=np.array(calls)
        self.assertEqual(results['gpu']['chemical_backend']['backend'],'gpu')
        self.assertEqual(results['cpu']['valid_random_evaluations'],results['gpu']['valid_random_evaluations'])
        np.testing.assert_allclose(starts['cpu'],starts['gpu'],atol=1e-12)


class BackendSelection(unittest.TestCase):
    def test_frozen_cli_preserves_importable_process_worker_names(self):
        import rolamgas,mission_search,pickle
        from unittest.mock import Mock
        module=Mock();module.main.return_value='dispatched'
        with patch('app_paths.ensure_data'),patch('sys.argv',['RoLaMGAS','--rolamgas-module','mission_search','list']),patch('importlib.import_module',return_value=module),patch('runpy.run_module') as runpy:
            self.assertEqual(rolamgas.main(),'dispatched');runpy.assert_not_called()
        self.assertIs(pickle.loads(pickle.dumps(mission_search.worker_initialize)),mission_search.worker_initialize)

    def test_cpu_and_extension_never_require_cuda(self):
        model=type('Model',(),dict(config={'chemical_backend':'cpu'}))()
        self.assertIsNone(screening(model,[],[])[0])
        model.config['chemical_backend']='gpu';model.extension=True
        self.assertIn('Frozen-prefix',screening(model,[],[])[1]['reason'])
    def test_missing_gpu_falls_back_visibly(self):
        model=type('Model',(),dict(config={'chemical_backend':'gpu'},extension=None))()
        with patch('chemical_gpu._GPU',None),patch('chemical_gpu._GPU_ERROR',None),patch('chemical_gpu.ChemicalGPU',side_effect=RuntimeError('No CUDA driver')):
            result,report=screening(model,[1],[])
        self.assertIsNone(result);self.assertEqual(report['backend'],'cpu');self.assertIn('No CUDA driver',report['reason'])
    def test_configuration_rejects_unknown_backend(self):
        with self.assertRaisesRegex(ValueError,'Chemical backend'):normalize({'chemical_backend':'magic'})

if __name__=='__main__':unittest.main()
