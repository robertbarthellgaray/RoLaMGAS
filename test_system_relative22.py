import hashlib,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from http.client import IncompleteRead
import numpy as np
from scipy.interpolate import CubicHermiteSpline
from ephemeris import JD0,DAY,Ephemerides,parse_horizons,save_table,fetch,calendar
from horizons_targets import register_target
from system_ops_ephemerides import restore,load,extend


def table(center=799):
    lines=[]
    from datetime import datetime,timedelta
    for i in range(4):
        date=(datetime(2000,1,1)+timedelta(hours=i)).strftime('%Y-%b-%d %H:%M:%S.%f')
        lines.append(f'{JD0+i/24:.12f}, A.D. {date}, 435910, {i*10}, 0, 0, 3, 0,')
    return f'Target body name: Titania (703)\nCenter body name: Uranus ({center})\nOutput units : KM-S\nGEOMETRIC cartesian states\nEcliptic of J2000.0\nJDTDB, Calendar Date\n$$SOE\n'+ '\n'.join(lines)+'\n$$EOE\n'


class RelativeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        register_target(dict(name='Titania',id='703',command='703',kind='natural_satellite',parent_body='Uranus'))
    def source(self,name,times,values,sub=''):
        root=self.root/sub;root.mkdir(parents=True,exist_ok=True);file=root/(name+'.npz')
        np.savez_compressed(file,times=times,states=values)
        return dict(raw_file=name+'.txt',npz_sha256=hashlib.sha256(file.read_bytes()).hexdigest(),cache_subdir=sub)
    def test_explicit_planet_center_validated_and_isolated(self):
        parse_horizons(table(),'Titania',799)
        with self.assertRaises(ValueError):parse_horizons(table(),'Titania')
        with self.assertRaises(ValueError):parse_horizons(table(699),'Titania',799)
        save_table(self.root,'Titania',table(),'fixture',799)
        ep=Ephemerides(self.root,['Titania'],JD0,JD0+.1,.05,center_id=799)
        self.assertAlmostEqual(ep.state('Titania',JD0)[0],435910)
        with self.assertRaisesRegex(ValueError,'No cached'):Ephemerides(self.root,['Titania'],JD0,JD0+.1,.05)
    def test_fetch_requests_planet_center_and_validates_response(self):
        with patch('ephemeris.request_json',return_value={'result':table()}) as get:
            fetch(self.root,'Titania',JD0,JD0+.05,1/24,center_id=799)
        from urllib.parse import urlparse,parse_qs
        self.assertEqual(parse_qs(urlparse(get.call_args.args[0]).query)['CENTER'],["'500@799'"])
    def test_legacy_relative_spline_preserves_different_original_knots(self):
        a=np.array([0.,2.,5.,9.]);b=np.array([0.,3.,6.,9.])
        def values(t,offset):return np.c_[offset+t**2,t**3,t*2,2*t,3*t*t,t*0+2]
        ma=values(a,1e8);mb=values(b,1e8-4e5)
        moon=self.source('moon',a,ma);parent=self.source('planet',b,mb)
        ep=restore(self.root,dict(relative_from_heliocentric=dict(moon=moon,parent=parent)))
        from planet_moon_patch import spline_states
        m=CubicHermiteSpline(a,ma[:,:3],ma[:,3:]);p=CubicHermiteSpline(b,mb[:,:3],mb[:,3:]);t=np.linspace(0,9,80)
        np.testing.assert_allclose(spline_states(ep,t),spline_states(m,t)-spline_states(p,t),rtol=0,atol=4e-8)
    def test_no_planet_network_request_and_no_double_subtraction(self):
        t=np.array([-10,-2,2,10])*DAY;y=np.tile([435910.,0,0,0,3,0],(4,1))
        spline=CubicHermiteSpline(t,y[:,:3],y[:,3:]);moon=dict(name='Titania',id='703')
        class Fake:
            def __init__(self,body):self.splines={body:spline};self.manifest={body:[]}
            def state(self,*args):return y[0]
        calls=[]
        def fetcher(cache,body,*args):calls.append((body,args[-1]));return Fake(body)
        with patch('system_ops_ephemerides.sampling_step',return_value=1/24),patch('system_ops_ephemerides.Ephemerides',side_effect=ValueError('not cached')),patch('relative_ephemeris.cached_vectors',side_effect=fetcher):
            states,sources=load(self.root,'Uranus',[moon],JD0,JD0+1,lambda *a,**k:None,lambda:False)
        self.assertEqual(calls,[('Titania',799),('Sun',799)])
        np.testing.assert_array_equal(states('Titania',JD0),np.r_[spline(0),spline(0,1)]);self.assertNotIn('Uranus',sources)
    def test_extend_only_downloads_missing_tail(self):
        t=np.array([0.,DAY,2*DAY,3*DAY]);y=np.tile([4e5,0,0,0,3,0],(4,1));source=self.source('old',t,y)
        added=CubicHermiteSpline(np.array([2,3,4,5])*DAY,y[:,:3],y[:,3:])
        class New:splines={'Titania':added};manifest={'Titania':source}
        with patch('relative_ephemeris.cached_vectors',return_value=New) as fetcher:
            spline,_=extend(self.root,'Titania',JD0+1,JD0+4,.01,print,lambda:False,source,799)
        self.assertEqual(fetcher.call_count,1);self.assertEqual(fetcher.call_args.args[2:4],(JD0+3,JD0+4))
        np.testing.assert_array_equal(spline(np.linspace(0,3*DAY,100)),restore(self.root,source)(np.linspace(0,3*DAY,100)))
    def test_interrupted_download_retries_without_accepting_partial(self):
        from relative_ephemeris import cached_vectors
        class Ready:splines={};manifest={'Titania':[dict(center_id=799,frame='parent_relative')]}
        with patch('relative_ephemeris.Ephemerides',side_effect=[ValueError('missing'),ValueError('missing'),ValueError('missing'),ValueError('missing'),Ready(),Ready()]),patch('relative_ephemeris.fetch',side_effect=[IncompleteRead(b'cut'),None]) as get:
            ep=cached_vectors(self.root,'Titania',JD0,JD0+.1,.01,lambda *a,**kw:None,lambda:False,799)
        self.assertEqual(get.call_count,2);self.assertEqual(ep.manifest['Titania'][0]['cache_subdir'],'system_relative/799')
    def test_cache_subdir_cannot_escape_cache(self):
        with self.assertRaisesRegex(ValueError,'Invalid JPL cache'):restore(self.root,dict(raw_file='evil.txt',cache_subdir='../bad'))


class SummaryTests(unittest.TestCase):
    def test_explicit_incoming_vector_does_not_need_planet_state(self):
        from arrival_plane_objective import inclination_summary,regular_pole
        p=regular_pole('Uranus',JD0);v=np.cross(p,[1,0,0])
        result=inclination_summary(dict(bodies=['Earth','Uranus'],dates_jd_tdb=[JD0-500,JD0],arrival_vinf_vector_kms=v.tolist()))
        self.assertTrue(result['supported']);self.assertAlmostEqual(result['geometric_minimum_deg'],0.,places=5)
        self.assertIn('Changing arrival dates',result['note'])

    def test_refinement_reserves_trials_for_arrival_date_changes(self):
        import copy
        from test_electric_neighborhood import NeighborhoodTests
        from electric_neighborhood import run
        from electric_propulsion import normalize_options
        ep,seed,search=NeighborhoodTests().fixture();search['max_attempts']=5;retimed=[]
        def solver(plan,*args):return dict(feasible=plan.get('refinement_baseline',False),arrival_vinf_kms=6.,launch_c3_km2_s2=20.,propellant_kg=1300.,initial_mass_kg=9225.8,integrated_thrust_delta_v_kms=3.,failure_reasons=[])
        def fit(seed,launch,*args):retimed.append((copy.deepcopy(seed),launch));raise ValueError('Fixture deliberately does not connect')
        with tempfile.TemporaryDirectory() as temp,patch('electric_neighborhood.prepare_ephemerides',return_value=ep),patch('electric_neighborhood.solve_plan',side_effect=solver),patch('electric_search.fit_trial',side_effect=fit),patch('electric_neighborhood.traceback.print_exc'):
            rows=run(search,normalize_options({}),temp,temp)
        self.assertTrue(rows[0]['refinement_baseline']);self.assertEqual(len(retimed),3)
        original=[n['periapsis_jd_tdb'] for n in seed['warm_plan']['nodes']]
        self.assertTrue(any(s['initial_dates_jd'][-1]<original[-1] for s,_ in retimed))
        self.assertTrue(any(s['initial_dates_jd'][-1]>original[-1] for s,_ in retimed))
        for s,launch in retimed:self.assertEqual(s['initial_dates_jd'][:-1],original[:-1]);self.assertEqual(launch,original[0])


class MoonPatchTests(unittest.TestCase):
    setUp=RelativeTests.setUp
    source=RelativeTests.source
    def test_moon_only_package_uses_relative_states_without_parent_download(self):
        from system_ops_export import make_patches
        from planet_moon_patch import spline_states
        t=np.linspace(-20,20,481)*DAY;r=436000.;mu=5793950.6103;n=np.sqrt(mu/r**3)
        values=np.c_[r*np.cos(n*t),r*np.sin(n*t),t*0,-r*n*np.sin(n*t),r*n*np.cos(n*t),t*0]
        row=self.source('titania',t,values,'system_relative/799');row.update(center_id=799,frame='parent_relative')
        provenance={'Titania':dict(frame='parent_relative',center_id=799,tables=[row])};spline=restore(self.root,provenance['Titania'])
        catalog=dict(objects=[dict(name='Titania',parent='Sol/Uranus',properties={'EllipticalOrbit':'EllipticalOrbit { Period 8.7 SemiMajorAxis 436000 }'})])
        package=self.root/'package';(package/'data').mkdir(parents=True);(package/'reports').mkdir()
        with patch('system_ops_ephemerides.load',return_value=(None,provenance)),patch('system_ops_ephemerides.load_parent',side_effect=AssertionError('unrequested planet download')),patch('planet_moon_patch.templates',return_value=catalog):
            result=make_patches(package,'Uranus',[dict(name='Titania',gm=226.9)],JD0+1,JD0+2,self.root,{},dict(patch_planet=False,step_minutes=None,patch_profile='precision'),lambda *a,**kw:None,lambda:False,[])
        rows=np.loadtxt(package/'data/jpl_titania.xyzv');expected=spline_states(spline,(rows[:,0]-JD0)*DAY)
        np.testing.assert_allclose(rows[:,1:],expected,atol=.001,rtol=0)
        self.assertEqual(result['patches'][0]['center'],'Sol/Uranus')


if __name__=='__main__':unittest.main()
