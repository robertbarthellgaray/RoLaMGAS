"""Measured-primary capture models and alias-safe terminal gravity."""
import json,math,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from ephemeris import BODIES
import system_ops as s
from system_bodies import ensure_parent,capture_export_parent

class CaptureSystems(unittest.TestCase):
    def test_ceres_aliases_measured_gravity_and_live_horizons_format(self):
        from horizons_targets import identity
        from ephemeris import parse_horizons
        from moon_targets import canonical_parent
        aliases=('Ceres','1 Ceres','1 Ceres (A801 AA)','20000001')
        for alias in aliases:
            self.assertEqual(canonical_parent(alias),'Ceres')
            self.assertEqual(ensure_parent(alias),'Ceres')
        self.assertEqual(BODIES['Ceres'],(20000001,62.6284,469.7,0.))
        self.assertEqual(identity('Ceres')['command'],'DES=20000001;')
        text=(Path(__file__).parent/'test_fixtures/ceres_horizons_vectors.txt').read_text(encoding='utf-8')
        dates,states=parse_horizons(text,'Ceres')
        self.assertEqual(states.shape,(5,6));self.assertTrue(np.isfinite(states).all())
        with self.assertRaisesRegex(ValueError,'resolved target ID'):
            parse_horizons(text.replace('Target body name: 1 Ceres (A801 AA)','Target body name: 4 Vesta (A807 FA)'),'Ceres')

    def test_moonless_planets_default_to_capture_only(self):
        for parent in ('Mercury','Venus','Ceres'):
            options=s.normalize_options({},parent)
            self.assertEqual(options['moon_ids'],[])
            self.assertEqual(options['max_encounters'],0)

    def test_aliases_and_real_primary_ids(self):
        for alias,parent,ident,moon in [('Mars','Mars',499,'401'),
                ('134340 Pluto (1930 BM)','Pluto',999,'901'),
                ('136199 Eris (2003 UB313)','Eris',920136199,'120136199')]:
            with self.subTest(parent=parent):
                options=s.normalize_options({},alias)
                self.assertEqual(options['parent'],parent)
                self.assertEqual(BODIES[parent][0],ident)
                self.assertIn(moon,options['moon_ids'])

    def test_capture_is_bound_and_impulse_is_charged(self):
        for parent in s.SUPPORTED:
            with self.subTest(parent=parent):
                options=s.normalize_options(dict(prefer_low_inclination=False),parent)
                mu=BODIES[parent][1];rp=BODIES[parent][2]+options['capture_periapsis_altitude_km']
                incoming=np.array([rp,0,0,0,math.sqrt(2*mu/rp+1),0])
                state,burn=s.capture_state(incoming,parent,2460000.,options)
                orbit=s.orbit_elements(state,mu)
                self.assertLess(orbit['eccentricity'],1)
                self.assertAlmostEqual(orbit['apoapsis_km'],options['capture_apoapsis_km'],places=4)
                np.testing.assert_array_equal(state[:3],incoming[:3])
                self.assertAlmostEqual(np.linalg.norm(state[3:]-incoming[3:])*1000,burn['magnitude_mps'])

    def test_unknown_pole_is_explicit_and_pluto_has_measured_pole(self):
        eris=s.reference('Eris',2460000.,s.normalize_options({},'Eris'))
        self.assertIn('equator unknown',eris['name'])
        self.assertTrue(eris['estimated'])
        pluto=s.reference('Pluto',2460000.,s.normalize_options({},'Pluto'))
        self.assertFalse(np.allclose(pluto['pole_vector'],[0,0,1]))

    def test_inspector_accepts_new_destinations_without_download(self):
        for name in ('Mercury','Mars','1 Ceres (A801 AA)','134340 Pluto (1930 BM)','136199 Eris (2003 UB313)'):
            q=dict(bodies=['Earth',name],dates_jd_tdb=[2459000.,2460000.],arrival_vinf_vector_kms=[1.,2.,.2],events=[dict(planet_state_km_kms=[1e9,0,0,0,10,0])])
            with patch('system_ops.Ephemerides',side_effect=AssertionError('Already has state')):
                info=s.describe(q,{},'unused')
            self.assertTrue(info['supported']);self.assertGreater(info['parent_mu_km3_s2'],0)
            self.assertGreater(info['planet_radius_km'],0)

    def test_missing_gravity_is_not_invented(self):
        with self.assertRaisesRegex(ValueError,'gravity/radius'):
            ensure_parent('Imaginary asteroid')

    def test_finite_primary_arrival_supports_alias_and_unknown_pole(self):
        from integrate_export import planet_pieces
        class Ep:
            def state(self,body,date):return np.array([40*149597870.7,0,0,0,4.7,0])
        for alias in ('1 Ceres (A801 AA)','134340 Pluto (1930 BM)','136199 Eris (2003 UB313)'):
            with self.subTest(body=alias),patch.dict(BODIES):
                capture_export_parent({'_system_capture_parent':alias},{'bodies':['Earth',alias]})
                node=planet_pieces(alias,2460000.,Ep(),uin=np.array([1.,2.,.2]),terminal=True)
                self.assertEqual(node['body'],alias)
                self.assertTrue(node['pieces'])
                note=node['capture_assessment']
                self.assertIn('equator unknown' if 'Eris' in alias else 'IAU north',note['reference_plane'])

    def test_capture_export_marker_preserves_input_and_uses_primary(self):
        alias='136199 Eris (2003 UB313)'
        candidate=dict(bodies=['Earth',alias]);config=dict(_system_capture_parent='Eris',target='X')
        before=json.dumps(candidate),json.dumps(config)
        with patch.dict(BODIES):
            cleaned=capture_export_parent(config,candidate)
            self.assertEqual(BODIES[alias][0],920136199)
            self.assertNotIn('_system_capture_parent',cleaned)
        self.assertEqual(before,(json.dumps(candidate),json.dumps(config)))
        with self.assertRaisesRegex(ValueError,'differs'):
            capture_export_parent(config,dict(bodies=['Earth','Pluto']))

    def test_capture_only_workflow_writes_validated_states_for_new_primaries(self):
        for parent in ('Mercury','Mars','Pluto','Ceres','Eris'):
            with self.subTest(parent=parent),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);baseline=root/'baseline';baseline.mkdir();output=root/'tour'
                # The baseline fixture starts at an already-targeted arrival.
                options=s.normalize_options(dict(max_encounters=0,moon_ids=[],duration_days=1,prefer_low_inclination=False,retarget_arrival_plane=False),parent)
                mu=BODIES[parent][1];rp=BODIES[parent][2]+options['capture_periapsis_altitude_km']
                arrival=dict(body=parent,epoch_jd_tdb=2460000.,position_km=[rp,0,0],velocity_kms=[0,math.sqrt(2*mu/rp+1),0])
                (baseline/'arrival_state.json').write_text(json.dumps(arrival))
                (baseline/'integration_report.json').write_text('{}')
                candidate=root/'candidate.json';candidate.write_text(json.dumps(dict(id='abcdef123456',bodies=['Earth',parent],sequence='EX')))
                request=dict(candidate_file=str(candidate),cache=str(root/'cache'),options=options)
                with patch('system_ops._baseline',return_value=(baseline,arrival)),patch('system_ops.usable_moons',return_value=[]),patch('system_ops_ephemerides.illumination',return_value=(lambda t:np.array([1e9,0,0,0,0,0]),{})),patch('system_ops_ephemerides.load',return_value=(None,{})):
                    report=s.run(request,output,lambda *a,**k:None,lambda:False)
                self.assertTrue(report['complete']);self.assertTrue(report['numerical_validation_passed'])
                self.assertTrue(report['capture_only']);self.assertTrue(report['passes_planet_floor'])
                self.assertAlmostEqual(report['capture_burn_mps'],report['total_system_delta_v_mps'])
                rows=np.loadtxt(output/'trajectory.csv',delimiter=',',skiprows=1)
                self.assertAlmostEqual(rows[-1,0]-rows[0,0],1.)
                self.assertTrue(np.isfinite(rows).all())

if __name__=='__main__':unittest.main()
