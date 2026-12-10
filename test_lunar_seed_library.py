import copy,json,tempfile,unittest
from pathlib import Path
import numpy as np
from lunar_seed_library import collect,seed_from_candidate,warm_controls


class LunarLibraryTests(unittest.TestCase):
    def candidate(self):
        d=json.loads((Path(__file__).parent/'test_fixtures/lunar_departure_2037.json').read_text(encoding='utf-8'))['result']
        z=d['controls'];d['reference']=dict(bodies=['Earth','Venus'],dates_jd_tdb=[d['patch']['epoch']-z[0]-4,d['dates'][0]-z[5]],branches=[[0,True]],launch_c3_km2_s2=10.359863933)
        return dict(id='fixture',status='passes_screening',sequence='EMoV',lunar_departure=d)

    def test_failed_and_tampered_solutions_are_not_collected(self):
        q=self.candidate();self.assertEqual(seed_from_candidate(q)['sequence'],'EMoV')
        for change in ['failed','energy','audit']:
            x=copy.deepcopy(q)
            if change=='failed':x['status']='feasible_outside_limits'
            elif change=='energy':x['lunar_departure']['patch']['launch_c3_km2_s2']+=1
            else:x['lunar_departure']['numerical_audit']['arcs'][0]['position_error_km']=2
            with self.assertRaises(ValueError):seed_from_candidate(x)

    def test_recollection_is_idempotent_and_contains_no_host_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);run=root/'run';run.mkdir();(run/'results.json').write_text(json.dumps(dict(candidates=[self.candidate()])),encoding='utf-8')
            target=root/'seeds.json'
            self.assertEqual(collect(run,target)['added'],1)
            self.assertEqual(collect(run,target)['added'],0)
            text=target.read_text(encoding='utf-8');self.assertNotIn(str(root),text)
            self.assertEqual(len(json.loads(text)['missions']),1)

    def test_warm_start_can_extend_shared_departure_to_another_planet(self):
        seed=seed_from_candidate(self.candidate());ref=copy.deepcopy(seed['reference']);ref['bodies']+=['Earth','Saturn'];ref['dates_jd_tdb'] += [ref['dates_jd_tdb'][-1]+300,ref['dates_jd_tdb'][-1]+2000]
        ref['branches'] += [[0,True],[0,True]]
        values=warm_controls([seed],ref)
        self.assertEqual(len(values),1);self.assertEqual(len(values[0]),8)
        np.testing.assert_allclose(values[0][:5],seed['controls'][:5])
        np.testing.assert_allclose(values[0][6:],0.)
        ref['dates_jd_tdb'][0]+=100
        self.assertEqual(warm_controls([seed],ref),[])


if __name__=='__main__':unittest.main()
