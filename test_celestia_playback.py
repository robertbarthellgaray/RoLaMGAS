import unittest,tempfile
from pathlib import Path
import numpy as np
from scipy.interpolate import CubicHermiteSpline
from ephemeris import DAY,jd
from celestia_playback import compact_samples,chunk_table,phases,spacecraft_samples,event_epochs

class PlaybackTests(unittest.TestCase):
 def test_coarse_output_retains_checked_precision_near_flyby(self):
  dates=jd('2049-01-01')+np.arange(0.,30.,1/144);t=(dates-dates[0])*DAY;w=2*np.pi/(1.4*DAY);values=np.c_[130000*np.cos(w*t),130000*np.sin(w*t),0*t,-130000*w*np.sin(w*t),130000*w*np.cos(w*t),0*t];epoch=dates[2200]
  out,y,report=compact_samples(dates,values,epoch,25.,.005,.25,retain_dates=[epoch],precision_windows=[(epoch-.125,epoch+.125,.05,1e-6)])
  self.assertLess(len(out),len(dates)/3);self.assertTrue(np.any(out==epoch));curve=CubicHermiteSpline((out-dates[0])*DAY,y[:,:3],y[:,3:]);ref=CubicHermiteSpline(t,values[:,:3],values[:,3:]);q=np.linspace((epoch-.12-dates[0])*DAY,(epoch+.12-dates[0])*DAY,300)
  self.assertLess(np.linalg.norm(curve(q)-ref(q),axis=1).max(),.05);self.assertLess(np.linalg.norm(curve(q,1)-ref(q,1),axis=1).max(),1e-6)
 def test_calendar_chunks_have_identical_states_and_coverage(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);(root/'data').mkdir();dates=np.array([jd('2035-10-14'),jd('2036-08-01'),jd('2037-02-01')]);t=(dates-dates[0])*DAY;v=np.c_[1e5+t,t*0,t*0,np.ones(3),np.zeros((3,2))]
   parts=chunk_table(root,'craft',dates,v,'Sol',12);self.assertEqual(len(parts),3);self.assertEqual(parts[0]['end_jd_tdb'],jd('2036-01-01'));self.assertEqual(parts[-1]['end_jd_tdb'],dates[-1])
   for a,b in zip(parts[:-1],parts[1:]):np.testing.assert_array_equal(np.loadtxt(root/a['source'])[-1],np.loadtxt(root/b['source'])[0])
   text=phases(parts);self.assertEqual(text.count('Beginning'),1);self.assertEqual(text.count('SampledTrajectory'),3)
 def test_cancel_before_compression(self):
  with self.assertRaises(InterruptedError):compact_samples(np.array([2460000.,2460001.]),np.zeros((2,6)),2460000.,cancel=lambda:True)
 def test_both_sides_of_short_impulsive_burn_are_preserved(self):
  t=np.r_[np.arange(0.,10.,.1),5.-.01/DAY,5.+.01/DAY];t=np.unique(t)+2460000.;dt=(t-2460000.)*DAY
  velocity=np.where(dt<5*DAY,1.,2.);position=dt+np.maximum(0,dt-5*DAY)
  data=np.c_[t,position,dt*0,dt*0,velocity,dt*0,dt*0]
  out,values,_=spacecraft_samples(data,[],[2460005.])
  for epoch in [2460005.-.01/DAY,2460005.+.01/DAY]:
   np.testing.assert_array_equal(values[out==epoch][0],data[data[:,0]==epoch][0,1:])
 def test_solver_samples_exact_closest_approach_even_off_regular_grid(self):
  from system_ops import _sample_arc
  epoch=2460000.013765432
  def value(t):
   seconds=(t-2460000.)*DAY;return np.array([seconds,seconds*2,3.,1.,2.,0.])
  rows=_sample_arc(dict(start=2460000.,end=2460000.1,peri=epoch,kind='moon',state=value))
  np.testing.assert_array_equal(rows[rows[:,0]==epoch][0,1:],value(epoch))
 def test_actual_integrated_dates_take_precedence_over_nominal_candidate(self):
  with tempfile.TemporaryDirectory() as folder:
   p=Path(folder);(p/'encounters.csv').write_text('body,julian_date_tdb\nEarth,2460000.1\n',encoding='utf-8')
   e,b=event_epochs(p,dict(events=[dict(body='Earth',julian_date_tdb=2460000.)]))
   self.assertEqual(e[0]['julian_date_tdb'],2460000.1)

if __name__=='__main__':unittest.main()
