"""Hard-bound enforcement and reversible prefix branches at real patch exits."""
import bootstrap  # noqa
import copy,json,math,shutil,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from ephemeris import BODIES,DAY,atomic_json
import system_ops as s
from system_ops_limits import check_state,audit
from system_ops_truncate import truncate
from system_ops_continuation import read_parent,digest


class LimitsTests(unittest.TestCase):
    def test_optional_finite_bounds(self):
        for value in (None,''):
            o=s.normalize_options(dict(max_inclination_deg=value,max_apoapsis_km=value),'Uranus')
            self.assertIsNone(o['max_inclination_deg']);self.assertIsNone(o['max_apoapsis_km'])
        for key,values in [('max_inclination_deg',[-1,181,float('nan'),True,[]]),('max_apoapsis_km',[0,-1,float('inf'),True,{}])]:
            for value in values:
                with self.subTest(key=key,value=value),self.assertRaises(ValueError):s.normalize_options({key:value},'Uranus')

    def test_actual_inclination_and_radius_in_selected_plane(self):
        mu=BODIES['Uranus'][1];r=3e6;v=math.sqrt(mu/r);a=math.radians(17.98)
        y=np.array([r,0,0,0,v*math.cos(a),v*math.sin(a)])
        options=dict(_reference_pole=[0,0,1],max_inclination_deg=18,max_apoapsis_km=3e6)
        check_state(y,'Uranus',options)
        y[4:]=[v*math.cos(.5),v*math.sin(.5)]
        with self.assertRaisesRegex(ValueError,'inclination exceeds hard maximum'):check_state(y,'Uranus',options)
        with self.assertRaisesRegex(ValueError,'apoapsis exceeds hard maximum'):check_state(y,'Uranus',dict(options,max_inclination_deg=None,max_apoapsis_km=2e6))
        # The same physical orbit is retrograde to the opposite pole.
        with self.assertRaisesRegex(ValueError,'inclination'):check_state(y,'Uranus',dict(options,_reference_pole=[0,0,-1]))

    def test_starting_state_rejected_before_gpu_or_search(self):
        y=np.array([1e6,0,0,0,0,math.sqrt(BODIES['Uranus'][1]/1e6)])
        o=s.normalize_options(dict(max_inclination_deg=18,_reference_pole=[0,0,1],_reference_name='test'),'Uranus')
        with patch('system_ops_batch.CoastBatch',side_effect=AssertionError('Must reject before GPU allocation')):
            with self.assertRaisesRegex(ValueError,'Starting orbit'):s.search_tour('Uranus',2460000,y,[],None,o)

    def test_moon_exit_and_post_burn_checked_but_transient_excluded(self):
        mu=BODIES['Uranus'][1];y=np.array([1e6,0,0,0,math.sqrt(mu/1e6),0])
        bad=y.copy();bad[4:]=[0,math.sqrt(mu/1e6)]
        o=dict(_reference_pole=[0,0,1],max_inclination_deg=18,max_apoapsis_km=2e6)
        arc=dict(start=0,end=1,kind='moon',state=lambda t:y if t==1 else bad)
        self.assertTrue(audit([arc],'Uranus',o)['passed'])
        arc['state']=lambda t:bad
        self.assertFalse(audit([arc],'Uranus',o)['passed'])
        arc['kind']='coast';arc['state']=lambda t:bad if t==0 else y
        self.assertFalse(audit([arc],'Uranus',o)['passed'])


class TruncateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from test_system_ops import circular_moon_fixture
        cls.fixture=circular_moon_fixture();start,y,apo,at,enc,moon,fn=cls.fixture
        o=s.normalize_options(dict(correction_cap_mps=150),'Jupiter')
        cls.trial=s.finite_encounter('Jupiter',apo,at,enc,moon,fn,o,math.pi)

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.old=self.root/'abcdef012345';self.new=self.root/'abcdef012346'
        start,y,apo,at,enc,moon,fn=self.fixture;t=copy.copy(self.trial);mu=BODIES['Jupiter'][1]
        self.cut=t['end_jd'];self.state=t['end_state'];dv=np.array([.001,0,0]);post=self.state.copy();post[3:]+=dv
        future=dict(kind='moon_targeting',body='Jupiter',julian_date_tdb=self.cut,date='fixture',position_km=post[:3].tolist(),delta_v_kms=dv.tolist(),magnitude_mps=1.,incoming_state_km_kms=self.state.tolist(),outgoing_state_km_kms=post.tolist())
        arcs=[s.coast_arc(start,apo,y,mu)]+t['arcs']+[s.coast_arc(self.cut,start+120,post,mu)]
        later=dict(t['encounter'],julian_date_tdb=start+119,entry_jd_tdb=start+119,exit_jd_tdb=start+119,date='later')
        tour=dict(arcs=arcs,burns=t['burns']+[future],encounters=[t['encounter'],later],correction_mps=t['correction_mps']+1)
        capture=dict(kind='planet_capture',body='Jupiter',julian_date_tdb=start,date='fixture',position_km=y[:3].tolist(),delta_v_kms=[0,0,0],magnitude_mps=1200.,outgoing_state_km_kms=y.tolist())
        self.o=s.normalize_options(dict(duration_days=120,_reference_pole=[0,0,1],_reference_name='fixture'),'Jupiter');s._PARENT_AUDIT[0]='Jupiter'
        s.write_solution(self.old,'Jupiter',start,y,capture,tour,[],None,self.o,dict(candidate_id='0123456789ab'),True)
        atomic_json(self.old/'source_candidate.json',dict(id='0123456789ab',bodies=['Earth','Jupiter']));atomic_json(self.old/'source_config.json',{})

    def tearDown(self):self.temp.cleanup()

    def test_remove_boundary_burn_keep_physical_moon_exit_and_original_bytes(self):
        original={p.name:p.read_bytes() for p in self.old.iterdir()};report=truncate(self.old,self.new,1,'0123456789ab')
        saved,rows,_=read_parent(self.new,'0123456789ab');np.testing.assert_allclose(rows[-1,1:],self.state,atol=5.1e-11)
        self.assertEqual(rows[-1,0],self.cut);self.assertEqual(saved['count'],1)
        self.assertAlmostEqual(saved['total_correction_mps'],self.trial['correction_mps'],places=8)
        self.assertEqual(saved['truncation']['removed_encounters'],1)
        for name,data in original.items():self.assertEqual(data,(self.old/name).read_bytes())
        for name in ('trajectory.csv','trajectory.xyzv'):
            a=(self.old/name).read_bytes().splitlines();b=(self.new/name).read_bytes().splitlines()
            self.assertEqual(a[:len(b)-1],b[:-1])
        preview=json.loads((self.new/'preview.json').read_text())
        self.assertLessEqual(max(p['end_jd_tdb'] for p in preview['paths']),self.cut)
        self.assertTrue(all(b['julian_date_tdb']<self.cut for b in saved['burns']))

    def test_undo_all_retains_one_capture_and_resumable_state(self):
        report=truncate(self.old,self.new,0,'0123456789ab');_,rows,_=read_parent(self.new,'0123456789ab')
        self.assertEqual(report['count'],0);self.assertEqual(len(report['burns']),1);self.assertEqual(report['total_correction_mps'],0)
        self.assertEqual(len(rows),2);self.assertTrue(report['numerical_validation_passed'])

    def test_invalid_index_identity_and_existing_output_rejected(self):
        for n in (-1,3,True,1.5,None):
            with self.subTest(n=n),self.assertRaises(ValueError):truncate(self.old,self.new,n)
        with self.assertRaisesRegex(ValueError,'different candidate'):truncate(self.old,self.new,1,'bad')
        with self.assertRaisesRegex(ValueError,'changed'):truncate(self.old,self.new,1,expected={'report.json':'changed'})
        with self.assertRaisesRegex(ValueError,'unused branch'):truncate(self.old,self.old,1)

    def test_branch_continues_at_cut_without_new_capture(self):
        truncate(self.old,self.new,1,'0123456789ab')
        from system_ops_continuation import run
        from arrival_geometry import unit
        o=dict(self.o,duration_days=1,max_encounters=0,moon_ids=[],correction_budget_scope='additional_leg',max_total_correction_mps=10,max_apoapsis_km=2e7)
        seen={}
        def search(parent,start,y,*args):
            seen.update(start=start,state=y.copy());return dict(arcs=[s.coast_arc(start,start+1,y,BODIES[parent][1])],burns=[],encounters=[],attempts=[],counters={},correction_mps=0.)
        request=dict(candidate_file=str(self.new/'source_candidate.json'),continuation_folder=str(self.new),cache='unused',options=o)
        with patch('system_ops.capture_state',side_effect=AssertionError('No new capture')),patch('system_ops.usable_moons',return_value=[]),patch('system_ops_ephemerides.load',return_value=(None,{})),patch('system_ops.search_tour',side_effect=search):
            result=run(request,self.root/'extension',lambda *a,**k:None,lambda:False)
        self.assertEqual(seen['start'],self.cut);np.testing.assert_allclose(seen['state'],self.state,atol=5.1e-11)
        self.assertEqual(result['count'],1);self.assertTrue(result['leg_limits']['passed'])
        self.assertEqual(result['leg_limits']['start_jd_tdb'],self.cut)
        self.assertTrue((self.root/'extension/trajectory.xyzv').read_bytes().startswith((self.new/'trajectory.xyzv').read_bytes()))

    def test_api_new_branch_and_path_validation(self):
        from gui import App
        with patch('gui.HERE',self.root),patch('gui.ensure_data'):
            app=App();base=app.folder('fixture')/'system_ops'/'0123456789ab';base.mkdir(parents=True)
            shutil.copytree(self.old,base/self.old.name);atomic_json(base/self.old.name/'status.json',dict(state='finished',started_unix=1))
            reply=app.truncate_system_ops('fixture','0123456789ab',self.old.name,1)
            self.assertNotEqual(reply['job'],self.old.name);self.assertEqual(reply['report']['count'],1);self.assertEqual(reply['state'],'finished')
            for n in (-1,3,True):
                with self.assertRaises(ValueError):app.truncate_system_ops('fixture','0123456789ab',self.old.name,n)
            with self.assertRaises(ValueError):app.truncate_system_ops('fixture','0123456789ab','../bad',1)


if __name__=='__main__':unittest.main()
