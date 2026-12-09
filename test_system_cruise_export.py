from pathlib import Path
import json,tempfile,unittest,hashlib,zipfile
from unittest.mock import patch
import numpy as np
from ephemeris import atomic_json,DAY
from system_cruise_export import prepare,verify_handoff
from system_ops_export import build,validate_options
from test_system_tour_continuation import ContinuationTests,ID


def add_cruise(fixture):
    folder=fixture.old;report=json.loads((folder/'report.json').read_text(encoding='utf-8'))
    candidate=json.loads((folder/'source_candidate.json').read_text(encoding='utf-8'))
    b=folder/'source_export';b.mkdir();epoch=report['start_jd_tdb'];planet=np.array([1e9,2e9,-3e7,1.,-1.,.5])
    incoming=fixture.y.copy();incoming[4]+=.9;heliocentric=planet+incoming
    arrival=dict(body='Neptune',epoch_jd_tdb=epoch,position_km=incoming[:3].tolist(),velocity_kms=incoming[3:].tolist(),planet_state_km_kms=planet.tolist(),heliocentric_state_km_kms=heliocentric.tolist())
    atomic_json(b/'arrival_state.json',arrival)
    source=[dict(raw_file='synthetic.txt',npz_sha256='fixture')]
    upstream=dict(candidate_id=ID,source_candidate_sha256=hashlib.sha256((folder/'source_candidate.json').read_bytes()).hexdigest(),numerical_validation_passed=True,arrival_state=arrival,start_jd_tdb=epoch-10,end_jd_tdb=epoch,ephemeris_sources=dict(Neptune=source))
    atomic_json(b/'integration_report.json',upstream)
    np.savetxt(b/'trajectory.xyzv',np.array([[epoch-10,*heliocentric],[epoch,*heliocentric]]),fmt='%.12f')
    report['source'].update(baseline_folder=str(b),arrival_state_sha256=hashlib.sha256((b/'arrival_state.json').read_bytes()).hexdigest(),ephemeris_sources=dict(Neptune=source))
    report['burns'][0].update(delta_v_kms=[0,-.9,0],magnitude_mps=900.)
    atomic_json(folder/'report.json',report)
    return report,candidate,b,planet


def fake_patches(root,parent,moons,start,end,cache,sources,options,progress,cancel,events,**kwargs):
    epoch,planet=kwargs['parent_anchor'];a=min(start,kwargs['parent_start']);times=np.array([a,epoch,end]);states=np.array([planet.copy() for _ in times]);states[:,:3]+=(times-epoch)[:,None]*DAY*planet[3:]
    np.savetxt(root/'data/jpl_neptune.xyzv',np.c_[times,states],fmt='%.12f')
    return dict(patches=[dict(body=parent,center='Sol',original_properties={'EllipticalOrbit':' EllipticalOrbit { Period 164.8 SemiMajorAxis 30.1 }'},files=['jpl_neptune_patch.ssc','data/jpl_neptune.xyzv'],start_jd_tdb=a,end_jd_tdb=end)])


class CruiseExportTests(unittest.TestCase):
    def setUp(self):
        self.f=ContinuationTests();self.f.setUp();self.report,self.q,self.baseline,self.planet=add_cruise(self.f)
    def tearDown(self):self.f.tearDown()
    def prepared(self):return prepare(self.f.old,self.report,self.f.rows,self.q,self.f.root/'cache')
    def test_whole_mission_timeline_keeps_exact_source_files_and_charges_capture(self):
        request=dict(study_folder=str(self.f.old),cache='unused',options=dict(model='RTG',patch_planet=True,moon_ids=[]))
        with patch('system_ops_export.make_patches',side_effect=fake_patches):result=build(request,self.f.root/'package',lambda *a,**kw:None,lambda:False)
        m=result['manifest'];self.assertTrue(m['complete_mission']);self.assertTrue(m['options']['patch_planet']);self.assertEqual(m['start_jd_tdb'],self.f.start-10)
        self.assertEqual(m['system_start_jd_tdb'],self.f.start);self.assertTrue(m['frame_handoff']['passed']);self.assertAlmostEqual(m['frame_handoff']['capture_burn_mps'],900.)
        self.assertLess(m['frame_handoff']['position_jump_km'],.001);self.assertLess(m['frame_handoff']['unaccounted_velocity_jump_mps'],.001)
        with zipfile.ZipFile(self.f.root/'package'/result['package_filename']) as z:
            prefix=result['addon_name']+'/';ssc=z.read(prefix+result['addon_name']+'.ssc').decode()
            self.assertIn('Timeline [',ssc);self.assertIn('Center "Sol"',ssc);self.assertIn('Center "Sol/Neptune"',ssc);self.assertEqual(ssc.count('SampledTrajectory'),2)
            self.assertEqual(m['interplanetary_source_hashes']['trajectory.xyzv'],hashlib.sha256((self.baseline/'trajectory.xyzv').read_bytes()).hexdigest())
            self.assertEqual(len(m['playback']['cruise_chunks']),1)
            self.assertNotIn(prefix+'data/trajectory.xyzv',z.namelist())
            self.assertEqual(m['source_trajectory_sha256'],hashlib.sha256((self.f.old/'trajectory.xyzv').read_bytes()).hexdigest())
            self.assertIn(prefix+'reports/interplanetary/integration_report.json',z.namelist());self.assertIn(prefix+'reports/frame_handoff.json',z.namelist())
    def test_moved_source_can_recover_only_matching_cached_arrival(self):
        report=dict(self.report,source=dict(self.report['source'],baseline_folder=str(self.f.root/'missing')))
        moved=self.f.root/'moved';self.baseline.rename(moved)
        cache=self.f.root/'cache';(cache/'system_arrivals').mkdir(parents=True);atomic_json(cache/'system_arrivals/saved.json',dict(folder=str(moved)))
        cruise=prepare(self.f.old,report,self.f.rows,self.q,cache);self.assertEqual(cruise['folder'],moved)
    def test_missing_or_modified_cruise_is_not_silently_omitted(self):
        with (self.baseline/'arrival_state.json').open('a') as f:f.write(' ')
        with self.assertRaisesRegex(ValueError,'missing or changed'):self.prepared()
    def test_wrong_capture_position_or_unrecorded_velocity_reset_is_rejected(self):
        for index in (1,5):
            rows=self.f.rows.copy();rows[0,index]+=1.
            with self.assertRaisesRegex(ValueError,'tour start|do not join'):prepare(self.f.old,self.report,rows,self.q,'unused')
    def test_unvalidated_upstream_rejected(self):
        data=json.loads((self.baseline/'integration_report.json').read_text());data['numerical_validation_passed']=False;atomic_json(self.baseline/'integration_report.json',data)
        with self.assertRaisesRegex(ValueError,'numerical validation'):self.prepared()
    def test_written_planet_patch_is_required_and_position_jump_is_rejected(self):
        cruise=self.prepared();root=self.f.root/'output';(root/'data').mkdir(parents=True)
        with self.assertRaisesRegex(ValueError,'requires a JPL'):verify_handoff(cruise,dict(patches=[]),root,'Neptune')
        meta=fake_patches(root,'Neptune',[],self.f.start-3,self.f.start+3,None,None,None,None,None,None,parent_anchor=(self.f.start,self.planet),parent_start=self.f.start-10)
        data=np.loadtxt(root/'data/jpl_neptune.xyzv');data[:,1]+=100.;np.savetxt(root/'data/jpl_neptune.xyzv',data,fmt='%.12f')
        with self.assertRaisesRegex(ValueError,'would jump'):verify_handoff(cruise,meta,root,'Neptune')
    def test_destination_patch_can_be_disabled_without_claiming_celestia_continuity(self):
        self.assertFalse(validate_options(dict(patch_planet=False),'Neptune')['patch_planet'])
        request=dict(study_folder=str(self.f.old),cache='unused',options=dict(model='RTG',patch_planet=False,moon_ids=[],cruise_planets=[]))
        with patch('system_ops_export.make_patches') as make:
            result=build(request,self.f.root/'unpatched',lambda *a,**kw:None,lambda:False)
        make.assert_not_called();m=result['manifest'];self.assertEqual(m['planet_moon_patches']['patches'],[])
        self.assertIsNone(m['frame_handoff']['passed']);self.assertTrue(m['frame_handoff']['source_continuity_passed']);self.assertFalse(m['frame_handoff']['celestia_frame_verified'])
        with zipfile.ZipFile(self.f.root/'unpatched'/result['package_filename']) as z:
            self.assertIn('Destination patch disabled',z.read(result['addon_name']+'/README.txt').decode())

    def test_cruise_planet_selection_is_independent_of_destination(self):
        request=dict(study_folder=str(self.f.old),cache='unused',options=dict(model='RTG',patch_planet=False,moon_ids=[],cruise_planets=['Earth']))
        events=[dict(body='Earth',julian_date_tdb=self.f.start-5),dict(body='Venus',julian_date_tdb=self.f.start-4)]
        source=json.loads((self.baseline/'integration_report.json').read_text());source['ephemeris_sources'].update(Earth=[],Venus=[])
        # Nonempty provenance so the selected planet reaches the patch builder.
        source['ephemeris_sources'].update(Earth=[dict(raw_file='earth')],Venus=[dict(raw_file='venus')]);atomic_json(self.baseline/'integration_report.json',source)
        with patch('celestia_playback.event_epochs',return_value=(events,[])),patch('system_ops_export.make_patches',return_value=dict(patches=[])) as make:
            result=build(request,self.f.root/'selected',lambda *a,**kw:None,lambda:False)
        self.assertEqual(make.call_count,1);self.assertEqual(make.call_args.args[1],'Earth');self.assertTrue(make.call_args.args[7]['patch_planet'])
        self.assertFalse(result['manifest']['options']['patch_planet'])

    def test_cruise_planet_validation_and_default(self):
        self.assertIsNone(validate_options({},'Neptune')['cruise_planets'])
        self.assertEqual(validate_options(dict(cruise_planets=['Earth','Earth','Neptune']),'Neptune')['cruise_planets'],['Earth'])
        for value in ['Earth',['not-a-planet'],[None]]:
            with self.assertRaisesRegex(ValueError,'valid cruise'):validate_options(dict(cruise_planets=value),'Neptune')


if __name__=='__main__':unittest.main()
