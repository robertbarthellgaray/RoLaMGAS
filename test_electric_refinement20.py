import bootstrap
from pathlib import Path
import tempfile,json,hashlib,unittest
from electric_refinement import request
from electric_search import normalize_search,seed_pool

class ElectricRefinementTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.runs=Path(self.temp.name)
        self.case=self.runs/'fixture'/'electric'/'abcdef012345'/'candidates'/'123456abcdef';self.case.mkdir(parents=True)
        self.nodes=[dict(body=body,periapsis_jd_tdb=date,peri_r_km=[100000,0,0],peri_v_kms=[0,0,5]) for body,date in [('Earth',2460000.),('Earth',2461000.),('Uranus',2464000.)]]
        self.plan=dict(name='Selected controls fixture',sequence='EdvEdvU',nodes=self.nodes)
        self.vehicle=dict(initial_mass_kg=6000.,minimum_mass_kg=4000.,thrust_limit_n=1.2)
        self.options=dict(vehicle_preset='flagship',vehicle=self.vehicle,compute_backend='gpu',cpu_workers=1,cutoff_jd_tdb=2461300.)
        self.controls=dict(edges_days=[0,1000],controls=[[.1,.2,.3]])
        for name,data in [('plan.json',self.plan),('options.json',self.options),('electric_report.json',dict(feasible=True,launch_c3_km2_s2=30.,arrival_vinf_kms=6.))]+[(f'leg_{i:02d}_controls.json',self.controls) for i in (1,2)]:
            (self.case/name).write_text(json.dumps(data),encoding='utf-8')
        (self.case/'trajectory.xyzv').write_text('# physical samples fixture\n',encoding='utf-8')
        digest=lambda name:hashlib.sha256((self.case/name).read_bytes()).hexdigest()
        self.q=dict(id='123456abcdef',electric_source=dict(run='fixture',job='abcdef012345',case='123456abcdef',plan_sha256=digest('plan.json'),trajectory_sha256=digest('trajectory.xyzv'),controls_sha256={f'leg_{i:02d}_controls.json':digest(f'leg_{i:02d}_controls.json') for i in (1,2)}))
    def test_selected_controls_hardware_and_date_windows_are_preserved(self):
        options,search=request(self.q,dict(electric_search=dict(minimum_c3=25.,maximum_c3=35.)),self.runs,30.,'inclination')
        self.assertEqual(options['vehicle'],self.vehicle);self.assertEqual(search['objective'],'inclination')
        self.assertEqual(search['date_windows_jd'],[[n['periapsis_jd_tdb']-30,n['periapsis_jd_tdb']+30] for n in self.nodes])
        self.assertEqual(search['minimum_c3'],25.);self.assertEqual(search['maximum_c3'],35.)
        normalized=normalize_search(search);seeds=seed_pool(normalized)
        self.assertEqual(len(seeds),1);self.assertEqual(seeds[0]['warm_plan']['warm_controls'],[self.controls,self.controls])
        self.assertEqual(search['refinement_source']['candidate_id'],self.q['id'])
    def test_changed_controls_cannot_refine_the_wrong_physical_history(self):
        (self.case/'leg_01_controls.json').write_text('{}',encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'controls changed'):request(self.q,{},self.runs)
    def test_unconnected_source_cannot_be_refined_as_a_passing_seed(self):
        (self.case/'electric_report.json').write_text('{"feasible":false}',encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'fully connected'):request(self.q,{},self.runs)

if __name__=='__main__':unittest.main()
