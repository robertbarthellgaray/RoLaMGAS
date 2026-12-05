"""Continuation and system packaging must be bound to the selected run/job."""
import bootstrap  # noqa: F401
from pathlib import Path
import json,hashlib,shutil,unittest
from unittest.mock import patch
import numpy as np
from ephemeris import atomic_json
from test_system_ops_api import SystemOpsApiTests,ID,JOB

class ExtendedApiTests(SystemOpsApiTests):
    def parent(self):
        out=self.run/'system_ops'/ID/JOB;out.mkdir(parents=True)
        shutil.copy2(self.candidate,out/'source_candidate.json');atomic_json(out/'source_config.json',{})
        atomic_json(out/'status.json',dict(state='finished',started_unix=1))
        report=dict(parent='Jupiter',complete=True,numerical_validation_passed=True,passes_moon_altitude_floor=True,
            source=dict(candidate_id=ID),source_candidate_sha256=hashlib.sha256(self.candidate.read_bytes()).hexdigest(),
            total_correction_mps=20.,start_jd_tdb=2460000.,end_jd_tdb=2460001.)
        atomic_json(out/'report.json',report);atomic_json(out/'preview.json',{})
        rows=np.array([[2460000.,100000,0,0,0,1,0],[2460001.,99000,1000,0,0,1,0]])
        np.savetxt(out/'trajectory.csv',rows,delimiter=',',header='julian_date_tdb,x_km,y_km,z_km,vx_kms,vy_kms,vz_kms',comments='')
        np.savetxt(out/'trajectory.xyzv',rows)
        return out
    def test_continue_creates_separate_job_with_trusted_parent_and_hashes(self):
        old=self.parent();before={p.name:p.read_bytes() for p in old.iterdir()}
        with patch('gui.subprocess.Popen',return_value=self.process()):
            result=self.app.start_system_ops('fixture',ID,dict(duration_days=30,max_total_correction_mps=50.),JOB)
        self.assertNotEqual(result['job'],JOB);out=self.run/result['file_base'];request=json.loads((out/'request.json').read_text(encoding='utf-8'))
        self.assertEqual(Path(request['continuation_folder']),old)
        self.assertEqual(request['options']['duration_days'],30.)
        self.assertEqual(request['continuation_hashes']['trajectory.xyzv'],hashlib.sha256(before['trajectory.xyzv']).hexdigest())
        for name,data in before.items():self.assertEqual((old/name).read_bytes(),data)
    def test_continue_rejects_bad_job_and_budget_below_spent(self):
        self.parent()
        with self.assertRaises(ValueError):self.app.start_system_ops('fixture',ID,{},'../escape')
        with self.assertRaisesRegex(ValueError,'below the amount already spent'):
            self.app.start_system_ops('fixture',ID,dict(max_total_correction_mps=10.),JOB)
    def test_package_runs_separate_worker_and_returns_its_own_download_path(self):
        self.parent();self.module.usable_moons=lambda parent:[]
        with patch('gui.subprocess.Popen',return_value=self.process()) as launch:
            result=self.app.package_system_ops('fixture',ID,JOB,dict(patch_planet=False,moon_ids=[]))
        self.assertEqual(result['state'],'running');self.assertIn('/packages/',result['file_base'])
        self.assertIn('system_ops_export.py',' '.join(launch.call_args.args[0]))
        with self.assertRaises(ValueError):self.app.system_package_status('fixture',ID,JOB,'../bad')

if __name__=='__main__':unittest.main()
