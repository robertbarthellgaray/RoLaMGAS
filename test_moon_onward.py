import unittest,tempfile,json,hashlib,math
from pathlib import Path
from unittest.mock import patch
import numpy as np
from dynamics import kepler
from ephemeris import MU_SUN,AU,DAY,jd,atomic_json
from moon_onward import run
from moon_targeting import write_states

class OnwardTests(unittest.TestCase):
 def test_onward_impulse_preserves_selected_prefix_and_source_files(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);source=root/'selected';source.mkdir();out=root/'new';out.mkdir();epoch=jd('2041-11-01');arrival=epoch+600
   state=np.array([AU,0,0,0,math.sqrt(MU_SUN/AU),0])
   source_rows=np.array([np.r_[epoch+t,*kepler(state[:3],state[3:],t*DAY)] for t in [-2,-1,0]])
   write_states(source/'trajectory.xyzv',source_rows);before=(source/'trajectory.xyzv').read_bytes()
   atomic_json(source/'moon_report.json',dict(target_mode='approach',numerical_validation_passed=True,moon_body='Ariel',target_epoch_jd_tdb=epoch))
   def extend(src,dest,cache,months,progress):
    dest.mkdir();dates=np.arange(epoch-2,epoch+366,1.);states=np.array([np.r_[*kepler(state[:3],state[3:],(t-epoch)*DAY)] for t in dates]);write_states(dest/'trajectory.xyzv',np.c_[dates,states])
    return dict(force_segments=[dict(center='Sun',start_jd_tdb=epoch+1,end_jd_tdb=epoch+365)])
   desired=state.copy();desired[3]+=.005;end=np.r_[*kepler(desired[:3],desired[3:],600*DAY)]
   class Ep:
    def __init__(self,*a,**kw):pass
    def state(self,name,t):return np.r_[end[:3]+(t-arrival)*DAY*end[3:],end[3:]]
   request=dict(selected_moon_folder=str(source),selected_moon_sha256=hashlib.sha256(before).hexdigest(),arrival_date='2043-06-24',arrival_window_days=0,cache='unused',body='Neptune',max_added_mps=1000,source_candidate_id='a'*12)
   from ephemeris import calendar
   request['arrival_date']=calendar(arrival).replace(' TDB','')
   with patch('moon_continuation.extend',extend),patch('moon_onward.Ephemerides',Ep):result=run(request,out,lambda *a,**k:None,lambda:False)
   self.assertEqual((source/'trajectory.xyzv').read_bytes(),before)
   rows=np.loadtxt(out/'trajectory.xyzv');np.testing.assert_allclose(rows[:len(source_rows)],source_rows,rtol=0,atol=1e-7)
   self.assertTrue(result['audit']['passed']);metadata=json.loads((out/'bridge_report.json').read_text());self.assertTrue(metadata['selected_moon_branch_preserved']);self.assertGreater(metadata['correction_mps'],0)
   self.assertGreater(metadata['target_offset_km'],24000)
 def test_impact_has_no_outgoing_trajectory(self):
  with tempfile.TemporaryDirectory() as folder:
   atomic_json(Path(folder)/'moon_report.json',dict(target_mode='impact'))
   with self.assertRaisesRegex(ValueError,'impact'):run(dict(selected_moon_folder=folder),folder,print,lambda:False)

if __name__=='__main__':unittest.main()
