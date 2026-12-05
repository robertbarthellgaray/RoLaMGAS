from pathlib import Path
import math,tempfile,unittest
import numpy as np
from ephemeris import AU,MU_SUN
from celestia_kepler_patch import from_state,state_at,orbit_text,parse_orbit,create_patch,patch_state
from celestia_playback import prune_payload,single_table

class KeplerTests(unittest.TestCase):
 def test_serialized_celestia_orbit_roundtrip_including_near_circular_and_retrograde(self):
  for e in [0.,1e-9,.017,.049,.7]:
   for inc in [0.,.002,45.,120.,180.]:
    original=dict(Epoch=2469639.5,SemiMajorAxis=19.2,Period=84.,Eccentricity=e,Inclination=inc,AscendingNode=234.,ArgOfPericenter=78.,MeanAnomaly=231.)
    state=state_at(original,original['Epoch']);mu=(2*math.pi/(84*365.25*86400))**2*(19.2*AU)**3
    converted=parse_orbit(orbit_text(from_state(state,original['Epoch'],mu)));replay=state_at(converted,original['Epoch'])
    self.assertLess(np.linalg.norm(replay[:3]-state[:3]),.001);self.assertLess(np.linalg.norm(replay[3:]-state[3:])*1000,.001)
 def test_independent_encounter_windows_restore_stock_in_between_and_ship_no_xyzv(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);reference=lambda t:np.array([AU,0,0,0,math.sqrt(MU_SUN/AU),0.])
   patch=create_patch(root,'Earth',{'CustomOrbit':' CustomOrbit "vsop87-earth"'},[2460000.,2461000.],reference,MU_SUN,[],half_days=2.)
   self.assertEqual(len(patch['windows']),2);self.assertEqual(patch['windows'][0]['end_jd_tdb'],2460002.)
   self.assertEqual(patch['windows'][1]['start_jd_tdb'],2460998.);self.assertFalse(list(root.glob('*.xyzv')))
   np.testing.assert_allclose(patch_state(patch,root,2460000.),reference(2460000.),atol=.001)
   with self.assertRaisesRegex(ValueError,'outside'):patch_state(patch,root,2460500.)
 def test_bad_or_unbound_states_are_rejected(self):
  for state in [np.zeros(6),np.array([1,0,0,0,1e6,0]),np.full(6,np.nan)]:
   with self.assertRaises(ValueError):from_state(state,2460000.,MU_SUN)
 def test_payload_omits_duplicates_but_retains_all_referenced_playback(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);(root/'data').mkdir();(root/'reports').mkdir()
   dates=np.array([2460000.,2461000.]);states=np.zeros((2,6));parts=single_table(root,'cruise',dates,states,'Sol')
   (root/'craft.ssc').write_text('SampledTrajectory { Source "cruise.xyzv" }',encoding='utf-8')
   (root/'data/unreferenced.xyzv').write_text('duplicate');(root/'reports/trajectory.csv').write_text('duplicate');(root/'reports/burns.csv').write_text('burns')
   result=prune_payload(root)
   self.assertEqual(result['removed_bytes'],18);self.assertEqual(len(parts),1);self.assertTrue((root/'data/cruise.xyzv').is_file());self.assertTrue((root/'reports/burns.csv').is_file())
   self.assertFalse((root/'data/unreferenced.xyzv').exists());self.assertFalse((root/'reports/trajectory.csv').exists())

if __name__=='__main__':unittest.main()
