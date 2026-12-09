"""Exercise the exporter path, not only standalone element conversion."""
from pathlib import Path
from unittest.mock import patch
import math,tempfile,unittest
import numpy as np
from scipy.interpolate import CubicHermiteSpline
from ephemeris import BODIES,DAY,JD0
from celestia_kepler_patch import from_state,state_at,patch_state
from system_ops_export import make_patches,validate_options


class MoonEncounterPatchTests(unittest.TestCase):
    def test_exporter_selects_analytic_profile_and_retains_exact_retrograde_state(self):
        epoch=2468938.146044387;mu=BODIES['Neptune'][1]+1427.6
        elements=from_state([354759.,0,0,0,-math.sqrt(mu/354759.),0],epoch,mu)
        dates=np.linspace(epoch-5,epoch+5,4001)
        states=np.array([state_at(elements,t) for t in dates])
        spline=CubicHermiteSpline((dates-JD0)*DAY,states[:,:3],states[:,3:])
        moon=dict(id='801',name='Triton',gm=1427.6)
        stock=dict(objects=[dict(name='Triton',parent='Sol/Neptune',properties={'CustomOrbit':'CustomOrbit "triton"'})])
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/'reports').mkdir();(root/'data').mkdir()
            with patch('system_ops_ephemerides.load',return_value=(None,{'Triton':{}})),patch('system_ops_ephemerides.restore',return_value=spline),patch('planet_moon_patch.templates',return_value=stock):
                result=make_patches(root,'Neptune',[moon],epoch-.1,epoch+.1,'unused',{},
                    dict(patch_profile='encounter_keplerian',patch_planet=False,step_minutes=None),lambda *a,**k:None,lambda:False,[epoch],encounter_epochs={'Triton':[epoch]})
            self.assertEqual(len(result['patches']),1)
            fitted=result['patches'][0]
            self.assertEqual(fitted['model'],'encounter_osculating_keplerian')
            self.assertTrue(fitted['one_orbital_period_per_encounter'])
            self.assertEqual(fitted['center'],'Sol/Neptune')
            np.testing.assert_allclose(patch_state(fitted,root,epoch),state_at(elements,epoch),atol=1e-6)
            self.assertFalse(list((root/'data').glob('*.xyzv')))

    def test_new_default_and_existing_full_tour_profiles_are_accepted(self):
        self.assertEqual(validate_options({},'Neptune')['patch_profile'],'encounter_keplerian')
        for profile in ('encounter_keplerian','precision','all_moons_low_res'):
            self.assertEqual(validate_options({'patch_profile':profile},'Neptune')['patch_profile'],profile)


if __name__=='__main__':unittest.main()
