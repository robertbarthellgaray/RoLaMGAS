"""RoLaMGAS desktop entry point, including frozen multiprocessing dispatch."""
import multiprocessing
import sys,os,json,importlib



def self_check():
    """Offline native smoke check, including actual compiled scientific kernels."""
    import bootstrap,numpy,scipy,numba,lamberthub,ssl,zipfile
    from pathlib import Path
    from app_paths import DATA_ROOT,RESOURCE_ROOT
    from dynamics import lambert,kepler
    from ephemeris import AU,DAY,BODIES
    from network import tls_context
    r0=numpy.array([AU,0.,0.]);r1=numpy.array([.5*AU,numpy.sqrt(.75)*AU,0.])
    va,_=lambert(r0,r1,60.,(0,True))
    propagated,_=kepler(r0,va,60.*DAY)
    error=float(numpy.linalg.norm(propagated-r1))
    compiled=bool(kepler.signatures) and bool(lamberthub.izzo2015.signatures)
    if not numpy.isfinite(error) or error>=1. or not compiled:
        raise RuntimeError('Compiled Lambert/Kepler self-check failed: '+str(error)+' km')
    from low_thrust import ElectricVehicle,initial_state,_propagate,thrust_capacity
    from ephemeris import MU_SUN
    electric_vehicle=ElectricVehicle();electric_state=initial_state(numpy.r_[r0,va],electric_vehicle)
    electric_end,_,_=_propagate(electric_state,numpy.array([0.,1.]),numpy.zeros((1,3)),electric_vehicle.vector(),.125,MU_SUN*DAY**2/AU**3)
    if not numpy.isfinite(electric_end).all() or not _propagate.signatures or thrust_capacity(1.,0.,electric_vehicle.vector())<=0:
        raise RuntimeError('Compiled electric-propulsion kernel self-check failed')
    nuclear_vehicle=ElectricVehicle(array_power_1au_w=0.,constant_power_w=10000.,bus_power_w=0.)
    if abs(thrust_capacity(1.,0.,nuclear_vehicle.vector())-thrust_capacity(40.,0.,nuclear_vehicle.vector()))>1e-12:
        raise RuntimeError('Nuclear electric power self-check failed')
    required=('chemical_kernel.cu','gpu_kernel.ptx','gui.html','gui.js','electric_gui.js','system_ops_gui.js','browser_lifecycle.js','departure_seeds/electric_missions.json','departure_seeds/reconstructed_proposals.json','departure_seeds/moon_bridge_studies.json','mission_metrics.js','gui.css','sequence_database.json','gui_assets/launch_mass_c3.png','gui_assets/rolamgas-icon.png','departure_seeds/juice_departure.json','departure_seeds/eevee_chain.json','departure_seeds/historical_missions.json','departure_seeds/neptune_titan_proposals.json','departure_seeds/neptune_titan_verified.json',
              'departure_seeds/mission_studies.json','departure_seeds/decadal_missions.json',
              'celestia_assets/dwarf_planet_orbits.json','celestia_assets/small_body_orbits.json','model_assets/LowPolySatPanels.3ds','model_assets/LowPolySatRTG.3ds','LICENSE')
    missing=[name for name in required if not (RESOURCE_ROOT/name).is_file()]
    if missing:raise RuntimeError('Bundled resources missing: '+', '.join(missing))
    from extensive_search import plan as extensive_plan
    from system_ops import normalize_options
    from system_moon_capture import opportunity
    from system_plan_history import list_rows
    from moon_onward import run as moon_onward
    retry=extensive_plan(dict(target='Jupiter',sequences=['EJ']),RESOURCE_ROOT)
    planner=normalize_options(dict(tour_objective='radius_match',target_orbit_radius_km=800000.),'Jupiter')
    if 'EdvJ' not in retry['added_sequences'] or planner['target_orbit_radius_km']!=800000. or not callable(opportunity) or not callable(list_rows) or not callable(moon_onward):raise RuntimeError('Moon planner / extensive-search modules failed native smoke check')
    chemical_gpu=dict(available=False)
    try:
        from chemical_gpu import ChemicalGPU
        with ChemicalGPU() as gpu:
            vectors,_,_,status=gpu.solve(numpy.array([[numpy.r_[r0,[0.,0.,0.]],numpy.r_[r1,[0.,0.,0.]]]]),numpy.array([[0.,60.]]),numpy.array([[0,1,1]]),numpy.zeros((1,1,4)),0.,1e6)
            gpu_error=float(numpy.linalg.norm(vectors[0,0,:3]-va))
            if status[0]!=0 or gpu_error>1e-8:raise ValueError('Chemical GPU Lambert self-check disagrees with CPU')
            chemical_gpu=dict(available=True,device=gpu.name,departure_velocity_error_kms=gpu_error)
    except (RuntimeError,OSError) as exc:chemical_gpu['fallback_reason']=str(exc)
    with zipfile.ZipFile(RESOURCE_ROOT/'baseline_ephemerides.zip') as archive:
        manifest=json.loads(archive.read('baseline_manifest.json'))
        if not manifest.get('completed') or {item['body'] for item in manifest['entries']}!=set(BODIES):
            raise RuntimeError('Bundled eight-planet baseline is incomplete')
        members=set(archive.namelist())
        for entry in manifest['entries']:
            for item in entry['files']:
                for name in (item['metadata_file'],item['raw_file'],str(Path(item['raw_file']).with_suffix('.npz'))):
                    if name not in members:raise RuntimeError('Bundled baseline member missing: '+name)
    context=tls_context()
    if context.verify_mode!=ssl.CERT_REQUIRED or not context.check_hostname:
        raise RuntimeError('Verified TLS context self-check failed')
    return dict(name='RoLaMGAS',numpy=numpy.__version__,scipy=scipy.__version__,numba=numba.__version__,
        data_root=str(DATA_ROOT),scientific_self_check=dict(endpoint_error_km=error,
        numba_kernels_compiled=compiled,electric_propulsion_kernel_compiled=True),bundled_resource_count=len(required),baseline_planets=len(BODIES),
        chemical_gpu=chemical_gpu,moon_planner_modules_loaded=True,extensive_dsm_layouts=retry['added_sequences'],certificate_verification=True,certificate_context=type(context).__module__+'.'+type(context).__name__,
        reconstructed_references=len(json.loads((RESOURCE_ROOT/'departure_seeds/reconstructed_proposals.json').read_text(encoding='utf-8'))['missions']),
        finite_moon_bridge_references=len(json.loads((RESOURCE_ROOT/'departure_seeds/moon_bridge_studies.json').read_text(encoding='utf-8'))['missions']),
        decadal_timing_seeds=sum(bool(r.get('seed_eligible')) for r in json.loads((RESOURCE_ROOT/'departure_seeds/decadal_missions.json').read_text(encoding='utf-8'))['missions']))


def main():
    from app_paths import DATA_ROOT,ensure_data
    ensure_data()
    os.environ.setdefault('NUMBA_CACHE_DIR',str(DATA_ROOT/'numba_cache'))
    if sys.stdout is None:
        log=DATA_ROOT/'logs'/('runtime_'+str(os.getpid())+'.log')
        from pathlib import Path
        log=Path(os.environ.get('ROLAMGAS_LOG_FILE',log));log.parent.mkdir(parents=True,exist_ok=True)
        sys.stdout=log.open('a',encoding='utf-8',buffering=1)
        sys.stderr=sys.stdout
    if len(sys.argv)>2 and sys.argv[1]=='--rolamgas-module':
        module=sys.argv[2]
        if module not in ('lunar_departure_worker','moon_bridge_worker','gui_worker','system_ops_worker','system_ops_export','integrate_export','electric_propulsion','electric_search','moon_screen','moon_targeting','moon_continuation','titan_entry','mission_search','baseline_cache'):
            raise ValueError('Unsupported worker module')
        sys.argv=[module+'.py',*sys.argv[3:]]
        import runpy
        try:
            # A frozen chemical CLI must keep worker functions importable as
            # mission_search.*, rather than temporary runpy __main__ objects.
            if module=='mission_search':return importlib.import_module(module).main()
            return runpy.run_module(module,run_name='__main__')
        except Exception:
            # A windowed frozen worker must exit, not wait on PyInstaller's
            # unhandled-exception dialog while the GUI thinks it is busy.
            import traceback
            traceback.print_exc()
            raise SystemExit(1)
    if len(sys.argv)>2 and sys.argv[1]=='--self-check-file':
        from pathlib import Path
        output=Path(sys.argv[2]);output.parent.mkdir(parents=True,exist_ok=True)
        output.write_text(json.dumps(self_check(),indent=2),encoding='utf-8')
        return
    from gui import main as launch
    launch()


if __name__=='__main__':
    multiprocessing.freeze_support()
    main()
