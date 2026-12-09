"""Proposal data are usable across windows without inventing published epochs."""
from pathlib import Path
import json,unittest
import numpy as np
from proposal_seed_catalog import catalog,augment_database
from historical_seeds import references,timing_guess,matching_references
from mission_search import load_database,normalize,routes_for,resolve_route
from dynamics import Model
from ephemeris import jd

ROOT=Path(__file__).resolve().parent

class NeptuneTitanSeeds(unittest.TestCase):
    def test_reported_energy_and_maneuver_types_are_preserved(self):
        rows=catalog()['missions'];self.assertEqual(len(rows),37)
        for m in rows:
            self.assertTrue(m['seed_eligible']);self.assertTrue(m['sources'])
            self.assertEqual(len(m['planet_leg_days']),len(m['bodies'])-1)
            self.assertTrue(all(t>0 for t in m['planet_leg_days']))
            if m.get('launch_vinf_kms'):
                self.assertAlmostEqual(m['c3'],m['launch_vinf_kms']**2)
                self.assertNotIn('dates',m)
            if m.get('source_burn_kind')=='PF':
                self.assertTrue(m['powered_flybys']);self.assertNotIn('dsm_events',m)
                self.assertIn('three days',m['note'])
        direct=next(m for m in rows if m['sequence']=='EN')
        self.assertEqual(direct['c3'],156.25) # 12.5², not the 8.87 km/s LEO impulse

    def test_partial_and_conflicting_dates_remain_explicit(self):
        rows=catalog()['missions'];foldouts=[m for m in rows if m['id'].startswith('titan_explorer_foldout')]
        self.assertEqual(len(foldouts),3)
        for m in foldouts:
            self.assertEqual(m['dates'][0],'2018-08-26');self.assertIn('Analyst',m['c3_basis'])
            self.assertEqual(m['planet_leg_days'],[jd(b)-jd(a) for a,b in zip(m['dates'],m['dates'][1:])])
            self.assertEqual(m['planet_leg_days'][3],1463.)
        september=next(m for m in rows if m['id']=='titan_explorer_2007_05')
        self.assertEqual(september['launch_start'],'2018-09-30');self.assertEqual(september['c3'],14.7)
        self.assertNotIn('dates',september)

    def test_all_presets_roundtrip_and_source_cadence_fits_without_clipping(self):
        names={m['name'] for m in references()};db=load_database()
        for m in catalog()['missions']:
            with self.subTest(mission=m['id']):
                self.assertIn(m['name'],names)
                settings=json.loads((ROOT/'examples'/('proposal_'+m['id']+'.json')).read_text())
                config=normalize(settings);route=routes_for(config)[0]
                epoch=jd((m.get('dates') or [m['launch_start']])[0])
                plain=dict(config,launch_jd=[epoch,epoch],event_windows_jd=None,arrival_window_jd=None)
                model=Model(route,plain,None);point=timing_guess(model,np.full(model.dimension,.5),m)
                np.testing.assert_allclose(np.diff(model.dates(point)),m['planet_leg_days'],atol=1e-8)
                if m.get('powered_flybys'):
                    self.assertTrue(config['powered_flybys'])
                    self.assertGreater(config['max_powered_flyby_kms'],m['reference_dsm_total_kms'])

    def test_resonance_envelopes_and_existing_user_route_data_survive(self):
        raw=json.loads((ROOT/'sequence_database.json').read_text());original=json.dumps(raw,sort_keys=True)
        raw['sequences'][0]['custom_note']='keep me';snapshot=json.dumps(raw,sort_keys=True);result=augment_database(raw)
        self.assertEqual(result['sequences'][0]['custom_note'],'keep me')
        self.assertEqual(json.dumps(raw,sort_keys=True),snapshot)
        r=resolve_route('EdvEJN',result)
        self.assertGreaterEqual(r['leg_days'][0][1],5*365.256363004)
        v=resolve_route('EVVVJN',result)
        self.assertGreaterEqual(v['leg_days'][2][1],5*224.701)
        self.assertNotIn('custom_note',json.loads(original)['sequences'][0])

    def test_future_search_reuses_synodic_phase_and_matching_prefix(self):
        config=normalize(dict(target='Jupiter',sequences=['EVEEJ'],launch_start='2033-01-01',launch_end='2035-01-01'))
        model=Model(routes_for(config)[0],config,None)
        source=next(m for m in catalog()['missions'] if m['id']=='hughes_2013_18')
        self.assertIn(source['name'],[m['name'] for m in matching_references(model)])
        point=timing_guess(model,np.full(model.dimension,.1),source);dates=model.dates(point)
        self.assertTrue(config['launch_jd'][0]<=dates[0]<=config['launch_jd'][1])
        cycles=(dates[0]-jd(source['launch_start']))/source['launch_repeat_days']
        self.assertAlmostEqual(cycles,round(cycles),places=8)
        np.testing.assert_allclose(np.diff(dates),source['planet_leg_days'][:4],atol=1e-8)
        narrow=dict(config,launch_jd=[jd('2034-04-01'),jd('2034-04-02')])
        fixed=Model(routes_for(config)[0],narrow,None)
        out=timing_guess(fixed,np.full(fixed.dimension,.2),source)
        self.assertTrue(narrow['launch_jd'][0]<=fixed.dates(out)[0]<=narrow['launch_jd'][1])

    def test_jpl_initializations_replay_offline_and_clear_flyby_limits(self):
        from dynamics import kepler
        from ephemeris import DAY
        verified=json.loads((ROOT/'departure_seeds/neptune_titan_verified.json').read_text())['missions']
        self.assertEqual({m['sequence'] for m in verified},{'EN','EJN'})
        names={m['name'] for m in references()}
        for m in verified:
            self.assertIn(m['name'],names)
            class States:
                def state(self,body,date):
                    return np.array(next(e['planet_state_km_kms'] for e in m['reference_events'] if e['body']==body and abs(e['julian_date_tdb']-date)<1e-7))
            c=normalize(dict(target='Neptune',sequences=[m['sequence']],launch_start=m['dates'][0],launch_end=m['dates'][0],event_windows=[[d,d] for d in m['dates']],min_c3=0,max_c3=200,max_years=15,max_arrival_vinf_kms=15,vinf_tolerance_mps=.01,minimum_altitude_km=dict(Jupiter=100000.)))
            model=Model(routes_for(c)[0],c,States());q=model.evaluate(np.full(model.dimension,.5),[(0,True)]*(len(m['dates'])-1))
            self.assertTrue(model.accepted(q));self.assertAlmostEqual(q['launch_c3_km2_s2'],m['c3'],places=7)
            self.assertAlmostEqual(q['arrival_vinf_kms'],m['vinf'],places=7)
            for coast,event in zip(q['segments'],q['events'][1:]):
                r,_=kepler(np.array(coast['r']),np.array(coast['v']),(coast['end_jd']-coast['start_jd'])*DAY)
                self.assertLess(np.linalg.norm(r-np.array(event['planet_state_km_kms'][:3])),.1)

if __name__=='__main__':unittest.main(verbosity=2)
