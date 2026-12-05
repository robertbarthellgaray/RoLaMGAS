"""A system package must use the saved local XYZV and preserve exact JPL vectors."""
import bootstrap  # noqa: F401
from pathlib import Path
import hashlib,json,tempfile,unittest,zipfile
from unittest.mock import patch
import numpy as np
from scipy.interpolate import CubicHermiteSpline
from ephemeris import JD0,DAY,atomic_json
from system_ops_ephemerides import restore
from system_ops_export import validate_options,build
from test_system_tour_continuation import ContinuationTests,ID

class SavedEphemeridesTests(unittest.TestCase):
    def test_nested_extensions_cannot_change_original_interpolant(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            def table(name,times,offset):
                state=np.c_[np.array(times)**2+offset,np.zeros((len(times),2)),2*np.array(times),np.zeros((len(times),2))]
                file=root/(name+'.npz');np.savez(file,times=times,states=state)
                return dict(raw_file=name+'.txt',npz_sha256=hashlib.sha256(file.read_bytes()).hexdigest())
            old=table('old',np.arange(0.,11.,2.),0.)
            new=table('new',np.arange(5.,21.,1.),100.)
            provenance=dict(original_tables=old,extension_tables=new)
            ep=restore(root,provenance);original=restore(root,old)
            np.testing.assert_array_equal(ep(np.linspace(0.,10.,101)),original(np.linspace(0.,10.,101)))
            (root/'old.npz').write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError,'missing or changed'):restore(root,provenance)

class SystemPackageTests(unittest.TestCase):
    def setUp(self):
        self.fixture=ContinuationTests();self.fixture.setUp();self.root=self.fixture.root;self.folder=self.fixture.old
        from test_system_cruise_export import add_cruise
        add_cruise(self.fixture)
    def tearDown(self):self.fixture.tearDown()
    def test_bad_patch_options_and_unvalidated_tour_rejected(self):
        for options in (dict(moon_ids=['501']),dict(padding_days=-1),dict(step_minutes=0),dict(patch_planet='yes'),dict(model='evil')):
            with self.assertRaises(ValueError):validate_options(options,'Neptune')
        report=dict(self.fixture.report,numerical_validation_passed=False);atomic_json(self.folder/'report.json',report)
        with self.assertRaisesRegex(ValueError,'completed tour'):build(dict(study_folder=str(self.folder),options={}),self.root/'package',print,lambda:False)
    def test_missing_original_JPL_sources_is_visible(self):
        report=json.loads((self.folder/'report.json').read_text(encoding='utf-8'));report['source']['ephemeris_sources']={};atomic_json(self.folder/'report.json',report)
        with self.assertRaisesRegex(ValueError,'no JPL source tables'):
            build(dict(study_folder=str(self.folder),cache='unused',options=dict(patch_planet=True,moon_ids=[])),self.root/'package',lambda *a,**kw:None,lambda:False)

if __name__=='__main__':unittest.main()
