"""Finite lunar sharing retains controls and uses the same safety gates as chemistry."""
import copy,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from community import candidate_batches,download_candidates,MAX_BATCH_BYTES
from mission_search import normalize,routes_for

ROOT=Path(__file__).parent
def fixture():return json.loads((ROOT/'test_fixtures/lunar_shared_early.json').read_text())

class LunarCommunityTests(unittest.TestCase):
    def test_saved_lunar_route_obeys_current_altitude_and_parking_settings(self):
        from lunar_transfer import materialize
        c=normalize(dict(target='Jupiter',sequences=['EMoVEEJ'],lunar_flyby_altitude_km=500))
        with self.assertRaisesRegex(ValueError,'altitude floor'):materialize(fixture(),c,routes_for(c)[0],None)
        c=normalize(dict(target='Jupiter',sequences=['EMoVEEJ'],lunar_parking_altitude_km=300))
        with self.assertRaisesRegex(ValueError,'parking altitude'):materialize(fixture(),c,routes_for(c)[0],None)

    def test_large_records_use_bounded_batches(self):
        rows=[fixture() for _ in range(10)];batches=list(candidate_batches(rows))
        self.assertEqual(sum(map(len,batches)),10);self.assertGreater(len(batches),1)
        for part in batches:self.assertLessEqual(len(json.dumps(dict(candidates=part),separators=(',',':')).encode()),MAX_BATCH_BYTES)

    def test_moon_tour_sharing_registers_the_finite_source(self):
        import mission_sharing
        c=normalize(dict(target='Jupiter',sequences=['EMoVEEJ'],min_c3=0,max_c3=18))
        row=fixture();q=dict(id='b1e1729fcb99',sequence='EMoVEEJ')
        def read(path):return q if Path(path).name=='source_candidate.json' else c
        with tempfile.TemporaryDirectory() as folder,patch('system_mission_transfer.read',side_effect=read),patch('system_mission_transfer.build',return_value={'capsule':'retained'}),patch('mission_sharing.public_record',return_value=row) as make,patch('mission_sharing.publish',return_value={'state':'shared'}) as send:
            mission_sharing.share_tour(Path(folder),Path(folder)/'cache')
        self.assertTrue(make.call_args.args[2]['lunar_departure']);self.assertEqual(send.call_args.args[0]['lunar_solution'],row['lunar_solution'])

    def test_database_routes_are_replayed_without_creating_solar_only_model(self):
        c=normalize(dict(target='Jupiter',sequences=['EMoVEEJ'],launch_start='2039-01-01',launch_end='2042-01-01',min_c3=0,max_c3=18))
        row=fixture();q=dict(id='replayed',status='passes_screening',dates_jd_tdb=row['dates_jd_tdb'],lunar_departure=dict(maximum_velocity_gap_mps=0),**row['metrics'])
        with tempfile.TemporaryDirectory() as folder,patch('community.RESOURCE_ROOT',Path(folder)),patch('community.settings',return_value=dict(use_candidates=True,share_candidates=False,endpoint='https://example.test')),patch('community.exchange',return_value=dict(candidates=[row])) as fetch,patch('lunar_transfer.materialize',return_value=q) as replay,patch('dynamics.Model',side_effect=AssertionError('Moon converted to Lambert waypoint')):
            result=download_candidates(c,routes_for(c),object())
        self.assertEqual(len(result['accepted']),1);replay.assert_called_once();self.assertIn('limit=2',fetch.call_args.args[0]);self.assertIn('sequences=EMoVEEJ',fetch.call_args.args[0]);self.assertTrue(q['community_source']['revalidated'])

    def test_failed_replay_and_current_red_limits_are_not_reused(self):
        c=normalize(dict(target='Jupiter',sequences=['EMoVEEJ'],min_c3=0,max_c3=18));row=fixture()
        with tempfile.TemporaryDirectory() as folder,patch('community.RESOURCE_ROOT',Path(folder)),patch('community.settings',return_value=dict(use_candidates=True,share_candidates=False,endpoint='https://example.test')),patch('community.exchange',return_value=dict(candidates=[row])),patch('lunar_transfer.materialize',side_effect=ValueError('Arc replay failed')):
            self.assertFalse(download_candidates(c,routes_for(c),object())['accepted'])

    def test_gate_returns_saved_matches_before_any_lunar_optimization(self):
        from lunar_search import run
        c=normalize(dict(target='Jupiter',sequences=['EMoVEEJ'],min_c3=0,max_c3=18))
        q=dict(id='a'*12,status='passes_screening',launch_c3_km2_s2=8,lunar_departure={},community_source=dict(library='online'))
        with tempfile.TemporaryDirectory() as folder,patch('mission_search.get_ephemerides',return_value=object()),patch('live_gallery.LiveGallery') as live,patch('community.download_candidates',return_value=dict(accepted=[q],near_misses=[],online_status='available',downloaded_records=1)),patch('lunar_search.reference_pool',side_effect=AssertionError('Optimizer started')):
            root=Path(folder);run(c,routes_for(c),root,managed=True,database_gate=lambda r:False)
            self.assertFalse(json.loads((root/'database_first.json').read_text())['cpu_search_started'])
            self.assertEqual(len(json.loads((root/'results.json').read_text())['candidates']),1)

if __name__=='__main__':unittest.main()
