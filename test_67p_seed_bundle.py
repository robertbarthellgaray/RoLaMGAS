"""Recompute bundled comet seeds without network access or a private JPL cache."""
from pathlib import Path
import json,unittest
import numpy as np
from mission_search import normalize,routes_for
from dynamics import Model
from community import record_variables
from trajectory_transfer import materialize

ROOT=Path(__file__).resolve().parent
STUDY=ROOT/'studies/67p_rendezvous_20261128'

class EventStates:
    def __init__(self,candidate):self.events=candidate['events']
    def state(self,body,date):
        return np.array(next(e['planet_state_km_kms'] for e in self.events
            if e['body']==body and abs(e['julian_date_tdb']-date)<1e-8))

class CometSeedBundleTests(unittest.TestCase):
    def test_named_presets_reproduce_the_public_seeds_and_costs(self):
        links=json.loads((STUDY/'website_links.json').read_text(encoding='utf-8'))
        seeds={r['id']:r for r in json.loads((ROOT/'community_seed_catalog.json').read_text(encoding='utf-8'))['candidates']}
        reviews=json.loads((STUDY/'review.json').read_text(encoding='utf-8'))
        fixtures=['6dc2ed0b9198_best.json','d96fa7c4da04_terminal_best.json','d96fa7c4da04_extra_best.json']
        for i,(link,fixture) in enumerate(zip(links,fixtures)):
            with self.subTest(preset=link['preset']):
                q=json.loads((STUDY/fixture).read_text(encoding='utf-8'));record=seeds[link['id']]
                config=normalize(json.loads((ROOT/'examples'/(link['preset']+'.json')).read_text(encoding='utf-8')))
                route=routes_for(config)[0];ep=EventStates(q);model=Model(route,config,ep)
                x,branches=record_variables(record,model);actual=model.evaluate(x,branches)
                self.assertTrue(model.accepted(actual))
                self.assertLess(actual['max_vinf_mismatch_mps'],.01)
                self.assertEqual(record['body_ids'][-1],'1000012')
                self.assertAlmostEqual(actual['arrival_vinf_kms'],q['arrival_vinf_kms'],places=7)
                self.assertAlmostEqual(actual['total_dsm_kms'],q['total_dsm_kms'],places=7)
                doc=json.loads((STUDY/reviews[[1,3,4][i]]['transfer_file']).read_text(encoding='utf-8'))
                loaded=materialize(doc['trajectory'],config,route,ep)
                self.assertAlmostEqual(loaded['arrival_vinf_kms'],actual['arrival_vinf_kms'],places=7)

if __name__=='__main__':unittest.main()
