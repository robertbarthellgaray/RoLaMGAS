import json
import unittest
from pathlib import Path
from types import SimpleNamespace
import numpy as np
from ephemeris import jd
from mission_search import normalize,routes_for,resolve_route,load_database
from lunar_event_windows import compile_windows,residual,satisfied,fit,references


class LunarWindowsTests(unittest.TestCase):
    def setUp(self):
        self.preset=json.loads(Path('examples/juice_lunar_earth_2023.json').read_text())
        self.c=normalize(self.preset)

    def test_actual_eight_line_juice_input_is_accepted(self):
        self.assertEqual(routes_for(self.c)[0]['id'],'EdvMoEVEEJ')
        w=self.c['lunar_event_windows']
        self.assertEqual(w['names'],['Earth','Moon','Earth','Venus','Earth','Earth','Jupiter'])
        self.assertEqual(w['dsms']['0'][0],jd('2023-11-17'))
        self.assertEqual(w['bodies'][1][0],jd('2024-08-19'))
        self.assertEqual(w['bodies'][2][0],jd('2024-08-20'))

    def test_body_only_input_is_compatible_and_errors_list_actual_events(self):
        route=routes_for(self.c)[0];windows=self.c['event_windows_jd']
        w=compile_windows(route,[windows[0],*windows[2:]])
        self.assertEqual(len(w['bodies']),7);self.assertEqual(w['dsms'],{})
        with self.assertRaisesRegex(ValueError,'Keep Moon and Earth on separate lines'):
            compile_windows(route,windows[:6])

    def test_moon_earth_and_dsm_are_each_hard_acceptance_constraints(self):
        model=SimpleNamespace(constraints=self.c)
        w=self.c['lunar_event_windows'];times=[sum(x)/2 for x in w['bodies']]
        q=dict(model_kind='lunar_earth_pair',launch_date=times[0],patch=dict(epoch=times[1],earth_periapsis_jd_tdb=times[2]),dates=times[3:],dsms=[dict(leg_index=0,julian_date_tdb=sum(w['dsms']['0'])/2)])
        self.assertTrue(satisfied(model,q))
        for field in ['epoch','earth_periapsis_jd_tdb']:
            old=q['patch'][field];q['patch'][field]=old+2
            self.assertFalse(satisfied(model,q));q['patch'][field]=old
        q['dsms'][0]['julian_date_tdb']+=2
        self.assertFalse(satisfied(model,q))

    def test_fixed_epochs_are_eliminated_without_loosening_dates(self):
        # An implicit Earth closest approach remains a residual; independently
        # controlled launch/Moon/arrival epochs are exactly fixed.
        w=dict(bodies=[[10,10],[20,20],[21,21],[30,30]],dsms={})
        model=SimpleNamespace(constraints={'lunar_event_windows':w},epoch=19.,reference={'dates_jd_tdb':[10.,21.,30.]},dates=np.array([30.]))
        model.residual=lambda x,optimize=True:np.array([x[1]-2.,x[0]-1.,x[5],x[6]])
        result=fit(model,np.zeros(7),np.full(7,-100.),np.full(7,100.),30,paired=True)
        self.assertEqual(result[0],1.);self.assertEqual(result[5],0.);self.assertEqual(result[6],0.)
        self.assertAlmostEqual(result[1],2.,places=7)

    def test_stale_derived_windows_are_not_reused_after_edit(self):
        raw=dict(self.c);raw.pop('event_windows');raw.pop('event_windows_jd');raw['sequences']=['EMoJ']
        c=normalize(raw)
        self.assertNotIn('lunar_event_windows',c)


if __name__=='__main__':unittest.main()
