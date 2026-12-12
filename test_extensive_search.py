import unittest,copy,tempfile,json
from unittest.mock import patch,Mock
from pathlib import Path
from extensive_search import plan
from mission_search import normalize,routes_for
from extensive_search import stage,warm_candidates,lunar_controls

class ExtensiveTests(unittest.TestCase):
 def test_new_layouts_and_bounded_effort_do_not_mutate_original(self):
  raw=dict(target='Jupiter',sequences=['EVEEJ'],launch_start='2033-01-01',launch_end='2034-01-01',max_dsm_kms=0,minimum_altitude_km={'Venus':200})
  before=copy.deepcopy(raw);p=plan(raw,Path('.'));self.assertEqual(raw,before)
  self.assertIn('EdvVdvEdvEdvJ',p['added_sequences']);self.assertGreater(p['request']['max_dsm_kms'],0)
  self.assertEqual(p['request']['minimum_altitude_km']['Venus'],200)
  self.assertLessEqual(p['request']['workers'],normalize(raw)['workers'])
 def test_close_moon_earth_pairs_get_no_internal_dsm(self):
  p=plan(dict(target='Jupiter',sequences=['EMoEVEEJ']),Path('.'))
  self.assertIn('EMoEdvVdvEdvEdvJ',p['added_sequences'])
  self.assertNotIn('EdvMo',','.join(p['added_sequences']));self.assertNotIn('ModvE',','.join(p['added_sequences']))
 def test_fixed_dates_survive_and_new_layout_still_validates(self):
  raw=dict(target='Jupiter',sequences=['EJ'],event_windows=[['2030-01-01']*2,['2032-01-01']*2])
  p=plan(raw,Path('.'));self.assertEqual(p['request']['event_windows'],raw['event_windows'])
  self.assertEqual(p['request']['sequences'],['EdvJ']);routes_for(normalize(p['request']))
 def test_frozen_search_is_not_silently_unlocked(self):
  with self.assertRaises(ValueError):plan(dict(target='Jupiter',sequences=['EJ'],local_refinement={'bad':'data'}),Path('.'))
 def test_retry_stages_near_misses_without_using_identical_request_recovery(self):
  from gui import App
  with tempfile.TemporaryDirectory() as folder,patch('gui.HERE',Path(folder)):
   app=App();source=app.folder('old');source.mkdir(parents=True)
   raw=dict(target='Jupiter',sequences=['EJ'],launch_start='2033-01-01',launch_end='2034-01-01');c=normalize(raw);routes=routes_for(c)
   q=dict(sequence='EJ',bodies=['Earth','Jupiter'],branches=[[0,True]],dates_jd_tdb=[c['launch_jd'][0]+10,c['launch_jd'][0]+800],x=[.5,.5])
   for name,value in [('request.json',raw),('run_manifest.json',dict(config=c,routes=routes)),('results.json',dict(candidates=[],near_misses=[q]))]:(source/name).write_text(json.dumps(value))
   process=Mock();process.poll.return_value=None
   with patch('gui.subprocess.Popen',return_value=process) as spawn:result=app.extensive_search('old',True)
   self.assertNotIn('--recover-from',spawn.call_args.args[0])
   output=app.folder(result['run']);self.assertTrue((output/'extensive_seed_results.json').is_file())
   new=normalize(json.loads((output/'request.json').read_text()));starts=warm_candidates(output,new,routes_for(new));burned=next(q for q in starts if q['sequence']=='EdvJ')
   self.assertEqual(burned['x'][-4:],[.99,.5,.5,.5]);self.assertEqual(len(burned['x']),6)
 def test_lunar_attempts_become_guesses_not_accepted_candidates(self):
  with tempfile.TemporaryDirectory() as folder:
   source=Path(folder)/'old';source.mkdir();output=Path(folder)/'new';output.mkdir()
   ref=dict(bodies=['Earth','Venus'],dates_jd_tdb=[2460000,2460100],branches=[[0,True]],launch_c3_km2_s2=12)
   manifest=dict(config={},routes=[dict(id='EMoV',dsm_legs=[])])
   for name,value in [('run_manifest.json',manifest),('results.json',dict(candidates=[],near_misses=[]))]:(source/name).write_text(json.dumps(value))
   (source/'lunar_optimizer_attempts.jsonl').write_text(json.dumps(dict(sequence='EMoV',reference=ref,controls=[1,2,3,4,5,6],maximum_velocity_gap_mps=400,outcome='not_connected'))+'\n')
   stage(source,output);guesses=lunar_controls(output,ref,[0]);self.assertEqual(len(guesses),1);self.assertEqual(len(guesses[0]),10)
   np_guesses=guesses[0].tolist();self.assertEqual(np_guesses[-4:],[.5,0,0,0]);self.assertFalse((output/'results.json').exists())

if __name__=='__main__':unittest.main()
