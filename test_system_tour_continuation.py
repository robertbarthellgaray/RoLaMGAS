"""Continuation must preserve history, exact boundary state and cumulative costs."""
import bootstrap  # noqa: F401
from pathlib import Path
import json,tempfile,unittest
from unittest.mock import patch
import numpy as np
from ephemeris import BODIES,DAY,atomic_json
from system_ops import normalize_options,coast_arc,write_solution,orbit_elements
from system_ops_continuation import read_parent,write_extended,digest,run

ID='0123456789ab'
class ContinuationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.old=self.root/'abcdef012345';self.new=self.root/'abcdef012346'
        self.start=2460000.;self.mu=BODIES['Neptune'][1];self.y=np.array([100000.,0,0,0,np.sqrt(self.mu/100000.),0])
        self.options=normalize_options(dict(parent='Neptune',duration_days=1,max_encounters=0,moon_ids=[],max_total_correction_mps=100),'Neptune')
        self.capture=dict(kind='planet_capture',body='Neptune',date='fixture',julian_date_tdb=self.start,position_km=self.y[:3].tolist(),delta_v_kms=[0,0,0],magnitude_mps=900.)
        tour=dict(arcs=[coast_arc(self.start,self.start+1,self.y,self.mu)],burns=[],encounters=[],correction_mps=20.)
        import system_ops
        system_ops._PARENT_AUDIT[0]='Neptune'
        write_solution(self.old,'Neptune',self.start,self.y,self.capture,tour,[],None,self.options,dict(candidate_id=ID),True)
        atomic_json(self.old/'source_candidate.json',dict(id=ID,bodies=['Earth','Neptune']));atomic_json(self.old/'source_config.json',{})
        self.report,self.rows,self.hashes=read_parent(self.old,ID)
        self.at=self.rows[-1,0];self.state=self.rows[-1,1:]
    def tearDown(self):self.temp.cleanup()
    def save(self,tour):
        return write_extended(self.new,self.old,self.report,self.rows,self.hashes,'Neptune',self.at,self.state,tour,[],None,self.options,dict(candidate_id=ID),True,lambda:False)
    def coast(self):return dict(arcs=[coast_arc(self.at,self.at+1,self.state,self.mu)],burns=[],encounters=[],attempts=[],correction_mps=0.)
    def test_coast_extension_retains_original_samples_and_one_capture(self):
        before={p.name:p.read_bytes() for p in self.old.iterdir() if p.is_file()};out=self.save(self.coast())
        for name in ('trajectory.csv','trajectory.xyzv'):self.assertTrue((self.new/name).read_bytes().startswith(before[name]))
        for name,data in before.items():self.assertEqual((self.old/name).read_bytes(),data)
        extended=np.loadtxt(self.new/'trajectory.csv',delimiter=',',skiprows=1)
        np.testing.assert_array_equal(extended[:len(self.rows)],self.rows)
        self.assertTrue(np.all(np.diff(extended[:,0])>0));self.assertEqual(out['end_jd_tdb'],self.start+2)
        self.assertEqual(len([b for b in out['burns'] if b['kind']=='planet_capture']),1)
        self.assertEqual(out['total_system_delta_v_mps'],920.)
        self.assertEqual(out['continuation']['additional_capture_burn_mps'],0.)
    def test_boundary_impulse_is_charged_and_history_is_not_modified(self):
        dv=np.array([0,.001,0]);post=self.state.copy();post[3:]+=dv
        burn=dict(kind='moon_targeting',body='Neptune',date='fixture',julian_date_tdb=self.at,position_km=post[:3].tolist(),delta_v_kms=dv.tolist(),magnitude_mps=1.)
        tour=dict(arcs=[coast_arc(self.at,self.at+1,post,self.mu)],burns=[burn],encounters=[],attempts=[],correction_mps=1.)
        out=self.save(tour);rows=np.loadtxt(self.new/'trajectory.csv',delimiter=',',skiprows=1)
        self.assertTrue((self.new/'trajectory.csv').read_bytes().startswith((self.old/'trajectory.csv').read_bytes()))
        self.assertGreater(rows[len(self.rows),0],self.at);self.assertEqual(out['total_correction_mps'],21.)
        self.assertEqual(out['total_system_delta_v_mps'],921.);self.assertTrue(out['numerical_validation_passed'])
    def test_unaccounted_boundary_velocity_reset_is_rejected(self):
        tour=self.coast();changed=self.state.copy();changed[3]+=.2;tour['arcs']=[coast_arc(self.at,self.at+1,changed,self.mu)]
        with self.assertRaisesRegex(ValueError,'join the saved'):self.save(tour)
    def test_invalid_or_changed_parent_rejected(self):
        with self.assertRaisesRegex(ValueError,'different candidate'):read_parent(self.old,'a'*12)
        with self.assertRaisesRegex(ValueError,'changed'):read_parent(self.old,ID,{'report.json':'wrong'})
        bad=dict(self.report,complete=False);atomic_json(self.old/'report.json',bad)
        with self.assertRaisesRegex(ValueError,'completed tour'):read_parent(self.old,ID)
    def test_budget_exhaustion_rejected_before_search_and_no_capture_called(self):
        request=dict(candidate_file=str(self.old/'source_candidate.json'),continuation_folder=str(self.old),cache='unused',options=dict(self.options,max_total_correction_mps=10.))
        with patch('system_ops.capture_state',side_effect=AssertionError('No second capture')):
            with self.assertRaisesRegex(ValueError,'already spent'):run(request,self.new,lambda *a,**kw:None,lambda:False)
    def test_run_starts_at_saved_state_and_uses_remaining_budget(self):
        seen={};request=dict(candidate_file=str(self.old/'source_candidate.json'),continuation_folder=str(self.old),cache='unused',options=self.options)
        def search(parent,start,state,moons,moon_state,options,*args):
            seen.update(start=start,state=state.copy(),budget=options['max_total_correction_mps']);return self.coast()
        with patch('system_ops.capture_state',side_effect=AssertionError('No second capture')),patch('system_ops.usable_moons',return_value=[]),patch('system_ops_ephemerides.load',return_value=(None,{})),patch('system_ops.search_tour',side_effect=search):
            out=run(request,self.new,lambda *a,**kw:None,lambda:False)
        self.assertEqual(seen['start'],self.at);np.testing.assert_array_equal(seen['state'],self.state)
        self.assertEqual(seen['budget'],80.);self.assertEqual(out['total_duration_days'],2.)

if __name__=='__main__':unittest.main()
