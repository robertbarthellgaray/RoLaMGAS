import unittest,math,tempfile,json,copy
from pathlib import Path
from unittest.mock import patch
import numpy as np
import system_ops as s
from ephemeris import atomic_json,BODIES
from system_moon_capture import opportunity,run as insert
from system_plan_history import list_rows,run as restore

class PlannerTests(unittest.TestCase):
 def test_automatic_mode_ignores_manual_constraints_and_selects_its_moons(self):
  opts=s.normalize_options(dict(planner_mode='automatic',automatic_goal='moon_capture',priority_moon_id='504',
      duration_days=1250,moon_capture_altitude_km=25,moon_ids=['503','504'],focus_moon_id='503',
      max_inclination_deg=2,max_apoapsis_km=1,correction_cap_mps=120,max_total_correction_mps=0,
      allow_periapsis_raise=False,capture_periapsis_altitude_km='invalid hidden input'),'Jupiter')
  self.assertEqual(opts['planner_mode'],'automatic');self.assertEqual(opts['tour_objective'],'moon_capture')
  self.assertEqual(set(opts['moon_ids']),{'501','502','503','504'});self.assertIsNone(opts['focus_moon_id'])
  self.assertIsNone(opts['max_inclination_deg']);self.assertIsNone(opts['max_apoapsis_km'])
  self.assertTrue(opts['allow_periapsis_raise']);self.assertEqual(opts['correction_cap_mps'],100)
  self.assertEqual(opts['reference_moon_id'],'504');self.assertEqual(opts['duration_days'],1250)
  self.assertEqual(opts['min_moon_altitude_km'],25)
  self.assertLessEqual(opts['capture_burn_cap_mps'],-math.log(.5)*9.80665*318)
 def test_manual_mode_keeps_explicit_controls(self):
  opts=s.normalize_options(dict(planner_mode='manual',automatic_goal='moon_capture',max_inclination_deg=2,
      correction_cap_mps=120,moon_ids=['503','504'],allow_periapsis_raise=False),'Jupiter')
  self.assertEqual(opts['automatic_goal'],'manual');self.assertEqual(opts['max_inclination_deg'],2)
  self.assertEqual(opts['correction_cap_mps'],120);self.assertEqual(opts['moon_ids'],['503','504'])
  self.assertFalse(opts['allow_periapsis_raise'])
 def test_internal_branch_keeps_its_remaining_budget_and_encounter_limit(self):
  opts=s.normalize_options(dict(planner_mode='automatic',automatic_goal='encounters'),'Jupiter')
  opts.update(max_total_correction_mps=17,max_encounters=1,duration_days=90,correction_budget_scope='additional_leg')
  nested=s.normalize_options(opts,'Jupiter',planner_defaults=False)
  self.assertEqual(nested['max_total_correction_mps'],17);self.assertEqual(nested['max_encounters'],1)
  self.assertEqual(nested['duration_days'],90);self.assertEqual(nested['correction_budget_scope'],'additional_leg')
 def test_automatic_plane_preference_is_soft_and_anchored_to_original_capture(self):
  from system_ops_limits import bind_automatic_inclination,check_state,automatic_plane_cost
  mu=BODIES['Jupiter'][1]
  def state(angle):
   a=math.radians(angle);return np.array([1e6,0,0,0,math.sqrt(mu/1e6)*math.cos(a),math.sqrt(mu/1e6)*math.sin(a)])
  opts=s.normalize_options(dict(planner_mode='automatic',automatic_goal='encounters'),'Jupiter');opts['_reference_pole']=[0,0,1]
  bind_automatic_inclination(state(2.5),'Jupiter',opts)
  self.assertIsNone(opts['max_inclination_deg']);check_state(state(30),'Jupiter',opts)
  cost=lambda angle,settings:automatic_plane_cost(s.orbit_elements(state(angle),mu,np.array([0,0,1])),settings)
  self.assertEqual(cost(2,opts),0);self.assertGreater(cost(30,opts),cost(5,opts))
  nested=s.normalize_options(opts,'Jupiter',planner_defaults=False);bind_automatic_inclination(state(15),'Jupiter',nested)
  self.assertAlmostEqual(cost(30,nested),cost(30,opts));self.assertAlmostEqual(nested['_automatic_inclination_start_deg'],2.5)
  resumed=s.normalize_options(opts,'Jupiter');resumed['_reference_pole']=[0,0,1]
  bind_automatic_inclination(state(15),'Jupiter',resumed,original_state=state(2.5))
  self.assertAlmostEqual(cost(30,resumed),cost(30,opts));self.assertIsNone(resumed['max_inclination_deg'])
 def test_legacy_automatic_limits_are_ignored_including_internal_branches(self):
  legacy=dict(planner_mode='automatic',automatic_goal='encounters',max_inclination_deg=1,
      max_encounter_inclination_change_deg=0,automatic_max_inclination_deg=3,automatic_inclination_growth_deg=0)
  for internal in (False,True):
   opts=s.normalize_options(legacy,'Jupiter',planner_defaults=not internal)
   self.assertIsNone(opts['max_inclination_deg']);self.assertIsNone(opts['max_encounter_inclination_change_deg'])
   self.assertNotIn('automatic_max_inclination_deg',opts);self.assertNotIn('automatic_inclination_growth_deg',opts)
 def test_automatic_uses_close_altitudes_instead_of_soi_fraction_passes(self):
  opts=s.normalize_options(dict(planner_mode='automatic',automatic_goal='moon_capture',priority_moon_id='504',moon_capture_altitude_km=25),'Jupiter')
  self.assertEqual(s.encounter_altitudes(dict(id='504',radius_km=2410),50000,opts),[25])
 def test_moon_altitude_and_planet_radius_are_distinct_objectives(self):
  opts=s.normalize_options(dict(planner_mode='automatic',automatic_goal='moon_capture',priority_moon_id='504',moon_capture_altitude_km=500),'Jupiter')
  self.assertEqual(s.encounter_altitudes(dict(id='504',radius_km=2410),50000,opts)[0],500)
  radius=s.normalize_options(dict(planner_mode='automatic',automatic_goal='radius_match',target_orbit_radius_km=800000),'Jupiter')
  self.assertEqual(radius['tour_objective'],'radius_match');self.assertEqual(radius['target_orbit_radius_km'],800000)
  self.assertIsNone(radius['priority_moon_id'])
 @classmethod
 def setUpClass(cls):
  from test_system_ops import FiniteEncounterTests
  FiniteEncounterTests.setUpClass();cls.trial=FiniteEncounterTests.trial;cls.fixture=FiniteEncounterTests.fixture
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.folder=Path(self.temp.name)/'original';self.output=Path(self.temp.name)/'new';self.output.mkdir()
  self.start,self.y,self.apo,_,self.enc,self.moon,self.states=self.fixture
  self.moon=dict(self.moon,group='main')
  self.opts=s.normalize_options(dict(priority_moon_id='504',moon_ids=['504'],duration_days=400,moon_capture_max_burn_mps=20000,chemical_isp_seconds=1000,max_propellant_fraction=.99),'Jupiter');s.set_reference('Jupiter',self.start,self.opts,self.states)
  self.capture=dict(kind='planet_capture',body='Jupiter',date='fixture',julian_date_tdb=self.start,position_km=self.y[:3].tolist(),delta_v_kms=[0,-.1,0],magnitude_mps=100,outgoing_state_km_kms=self.y.tolist())
 def save(self,complete=True,token=None):
  t=copy.deepcopy(self.trial);end=t['end_jd']+1
  tour=dict(arcs=[s.coast_arc(self.start,self.apo,self.y,BODIES['Jupiter'][1])]+t['arcs']+[s.coast_arc(t['end_jd'],end,t['end_state'],BODIES['Jupiter'][1])],burns=t['burns'],encounters=[t['encounter']],attempts=[],correction_mps=t['correction_mps'])
  if token:tour['_checkpoint_id']=token
  s._PARENT_AUDIT[0]='Jupiter'
  return s.write_solution(self.folder,'Jupiter',self.start,self.y,self.capture,tour,[self.moon],self.states,self.opts,dict(candidate_id='0123456789ab'),complete)
 def mocks(self):
  return patch('system_ops_ephemerides.load',return_value=(self.states,{})),patch('system_ops.usable_moons',return_value=[self.moon])
 def test_offer_uses_real_flyby_and_propellant_caps(self):
  report=self.save();offer=opportunity(report,[self.moon],self.opts);self.assertIsNotNone(offer)
  self.assertGreater(offer['insertion_mps'],0);self.assertFalse(offer['executed'])
  self.assertIsNone(opportunity(report,[self.moon],dict(self.opts,moon_capture_max_burn_mps=1)))
  self.assertIsNone(opportunity(report,[self.moon],dict(self.opts,max_propellant_fraction=.001)))
 def test_confirmed_moon_insertion_is_continuous_charged_and_exportable(self):
  report=self.save();request=dict(capture_moon_folder=str(self.folder),source_candidate_id='0123456789ab',options=self.opts,capture_moon_options={'event_index':0},cache='unused')
  request['options']={k:v for k,v in self.opts.items() if not k.startswith('_')}
  a,b=self.mocks()
  with a,b:result=insert(request,self.output,lambda *a,**k:None,lambda:False)
  self.assertTrue(result['numerical_validation_passed']);self.assertTrue(result['moon_capture']['completed'])
  self.assertGreater(result['total_system_delta_v_mps'],report['total_system_delta_v_mps'])
  self.assertEqual(len([b for b in result['burns'] if b['kind']=='moon_capture']),1)
  self.assertLess(result['moon_capture']['independent_endpoint_error_km'],.001)
  self.assertAlmostEqual(result['total_system_delta_v_mps'],sum(b['magnitude_mps'] for b in result['burns']),places=7)
  final=np.loadtxt(self.output/'trajectory.xyzv')[-1];relative=final[1:]-self.states('Callisto',final[0]);moon_orbit=s.orbit_elements(relative,self.moon['gm'])
  self.assertLess(moon_orbit['eccentricity'],1e-6)
 def test_checkpoint_restore_preserves_previous_encounter_and_cuts_future_coast(self):
  token='a'*32;old=self.save(False,token)
  self.assertEqual(list_rows(self.folder)[0]['token'],token)
  request=dict(restore_checkpoint_folder=str(self.folder),restore_checkpoint=token,source_candidate_id='0123456789ab',cache='unused')
  a,b=self.mocks()
  with a,b:result=restore(request,self.output,lambda *a,**k:None,lambda:False)
  self.assertTrue(result['complete']);self.assertTrue(result['numerical_validation_passed'])
  self.assertEqual(result['encounters'][0]['body'],'Callisto');self.assertLess(result['end_jd_tdb'],old['end_jd_tdb'])
  self.assertEqual(result['count'],old['count']);self.assertGreater(result['restored_checkpoint']['remaining_days'],0)

if __name__=='__main__':unittest.main()
