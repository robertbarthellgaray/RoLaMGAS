"""Regression checks for lunar timing, replay and desktop event order."""
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from candidate_status import red_reason
from lunar_earth_pair import encounter_arcs
from lunar_event_windows import compile_windows, dates, satisfied
from lunar_resonance import SEQUENCES, search
from lunar_transfer import checked
from mission_search import load_database, normalize, resolve_route, routes_for


class LunarReturnTests(unittest.TestCase):
    def setUp(self):
        self.records=json.loads((Path(__file__).parent/'departure_seeds/lunar_earth_loops.json').read_text())

    def test_burn_position_controls_local_pair(self):
        for seq in SEQUENCES:
            r=resolve_route(seq,load_database())
            self.assertEqual(r['dsm_legs'],[0])
            self.assertEqual(r['bodies'],['Earth','Earth','Jupiter'])
            self.assertEqual(r['earth_first'],seq=='EdvEMoJ')
            self.assertEqual(r['lunar_mode']=='early_departure',seq=='EModvEJ')
        self.assertEqual(resolve_route('EMoEJ',load_database())['lunar_mode'],'paired_return')
        for invalid in ['EdvEMo','EMoMoEJ','EVMoJ','EdvMoJ']:
            with self.assertRaises(ValueError):resolve_route(invalid,load_database())

    def test_seed_identity_gap_and_time_order(self):
        self.assertEqual({r['sequence'] for r in self.records},set(SEQUENCES))
        for r in self.records:
            checked(r)
            seq=r['sequence']
            t=r['dates_jd_tdb']
            late=seq=='EdvEMoJ'
            early=seq=='EModvEJ'
            self.assertEqual(r['body_ids'],['399','399','301','599'] if late else ['399','301','399','599'])
            i=0 if early else 1
            gap=(t[i+1]-t[i])*24
            self.assertTrue(0<gap<=48)
            self.assertGreater(t[2]-t[0],600.)
            q=dict(sequence=seq,dates_jd_tdb=t,lunar_departure=dict(model_kind=r['lunar_solution']['model_kind'],
                   patch=dict(pair_gap_hours=gap)))
            self.assertIsNone(red_reason(q))
            self.assertIsNotNone(red_reason(q,dict(lunar_earth_max_gap_hours=gap/2)))
            if late:
                with self.assertRaises(ValueError):checked(dict(r,body_ids=['399','301','399','599']))

    def test_exact_windows_follow_the_earth_first_branch(self):
        route=resolve_route('EdvEMoJ',load_database())
        w=compile_windows(route,[[v,v] for v in [1,366,731,731.5,1500]])
        self.assertEqual(w['names'],['Earth','Earth','Moon','Jupiter'])
        self.assertEqual(w['dsms'],{'0':[366,366]})
        model=type('Model',(),{'constraints':dict(lunar_event_windows=w)})()
        q=dict(model_kind='lunar_earth_pair',launch_date=1.,dates=[1500],dsms=[dict(leg_index=0,julian_date_tdb=366)],
               patch=dict(earth_first=True,epoch=731.5,earth_periapsis_jd_tdb=731))
        self.assertEqual(dates(model,q),[1,731,731.5,1500])
        self.assertTrue(satisfied(model,q))
        q['patch']['earth_first']=False
        self.assertFalse(satisfied(model,q))

    def test_coasts_split_the_correct_earth_arc(self):
        y=np.zeros(6)
        def edge(t,u):
            return dict(date=t,moon_boundary_date=u,heliocentric_state=y,parent_local_state=y,moon_local_state=y)
        for outbound,peri,names in [(True,1,'EEMME'),(False,5,'EMMEE')]:
            p=dict(earth_first=outbound,epoch=3.,inbound=edge(0,2),outbound=edge(6,4),
                   peri_state=y,earth_periapsis_jd_tdb=peri,earth_periapsis_state=y)
            arcs=list(encounter_arcs(p,lambda t:y))
            self.assertEqual(''.join(row[0][0] for row in arcs),names)
            self.assertTrue(all(b>a for _,a,b,_,_ in arcs))
            self.assertEqual([a[2] for a in arcs[:-1]],[a[1] for a in arcs[1:]])

    def test_early_seed_only_replayed_inside_limits(self):
        c=normalize(dict(target='Jupiter',sequences=['EModvEJ'],launch_start='2039-12-01',launch_end='2039-12-31',
                         max_c3=24.,min_c3=0.,max_years=5.,max_single_dsm_kms=.7))
        r=routes_for(c)[0]
        def run():
            return list(search(c,r,None,lambda:False,lambda *args:None))
        def replay(record,*args):
            return dict(status='passes_screening',dates_jd_tdb=record['dates_jd_tdb'])
        with patch('lunar_resonance.references',return_value=[]),patch('relative_ephemeris.cached_vectors'),patch('lunar_transfer.materialize',side_effect=replay):
            self.assertTrue(run())
            c['max_single_dsm_kms']=.4
            self.assertFalse(run())
