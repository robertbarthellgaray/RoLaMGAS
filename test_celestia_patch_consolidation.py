import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from tools import consolidate_celestia_patches as manager


class ConsolidationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.extras=self.root/'Celestia/extras';self.extras.mkdir(parents=True)
        (self.extras.parent/'data').mkdir()
        (self.extras.parent/'data/solarsys.ssc').write_text('"Ganymede:Jupiter III" "Sol/Jupiter" { Class "moon" CustomOrbit "ganymede" CustomRotation "iau-ganymede" }')
        self.original='Modify "Ganymede" "Sol/Jupiter" { Texture "ganymede.*" Timeline [ { Ending 2450000 CustomOrbit "ganymede" } { Ending 2450010 OrbitFrame { EclipticJ2000 { Center "Sol/Jupiter" } } SampledTrajectory { Source "moon.xyzv" DoublePrecision true Interpolation "cubic" } } { CustomOrbit "ganymede" } ] }\n"Probe" "Sol/Jupiter" { Class "spacecraft" Mesh "probe.cmod" FixedPosition [0 0 0] }'
        folder=self.extras/'AddonA';(folder/'data').mkdir(parents=True);(folder/'patch.ssc').write_text(self.original)
        (folder/'data/moon.xyzv').write_text('2450000 1 2 3 4 5 6\n2450010 2 3 4 5 6 7\n')
        other=self.extras/'AddonB';other.mkdir();(other/'patch.ssc').write_text('Modify "Ganymede" "Sol/Jupiter" { Timeline [ { Ending 2450020 CustomOrbit "ganymede" } { Ending 2450030 EllipticalOrbit { Epoch 2450025 Period 7.15 SemiMajorAxis 1070000 } } { CustomOrbit "ganymede" } ] }')
    def tearDown(self):self.temp.cleanup()

    def test_preview_does_not_change_installed_files(self):
        result=manager.consolidate(self.extras,['Ganymede'])
        self.assertEqual(len(result['bodies']),1)
        self.assertFalse((self.extras/'patches').exists())
        self.assertEqual((self.extras/'AddonA/patch.ssc').read_text(),self.original)

    def test_merge_retains_spacecraft_and_copies_data_with_distinct_names(self):
        manager.consolidate(self.extras,['Ganymede'],True)
        self.assertTrue((self.extras/'AddonA/patch.ssc.off').exists())
        text=(self.extras/'AddonA/patch.ssc').read_text()
        self.assertIn('"Probe"',text);self.assertIn('Texture "ganymede.*"',text);self.assertNotIn('SampledTrajectory',text)
        self.assertFalse((self.extras/'AddonB/patch.ssc').exists())
        ssc=list((self.extras/'patches').glob('*.ssc'));self.assertEqual(len(ssc),1)
        text=ssc[0].read_text();self.assertIn('Epoch 2450025',text);self.assertIn('SampledTrajectory',text)
        self.assertTrue((self.extras/'AddonA/data/moon.xyzv').exists())
        self.assertEqual(len(list((self.extras/'patches/data').glob('*.xyzv'))),1)
        manager.consolidate(self.extras,['Ganymede'],True)
        self.assertEqual(len(list((self.extras/'patches').glob('*.ssc'))),1)

    def test_share_zip_restores_only_this_addons_originals_without_changing_installation(self):
        manager.consolidate(self.extras,['Ganymede'],True)
        active=(self.extras/'AddonA/patch.ssc').read_bytes();output=self.root/'ShareA.zip'
        manager.package_addon(self.extras,'AddonA',output)
        with zipfile.ZipFile(output) as archive:
            self.assertEqual(archive.read('AddonA/patch.ssc'),(self.extras/'AddonA/patch.ssc.off').read_bytes())
            self.assertIn('AddonA/data/moon.xyzv',archive.namelist())
            self.assertFalse(any('AddonB' in name or 'patches/' in name or name.endswith('.off') for name in archive.namelist()))
        self.assertEqual((self.extras/'AddonA/patch.ssc').read_bytes(),active)

    def test_error_after_disabling_sources_rolls_back(self):
        original=manager.atomic_write
        failed=[False]
        def write(path,data):
            if path.name=='manifest.json' and not failed[0]:failed[0]=True;raise PermissionError('simulated denied manifest write')
            original(path,data)
        with patch.object(manager,'atomic_write',side_effect=write),self.assertRaises(PermissionError):manager.consolidate(self.extras,['Ganymede'],True)
        self.assertEqual((self.extras/'AddonA/patch.ssc').read_text(),self.original)
        self.assertTrue((self.extras/'AddonB/patch.ssc').exists())
        self.assertFalse((self.extras/'AddonA/patch.ssc.off').exists())
        self.assertFalse(list((self.extras/'patches').glob('*.ssc')))

    def test_restore_and_reconsolidate(self):
        manager.consolidate(self.extras,['Ganymede'],True);manager.restore(self.extras)
        self.assertEqual((self.extras/'AddonA/patch.ssc').read_text(),self.original)
        self.assertFalse(list((self.extras/'patches').glob('*.ssc')))
        manager.consolidate(self.extras,['Ganymede'],True)
        self.assertEqual(len(list((self.extras/'patches').glob('*.ssc'))),1)

    def test_preserve_user_edits_and_reject_path_escape(self):
        manager.consolidate(self.extras,['Ganymede'],True)
        (self.extras/'AddonA/patch.ssc').write_text('User editing this file')
        with self.assertRaisesRegex(ValueError,'edited catalog'):manager.consolidate(self.extras,['Ganymede'],True)
        with self.assertRaises(ValueError):manager.package_addon(self.extras,'../data',self.root/'bad.zip')

    def test_failed_restore_rolls_back_to_consolidated_installation(self):
        manager.consolidate(self.extras,['Ganymede'],True)
        state=(self.extras/'patches/manifest.json').read_bytes();before=(self.extras/'AddonA/patch.ssc').read_bytes()
        original=manager.atomic_write;failed=[False]
        def write(path,data):
            if path.name=='manifest.json' and not failed[0]:failed[0]=True;raise PermissionError('simulated restore failure')
            original(path,data)
        with patch.object(manager,'atomic_write',side_effect=write),self.assertRaises(PermissionError):manager.restore(self.extras)
        self.assertEqual((self.extras/'patches/manifest.json').read_bytes(),state)
        self.assertEqual((self.extras/'AddonA/patch.ssc').read_bytes(),before)
        self.assertEqual(len(list((self.extras/'patches').glob('*.ssc'))),1)

    def test_overlapping_fitted_windows_keep_both_exact_encounter_epochs(self):
        third=self.extras/'AddonC';third.mkdir()
        (third/'patch.ssc').write_text('Modify "Ganymede" "Sol/Jupiter" { Beginning 2450021 Ending 2450029 EllipticalOrbit { Epoch 2450023 Period 7.15 SemiMajorAxis 1070001 } }')
        plan=manager.consolidate(self.extras,['Ganymede'],True)
        body=next(iter(plan['bodies'].values()));text=(self.extras/'patches'/body['catalog']).read_text();phases=manager.phases(manager.objects(text)[0])
        for epoch in (2450023.,2450025.):
            active=next(p for p in phases if p['start']<=epoch<p['end'])
            self.assertEqual(manager.orbit_anchor(active['props']),epoch)


if __name__=='__main__':unittest.main()
