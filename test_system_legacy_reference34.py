from pathlib import Path
import json,unittest
import numpy as np
from ephemeris import atomic_json
from test_system_limits24 import TruncateTests
from test_system_tour_continuation import ContinuationTests,ID
from system_ops_continuation import read_parent,saved_inclination_reference
from system_ops_truncate import truncate

class LegacyReferenceTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):TruncateTests.setUpClass()
 def setUp(self):self.f=TruncateTests();self.f.setUp()
 def tearDown(self):self.f.tearDown()
 def test_keep_legacy_prefix_recovers_original_plane_and_preserves_history(self):
  p=self.f.old/'report.json';raw=json.loads(p.read_text(encoding='utf-8'));raw.pop('inclination_reference');raw['options'].pop('_reference_pole',None);raw['options'].pop('_reference_name',None);atomic_json(p,raw)
  original={f.name:f.read_bytes() for f in self.f.old.iterdir() if f.is_file()}
  branch=truncate(self.f.old,self.f.new,1,ID,limits={'max_inclination_deg':16,'max_apoapsis_km':2500000})
  self.assertTrue(branch['inclination_reference']['recovered_legacy']);np.testing.assert_array_equal(branch['inclination_reference']['pole_vector'],[0,0,1])
  self.assertEqual(branch['count'],1);self.assertEqual(branch['options']['max_inclination_deg'],16)
  for name,data in original.items():self.assertEqual(data,(self.f.old/name).read_bytes())
  _,rows,_=read_parent(self.f.new,ID);np.testing.assert_allclose(rows[-1,1:],self.f.state,atol=5.1e-11)
 def test_known_reference_is_kept_without_switching_to_current_defaults(self):
  raw,rows,_=read_parent(self.f.old,ID);raw['inclination_reference']['name']='Original fixed plane'
  ref=saved_inclination_reference(self.f.old,raw,rows);self.assertEqual(ref['name'],'Original fixed plane');self.assertNotIn('recovered_legacy',ref)
 def test_unknown_plane_is_explained_without_guessing_or_mutating_files(self):
  raw,rows,_=read_parent(self.f.old,ID);raw.pop('inclination_reference');raw['options'].pop('_reference_pole',None);raw['initial_inclination_deg']=37.12345;raw['final_inclination_deg']=37.12345
  with self.assertRaisesRegex(ValueError,'cannot reproduce'):saved_inclination_reference(self.f.old,raw,rows)
 def test_legacy_neptune_uses_saved_planet_pole_instead_of_new_triton_auto_plane(self):
  f=ContinuationTests();f.setUp()
  try:
   p=f.old/'report.json';raw=json.loads(p.read_text(encoding='utf-8'));expected=raw.pop('inclination_reference');raw['options']['moon_ids']=['801'];atomic_json(p,raw)
   recovered,_,_=read_parent(f.old,ID)
   np.testing.assert_allclose(recovered['inclination_reference']['pole_vector'],expected['pole_vector'],atol=1e-12)
   branch=truncate(f.old,f.new,0,ID);self.assertEqual(branch['count'],0);self.assertTrue(branch['inclination_reference']['recovered_legacy'])
  finally:f.tearDown()
 def test_legacy_continuation_angle_can_use_a_later_planet_pole(self):
  from arrival_geometry import planet_pole
  f=ContinuationTests();f.setUp()
  try:
   raw,rows,_=read_parent(f.old,ID);raw.pop('inclination_reference');raw['end_jd_tdb']=raw['start_jd_tdb']+5000
   h=np.cross(rows[-1,1:4],rows[-1,4:]);later=planet_pole('Neptune',raw['end_jd_tdb'])
   raw['final_inclination_deg']=float(np.degrees(np.arccos(np.clip(h@later/np.linalg.norm(h),-1,1))))
   ref=saved_inclination_reference(f.old,raw,rows);self.assertTrue(ref['recovered_legacy']);self.assertGreater(ref['legacy_pole_motion_bound_deg'],.01)
  finally:f.tearDown()

if __name__=='__main__':unittest.main()
