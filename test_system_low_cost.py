"""Cheap encounter timing and fuel-aware automatic tour selection."""
import unittest
from unittest.mock import patch
import numpy as np
from lamberthub import izzo2015
from ephemeris import BODIES,DAY
import system_ops as s
from system_ops_timing import refine_windows


class LowCostTests(unittest.TestCase):
 def test_timing_refinement_reduces_real_lambert_correction(self):
  from test_system_ops import circular_moon_fixture
  start,y,apo,base,enc,moon,states=circular_moon_fixture()
  mu=BODIES['Jupiter'][1];tm=enc+.15
  va,_=izzo2015(mu,base[:3],states('Callisto',tm)[:3],(tm-apo)*DAY)
  cost=float(np.linalg.norm(va-base[3:])*1000)
  item=(cost,tm,moon,apo,base,(0,True));period=s.orbit_elements(y,mu)['period_days']
  refined=refine_windows('Jupiter',start,enc+10,period,[item],states,{'correction_cap_mps':100},lambda:False,lambda *a,**k:None)
  self.assertTrue(refined)
  self.assertLess(refined[0][0],cost/2)
  self.assertLess(refined[0][0],.1)
  self.assertLess(abs(refined[0][1]-enc)*DAY,1.)
  self.assertEqual(refined[0][3],apo);self.assertEqual(refined[0][5],(0,True))
  self.assertGreater(refined[0][1],apo);self.assertLess(refined[0][1],enc+10)
  va,_=izzo2015(mu,base[:3],states('Callisto',refined[0][1])[:3],(refined[0][1]-apo)*DAY)
  self.assertAlmostEqual(refined[0][0],np.linalg.norm(va-base[3:])*1000,places=7)
 def test_automatic_prefers_cheap_branch_at_equal_orbital_improvement(self):
  from test_system_ops import circular_moon_fixture
  from system_ops_beam import search
  start,y,*_,moon,states=circular_moon_fixture()
  o=s.normalize_options(dict(planner_mode='automatic',automatic_goal='moon_capture',priority_moon_id='504',duration_days=100),'Jupiter')
  o.update(max_encounters=1);s.set_reference('Jupiter',start,o,states)
  def trial(cost):
   end=start+1;after=states('Callisto',end)
   return dict(end_jd=end,end_state=after,prefix=[],arcs=[s.coast_arc(start,end,y,BODIES['Jupiter'][1])],burns=[],correction_mps=cost,
       encounter=dict(body='Callisto',date='fixture',julian_date_tdb=end))
  with patch('system_ops._search_tour',return_value=([trial(90),trial(10)],dict(center_screened=0,finite_shots=0))):
   result=search('Jupiter',start,y,[moon],states,o,lambda *a,**k:None,lambda:False,None,[],None)
  self.assertEqual(result['correction_mps'],10)
 def test_automatic_uses_a_smaller_correction_allowance_than_manual_research(self):
  automatic=s.normalize_options(dict(planner_mode='automatic',automatic_goal='encounters',correction_cap_mps=500),'Jupiter')
  manual=s.normalize_options(dict(planner_mode='manual',correction_cap_mps=500),'Jupiter')
  self.assertEqual(automatic['correction_cap_mps'],100);self.assertEqual(manual['correction_cap_mps'],500)
  nested=s.normalize_options(dict(automatic,_automatic_goal_scale=25),'Jupiter',planner_defaults=False)
  self.assertEqual(nested['_automatic_goal_scale'],25)


if __name__=='__main__':unittest.main()
