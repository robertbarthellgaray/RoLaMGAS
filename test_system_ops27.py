import math,json,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from ephemeris import BODIES,DAY,JD0,atomic_json
import system_ops as s
from system_disposal import plan,audit
from planet_moon_patch import compact_vectors

class DisposalTests(unittest.TestCase):
 def state(self,rp=95000.,ra=1340000.):
  mu=BODIES['Uranus'][1]
  return np.array([rp,0,0,0,math.sqrt(mu*(2/rp-2/(rp+ra))),0])
 def test_next_apo_burn_then_inbound_interface_not_planet_teleport(self):
  y=self.state();tour=plan('Uranus',2460000.,y,dict(burn_cap_mps=500),100)
  self.assertTrue(audit('Uranus',tour['arcs'],tour['disposal']))
  self.assertEqual(len(tour['burns']),1);self.assertEqual(tour['burns'][0]['kind'],'planet_disposal')
  b=tour['burns'][0];self.assertLess(b['magnitude_mps'],500)
  np.testing.assert_allclose(np.array(b['outgoing_state_km_kms'])[3:]-np.array(b['incoming_state_km_kms'])[3:],b['delta_v_kms'],atol=1e-12)
  self.assertAlmostEqual(tour['disposal']['actual_periapsis_radius_km'],BODIES['Uranus'][2],places=6)
  self.assertLess(tour['disposal']['entry_radial_speed_kms'],0)
  self.assertLess(tour['disposal']['independent_replay_position_error_km'],.1)
 def test_disposal_cap_horizon_and_bad_settings_are_enforced(self):
  with self.assertRaisesRegex(ValueError,'above the'):plan('Uranus',2460000.,self.state(),dict(burn_cap_mps=1),100)
  with self.assertRaisesRegex(ValueError,'outside the tour duration'):plan('Uranus',2460000.,self.state(),{},1)
  with self.assertRaises(ValueError):plan('Uranus',2460000.,self.state(),dict(periapsis_altitude_km=200),100)
 def test_saved_branch_preserved_and_intentional_entry_distinguished(self):
  from system_ops_continuation import read_parent,write_extended
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);old=root/'abcdef012345';out=root/'abcdef012346';start=2460000.;y=self.state()
   o=s.normalize_options(dict(duration_days=1,max_encounters=0,moon_ids=[]),'Uranus');s.set_reference('Uranus',start,o);s._PARENT_AUDIT[0]='Uranus'
   capture=dict(kind='planet_capture',body='Uranus',date='fixture',julian_date_tdb=start,position_km=y[:3].tolist(),delta_v_kms=[0,0,0],magnitude_mps=1250.)
   original=dict(arcs=[s.coast_arc(start,start+1,y,BODIES['Uranus'][1])],burns=[],encounters=[],correction_mps=0.)
   s.write_solution(old,'Uranus',start,y,capture,original,[],None,o,dict(candidate_id='0123456789ab'),True)
   rep,rows,hashes=read_parent(old);prefix=(old/'trajectory.xyzv').read_bytes()
   tour=plan('Uranus',rows[-1,0],rows[-1,1:],dict(burn_cap_mps=500),100);o['duration_days']=tour['arcs'][-1]['end']-rows[-1,0]
   final=write_extended(out,old,rep,rows,hashes,'Uranus',rows[-1,0],rows[-1,1:],tour,[],None,o,rep['source'],True,lambda:False)
   self.assertTrue(final['numerical_validation_passed']);self.assertTrue(final['passes_intentional_entry_check']);self.assertFalse(final['passes_planet_floor'])
   self.assertTrue(final['disposal']['completed']);self.assertTrue((out/'trajectory.xyzv').read_bytes().startswith(prefix));self.assertEqual((old/'trajectory.xyzv').read_bytes(),prefix)
   self.assertEqual(sum(b['kind']=='planet_capture' for b in final['burns']),1)
   self.assertEqual(final['total_system_delta_v_mps'],1250+tour['correction_mps'])
 def test_lower_periapsis_goal_does_not_relax_planet_floor(self):
  from system_ops_resonance import useful
  o=s.normalize_options(dict(tour_objective='lower_periapsis'),'Uranus');self.assertEqual(o['tour_objective'],'lower_periapsis')
  before=dict(apoapsis_km=1e6,periapsis_km=95000.);after=dict(apoapsis_km=1.1e6,periapsis_km=80000.)
  self.assertTrue(useful(before,after,'lower_periapsis'));self.assertFalse(useful(after,before,'lower_periapsis'))
  self.assertFalse(s._safe_parent(s.coast_arc(2460000.,2460010.,self.state(25000.),BODIES['Uranus'][1]),'Uranus'))
 def test_disposal_remains_visible_but_accidental_planet_impact_is_rejected(self):
  from system_tour_index import TourIndex
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);cid='0123456789ab';p=root/'fixture'/'system_ops'/cid/'abcdef012345';p.mkdir(parents=True)
   atomic_json(p/'status.json',dict(state='finished'));atomic_json(p/'source_candidate.json',dict(id=cid))
   report=dict(complete=True,numerical_validation_passed=True,passes_moon_altitude_floor=True,passes_planet_floor=False,count=46,disposal=dict(completed=True),passes_intentional_entry_check=True)
   atomic_json(p/'report.json',report);index=TourIndex(root);self.assertEqual(index.summary(cid)['validated'],1);self.assertTrue(index.summary(cid)['best']['ends_in_atmosphere'])
   report['passes_intentional_entry_check']=False;atomic_json(p/'report.json',report);index.updated=0
   self.assertEqual(index.summary(cid)['validated'],0)

class PlaybackTests(unittest.TestCase):
 def test_long_patch_thins_quickly_retains_encounter_and_checked_error(self):
  from scipy.interpolate import CubicHermiteSpline
  # Multi-year Ariel-like periodic motion, dense source remains the truth.
  period=2.52*DAY;r=191000.;n=2*math.pi/period
  dates=JD0+np.arange(0,5*365.25,1/48);seconds=(dates-JD0)*DAY
  values=np.c_[r*np.cos(n*seconds),r*np.sin(n*seconds),np.zeros(len(seconds)),-r*n*np.sin(n*seconds),r*n*np.cos(n*seconds),np.zeros(len(seconds))]
  event=dates[len(dates)//3];started=time.perf_counter();progress=[]
  kept,out,info=compact_vectors(dates,values,dates[len(dates)//2],5.,.001,.25,progress=lambda *args:progress.append(args),retain_dates=[event])
  elapsed=time.perf_counter()-started
  self.assertIn(event,kept);self.assertLess(len(kept),len(dates)/2);self.assertTrue(progress)
  ref=CubicHermiteSpline(seconds,values[:,:3],values[:,3:]);trial=CubicHermiteSpline((kept-JD0)*DAY,out[:,:3],out[:,3:])
  check=seconds[:-1]+.37*np.diff(seconds)
  self.assertLess(np.max(np.linalg.norm(trial(check)-ref(check),axis=1)),5.01)
  self.assertLess(np.max(np.linalg.norm(trial(check,1)-ref(check,1),axis=1)),.001001)
  print(f'5-year Ariel playback: {len(dates):,} -> {len(kept):,} samples in {elapsed:.2f} s')
 def test_compression_can_be_cancelled(self):
  with self.assertRaises(InterruptedError):compact_vectors(np.array([JD0,JD0+1,JD0+2]),np.zeros((3,6)),JD0,cancel=lambda:True)
 def test_patch_profile_is_validated(self):
  from system_ops_export import validate_options
  self.assertEqual(validate_options(dict(patch_profile='all_moons_low_res'),'Uranus')['patch_profile'],'all_moons_low_res')
  with self.assertRaises(ValueError):validate_options(dict(patch_profile='nope'),'Uranus')

class NewApiTests(unittest.TestCase):
 def setUp(self):
  from test_system_tour_api import ExtendedApiTests
  self.fixture=ExtendedApiTests();self.fixture.setUp();self.fixture.parent()
 def tearDown(self):self.fixture.tearDown()
 def test_disposal_request_snapshots_parent_and_separate_burn_cap(self):
  from test_system_ops_api import ID,JOB
  f=self.fixture
  with patch('gui.subprocess.Popen',return_value=f.process()):
   result=f.app.start_system_ops('fixture',ID,dict(duration_days=100,max_total_correction_mps=20,correction_budget_scope='additional_leg'),JOB,dict(burn_cap_mps=350))
  request=json.loads((f.run/result['file_base']/'request.json').read_text())
  self.assertEqual(request['disposal_options']['burn_cap_mps'],350)
  self.assertEqual(Path(request['continuation_folder']).name,JOB)
  with self.assertRaisesRegex(ValueError,'saved tour'):f.app.start_system_ops('fixture',ID,{},None,{})
 def test_stop_package_signals_worker_and_keeps_saved_tour(self):
  from test_system_ops_api import ID,JOB
  f=self.fixture;f.module.usable_moons=lambda parent:[]
  with patch('gui.subprocess.Popen',return_value=f.process()):
   status=f.app.package_system_ops('fixture',ID,JOB,dict(patch_planet=False,moon_ids=[]))
  result=f.app.stop_system_package('fixture',ID,JOB,status['export'])
  self.assertTrue((f.run/status['file_base']/'stop.request').exists())
  self.assertTrue((f.run/'system_ops'/ID/JOB/'trajectory.xyzv').is_file())
  self.assertIn(result['state'],('stopping','stopped'))
  for _ in range(50):
   if json.loads((f.run/status['file_base']/'status.json').read_text())['state']=='stopped':break
   time.sleep(.02)

if __name__=='__main__':unittest.main()
