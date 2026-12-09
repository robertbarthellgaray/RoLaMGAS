import copy,json,math,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from electric_search import normalize_search,resolve_search_options,seed_pool,run_bank
from electric_propulsion import vehicle_presets
from low_thrust import ElectricVehicle,thrust_capacity,initial_state,_propagate
from ephemeris import AU,DAY,MU_SUN,atomic_json

class AutomaticElectricInputs(unittest.TestCase):
    def query(self,**kw):return normalize_search(dict(target='Jupiter',launch_start='2038-12-01',launch_end='2039-01-31',launch_c3=8.,wet_mass_kg=4500.,**kw))

    def test_exact_c3_is_hard_and_survives_normalization_twice(self):
        q=self.query();self.assertEqual(q['minimum_c3'],8.);self.assertEqual(q['maximum_c3'],8.)
        self.assertEqual(q,normalize_search(q))
        for c3 in (-1,float('nan'),float('inf'),251):
            with self.assertRaises(ValueError):normalize_search(dict(target='Jupiter',launch_c3=c3))
        for c3 in (0,2.1025,4.99):self.assertEqual(normalize_search(dict(target='Jupiter',launch_c3=c3))['minimum_c3'],c3)

    def test_mass_and_propellant_must_describe_a_physical_vehicle(self):
        for extra in (dict(wet_mass_kg=0),dict(wet_mass_kg=6000,xenon_mass_kg=6000),dict(wet_mass_kg=6000,xenon_mass_kg=-1),dict(wet_mass_kg=float('nan'))):
            with self.assertRaises(ValueError):normalize_search(dict(target='Jupiter',**extra))
        with self.assertRaisesRegex(ValueError,'disagree'):resolve_search_options(self.query(),dict(vehicle=dict(initial_mass_kg=6000.)))

    def test_automatic_reference_and_seed_need_no_sample_selection(self):
        q=self.query();o=resolve_search_options(q)
        self.assertIsNone(q['seed_id']);self.assertEqual(o['vehicle_preset'],'flagship')
        self.assertEqual(o['vehicle']['initial_mass_kg'],4500.)
        self.assertAlmostEqual(seed_pool(q,o)[0]['warm_plan']['nodes'][0]['vinf_kms']**2,8.,places=6)
        self.assertEqual(o,resolve_search_options(q,o))

    def test_scaled_hardware_preserves_integrated_acceleration_and_fuel_fraction(self):
        q=self.query();a=ElectricVehicle(**resolve_search_options(q)['vehicle'])
        q['wet_mass_kg']=9000.;b=ElectricVehicle(**resolve_search_options(q)['vehicle'])
        state=np.array([AU,0,0,0,29.8,0]);edges=np.array([0.,5.]);u=np.array([[0,.4,.1]])
        args=(edges,u)
        ya,_,_=_propagate(initial_state(state,a),*args,a.vector(),.125,MU_SUN*DAY**2/AU**3)
        yb,_,_=_propagate(initial_state(state,b),*args,b.vector(),.125,MU_SUN*DAY**2/AU**3)
        np.testing.assert_allclose(ya,yb,rtol=1e-12,atol=1e-12)

    def test_fixed_hardware_does_not_give_heavier_spacecraft_free_acceleration(self):
        q=self.query(spacecraft_mode='fixed_hardware');a=ElectricVehicle(**resolve_search_options(q)['vehicle'])
        q['wet_mass_kg']=9000.;b=ElectricVehicle(**resolve_search_options(q)['vehicle'])
        self.assertEqual(a.array_power_1au_w,b.array_power_1au_w);self.assertEqual(a.thrust_limit_n,b.thrust_limit_n)
        self.assertAlmostEqual(thrust_capacity(1.,0.,a.vector())/a.initial_mass_kg,2*thrust_capacity(1.,0.,b.vector())/b.initial_mass_kg)

    def test_custom_fuel_power_and_engine_are_kept(self):
        q=self.query(spacecraft_mode='fixed_hardware',xenon_mass_kg=1100.)
        o=resolve_search_options(q,dict(vehicle_preset='probe',vehicle=dict(array_power_1au_w=23000.,thrust_limit_n=.45)))
        self.assertEqual(o['vehicle']['minimum_mass_kg'],3400.)
        self.assertEqual(o['vehicle']['array_power_1au_w'],23000.)
        self.assertEqual(o['vehicle']['thrust_limit_n'],.45)

    def test_every_planet_has_automatic_starting_guesses(self):
        for target in ['Mercury','Venus','Earth','Mars','Jupiter','Saturn','Uranus','Neptune']:
            q=normalize_search(dict(target=target,wet_mass_kg=3000,launch_c3=12))
            o=resolve_search_options(q)
            self.assertEqual(o['vehicle']['initial_mass_kg'],3000.)
            self.assertTrue(seed_pool(q,o))

    def test_bank_resumes_completed_cases_and_writes_reusable_job_metadata(self):
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp)/'runs/bank/electric'
            def fake(q,o,out,cache,progress):
                atomic_json(out/'status.json',dict(state='finished'));atomic_json(out/'candidates.json',[]);return []
            bank=dict(targets=['Jupiter','Mars'],c3_values=[8,12],wet_mass_kg=4500)
            with patch('electric_search.run_search',side_effect=fake) as run:
                rows=run_bank(bank,{},folder,Path(temp)/'cache');self.assertEqual(run.call_count,4)
                self.assertEqual(len(rows),4)
                run.reset_mock();self.assertEqual(rows,run_bank(bank,{},folder,Path(temp)/'cache'));run.assert_not_called()
            for p in folder.glob('*/request.json'):
                q=json.loads(p.read_text());self.assertEqual(q['mode'],'search');self.assertIsNone(q['search']['seed_id'])

if __name__=='__main__':unittest.main()
