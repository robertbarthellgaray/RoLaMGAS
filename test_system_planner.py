import unittest,math,tempfile,json,copy
from pathlib import Path
from unittest.mock import patch
import numpy as np
import system_ops as s
from ephemeris import atomic_json,BODIES
from system_moon_capture import opportunity,run as insert
from system_plan_history import list_rows,run as restore

class PlannerTests(unittest.TestCase):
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
