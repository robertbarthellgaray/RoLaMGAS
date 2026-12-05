import json,tempfile,unittest
from pathlib import Path
import numpy as np
from electric_bridge import migrate_legacy,publish,progress_status
from ephemeris import atomic_json
from moon_targeting import finite_source

class SharedElectricWorkflowTests(unittest.TestCase):
    def test_legacy_study_copy_preserves_chemical_gallery(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/'chemical';job='a'*12;output=root/'electric'/job;output.mkdir(parents=True)
            atomic_json(root/'request.json',dict(target='Jupiter'));atomic_json(root/'live.json',dict(chemical_results=['saved']))
            atomic_json(output/'request.json',dict(options={},target='Jupiter'));atomic_json(output/'plan.json',dict(nodes=[dict(body='Jupiter')]))
            before=(root/'live.json').read_bytes();target=migrate_legacy(root,job)
            self.assertNotEqual(target,root);self.assertEqual((root/'live.json').read_bytes(),before)
            self.assertEqual(json.loads((target/'request.json').read_text())['propulsion_mode'],'electric')
            self.assertEqual(migrate_legacy(root,job),target)
            self.assertIsNone(publish(root,job,dict(state='finished'),[]));self.assertEqual((root/'live.json').read_bytes(),before)

    def test_completed_progress_has_stable_clock_and_all_attempts_done(self):
        s=progress_status(dict(started_unix=100.,_finished_unix=110.),dict(state='finished',total_attempts=3,completed_attempts=0),[])
        self.assertEqual(s['elapsed_seconds'],10);self.assertEqual(s['completed_jobs'],3);self.assertEqual(s['step'],4);self.assertEqual(s['progress_fraction'],1.)

    def test_moon_branch_never_discards_later_electric_thrust(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)/'trajectory.xyzv';rows=np.zeros((5,7));rows[:,0]=2451545.+np.arange(5);rows[:,1]=1e8;np.savetxt(p,rows)
            report=dict(numerical_validation_passed=True,final_encounter_jd_tdb=2451549.,force_segments=[dict(center='Sun',start_jd_tdb=2451545.,end_jd_tdb=2451546.,active_thrust=False),dict(center='Sun',start_jd_tdb=2451546.,end_jd_tdb=2451549.,active_thrust=True)])
            with self.assertRaisesRegex(ValueError,'No Sun-only final coast'):finite_source(p,report)

if __name__=='__main__':unittest.main()
