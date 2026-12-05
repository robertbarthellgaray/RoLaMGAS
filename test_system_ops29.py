import math,tempfile,json,unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from ephemeris import BODIES,DAY,jd,atomic_json
import system_ops as s
from system_disposal import plan,audit
from disposal_date import first_inbound_seconds
from moon_disposal import attach

class TimedTests(unittest.TestCase):
 def test_exact_date_first_contact_plane_and_cost(self):
  mu=BODIES['Uranus'][1];start=jd('2063-02-01');rp=71000.;ra=2100000.;y=np.array([rp,0,0,0,math.sqrt(mu*(2/rp-2/(rp+ra))),0])
  tour=plan('Uranus',start,y,dict(contact_date_tdb='2063-04-05T18:00:00',burn_cap_mps=1000),100)
  end=jd('2063-04-05T18:00:00');d=tour['disposal'];last=tour['arcs'][-1]
  self.assertEqual(last['end'],end);self.assertLess(abs(np.linalg.norm(last['state'](end)[:3])-25559),.1)
  self.assertTrue(audit('Uranus',tour['arcs'],d));self.assertLess(d['entry_radial_speed_kms'],0)
  self.assertLess(abs(first_inbound_seconds(last['state'](last['start']),25559,mu)-(end-last['start'])*DAY),.1)
  self.assertLess(d['independent_replay_position_error_km'],.1)
  b=tour['burns'][0];self.assertAlmostEqual(b['magnitude_mps'],np.linalg.norm(np.array(b['delta_v_kms']))*1000,places=9)
  self.assertLess(abs(last['state'](end)[2]),.01)
 def test_past_date_is_rejected(self):
  with self.assertRaisesRegex(ValueError,'later than'):plan('Uranus',jd('2063-05-01'),[100000,0,0,0,5,0],dict(contact_date_tdb='2063-04-05T18:00'),100)

class MoonDisposalTests(unittest.TestCase):
 def trial(self,rp):
  mu=BODIES['Uranus'][1];ra=800000.;state=np.array([ra,0,0,0,math.sqrt(mu*(2/ra-2/(rp+ra))),0]);start=jd('2063-03-01')
  return dict(arcs=[],end_state=state,end_jd=start,burns=[],correction_mps=12.,encounter=dict(body='Titania'))
 def test_explicit_terminal_assist_has_no_added_impulse_and_stops_at_first_contact(self):
  t=self.trial(25000);start=t['end_jd'];o=s.normalize_options(dict(allow_moon_disposal=True,tour_objective='lower_periapsis'),'Uranus')
  out=attach('Uranus',t,start+100,o);self.assertIn('disposal',out);self.assertEqual(out['burns'],[]);self.assertEqual(out['correction_mps'],12.)
  self.assertEqual(out['disposal']['burn_mps'],0);self.assertTrue(audit('Uranus',out['arcs'],out['disposal']))
  self.assertLess(out['end_jd'],start+100)
 def test_default_and_other_objectives_cannot_enable_impact(self):
  for o in ({},{'allow_moon_disposal':True,'tour_objective':'inclination'}):
   t=self.trial(25000);self.assertNotIn('disposal',attach('Uranus',t,t['end_jd']+100,o))
 def test_atmosphere_graze_is_not_mislabeled_as_contact(self):
  t=self.trial(26000)
  with self.assertRaisesRegex(ValueError,'grazing'):attach('Uranus',t,t['end_jd']+100,dict(allow_moon_disposal=True,tour_objective='lower_periapsis'))
 def test_beam_never_coasts_or_continues_past_terminal_contact(self):
  from system_ops_beam import search
  start=jd('2063-03-01');mu=BODIES['Uranus'][1];initial=np.array([800000.,0,0,0,math.sqrt(mu/800000.),0])
  o=s.normalize_options(dict(duration_days=100,max_encounters=None,tour_objective='lower_periapsis',allow_moon_disposal=True,compute_backend='cpu'),'Uranus');s.set_reference('Uranus',start,o)
  target=self.trial(25000);target['end_jd']=start+1;target=attach('Uranus',target,start+100,o)
  target.update(prefix=[],arcs=[s.coast_arc(start,start+1,initial,mu)]+target['arcs'],encounter=dict(body='Titania',date='fixture',julian_date_tdb=start+.5))
  with patch('system_ops._search_tour',return_value=([target],dict(center_screened=1,finite_shots=1))) as searcher:
   result=search('Uranus',start,initial,[],None,o,lambda *a,**kw:None,lambda:False,None,[],None)
  self.assertEqual(searcher.call_count,1);self.assertEqual(result['arcs'][-1]['end'],target['end_jd']);self.assertEqual(result['disposal']['burn_mps'],0)

if __name__=='__main__':unittest.main()
