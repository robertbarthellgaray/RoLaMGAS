"""Expose validated finite-thrust studies through the common candidate interface."""
from pathlib import Path
from datetime import datetime, timezone
import hashlib, json, math, re, time
import shutil
import numpy as np
from ephemeris import AU, BODIES, DAY, Ephemerides, atomic_json, calendar
from app_paths import DATA_ROOT


def read(path, default=None):
    try:return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError,ValueError):return default


def source_folder(q, runs=None):
    source=q.get('electric_source',{})
    run,job,case=source.get('run',''),source.get('job',''),source.get('case')
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',run) or not re.fullmatch(r'[a-f0-9]{12}',job):
        raise ValueError('Invalid electric source reference')
    root=Path(runs or DATA_ROOT/'runs')/run/'electric'/job
    if case is not None:
        if not re.fullmatch(r'[a-f0-9]{12}',case):raise ValueError('Invalid electric candidate reference')
        root=root/'candidates'/case
    return root


def common_request(name,job,request):
    search=request.get('search') or {};preset=request.get('preset');options=request['options']
    if preset:
        from electric_propulsion import study_presets
        seed=next(p for p in study_presets() if p['id']==preset)
        target=seed['events'][-1]['body'];epoch=seed['events'][0]['jd_tdb'];sequence=seed['sequence']
    else:
        target=search.get('target',request.get('target','Jupiter'));epoch=search.get('start_jd_tdb',2462502.5);sequence=None
    return dict(propulsion_mode='electric',electric_job=job,electric_search=search,electric_options=options,electric_preset=preset,
        target=target,target_object=search.get('target_object') or options.get('target_object'),launch_start=calendar(epoch)[:10],launch_end=calendar(search.get('end_jd_tdb',epoch))[:10],
        sequences=[sequence] if sequence else [],min_c3=search.get('minimum_c3',0.),max_c3=search.get('maximum_c3',250.),
        max_years=search.get('max_flight_years',50.),max_arrival_vinf_kms=search.get('max_arrival_vinf_kms',30.),
        max_dsm_kms=1.,max_single_dsm_kms=.7,max_powered_flyby_kms=.2,vinf_tolerance_mps=1.,
        minimum_altitude_km={b:v[3] for b,v in BODIES.items()},powered_flybys=False,
        community=dict(share_candidates=True),search_objective=search.get('objective','fuel'))


def migrate_legacy(root,job):
    """Copy an old attached study; never replace its chemical run's live files."""
    root=Path(root);request=read(root/'electric'/job/'request.json',{})
    existing=read(root/'request.json') or read(root/'run_manifest.json',{}).get('config',{})
    if existing and existing.get('propulsion_mode')!='electric':
        name='electric_saved_'+hashlib.sha256((root.name+'/'+job).encode()).hexdigest()[:20]
        target=root.parent/name;target.mkdir(exist_ok=True)
        source=root/'electric'/job;destination=target/'electric'/job
        if not destination.exists():
            destination.parent.mkdir(exist_ok=True);shutil.copytree(source,destination)
        request=dict(request,target=read(destination/'plan.json',{}).get('nodes',[{'body':existing.get('target','Jupiter')}])[-1]['body'])
        atomic_json(target/'request.json',common_request(name,job,request))
        return target
    if not existing:atomic_json(root/'request.json',common_request(root.name,job,request))
    return root


def candidate(case,run,job,identifier,row=None):
    case=Path(case);r=read(case/'electric_report.json',{});p=read(case/'plan.json',{});options=read(case/'options.json',{})
    if not r.get('feasible') or not (case/'trajectory.xyzv').is_file():raise ValueError('Electric study has not independently connected')
    states=np.loadtxt(case/'trajectory.xyzv');nodes=p['nodes'];dates=[n['periapsis_jd_tdb'] for n in nodes]
    if not np.isfinite(states).all() or states.ndim!=2 or states.shape[1]!=7 or np.any(np.diff(states[:,0])<=0):
        raise ValueError('Electric trajectory must contain finite, increasing seven-column states')
    events=[];flybys=[]
    for i,n in enumerate(nodes):
        nearest=int(np.argmin(abs(states[:,0]-n['periapsis_jd_tdb'])))
        if abs(states[nearest,0]-n['periapsis_jd_tdb'])>1e-7:raise ValueError('Electric export is missing an encounter sample')
        planet=states[nearest,1:]-np.r_[n['peri_r_km'],n['peri_v_kms']]
        events.append(dict(body=n['body'],date=calendar(dates[i]),julian_date_tdb=dates[i],planet_state_km_kms=planet.tolist()))
        if 0<i<len(nodes)-1:
            u,v=np.array(n['incoming_vinf_kms']),np.array(n['outgoing_vinf_kms'])
            flybys.append(dict(body=n['body'],event_index=i,vinf_in_kms=n['vinf_kms'],vinf_out_kms=n['vinf_kms'],
                speed_mismatch_mps=0.,incoming_vinf_vector_kms=n['incoming_vinf_kms'],outgoing_vinf_vector_kms=n['outgoing_vinf_kms'],turn_angle_deg=math.degrees(math.acos(float(np.clip(u@v/(np.linalg.norm(u)*np.linalg.norm(v)),-1,1)))),
                conservative_equal_speed_altitude_km=n['altitude_km'],passes_unpowered_geometry=True,passes_powered_geometry=False))
    reference=dict(run=run,job=job,case=identifier if case.parent.name=='candidates' else None)
    reference['trajectory_sha256']=hashlib.sha256((case/'trajectory.xyzv').read_bytes()).hexdigest()
    reference['plan_sha256']=hashlib.sha256((case/'plan.json').read_bytes()).hexdigest()
    reference['controls_sha256']={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(case.glob('leg_*_controls.json'))}
    q=dict(id=identifier,target_object=options.get('target_object'),propulsion_mode='electric',mission_name=p['name'],sequence=p['sequence'],bodies=[n['body'] for n in nodes],
        dates_jd_tdb=dates,launch_date=calendar(dates[0]),arrival_date=calendar(dates[-1]),duration_years=(dates[-1]-dates[0])/365.25,
        events=events,flybys=flybys,segments=[],dsms=[],event_burns=[],branches=[],status='passes_electric',
        launch_c3_km2_s2=r['launch_c3_km2_s2'],launch_vinf_vector_kms=nodes[0]['outgoing_vinf_kms'],arrival_vinf_kms=r['arrival_vinf_kms'],arrival_vinf_vector_kms=nodes[-1]['incoming_vinf_kms'],
        departure_velocities_kms=[n['exit_state_km_kms'][3:] for n in nodes[:-1]],arrival_velocities_kms=[n['entry_state_km_kms'][3:] for n in nodes[1:]],
        total_dsm_kms=0.,cruise_dsm_kms=0.,powered_flyby_delta_v_kms=0.,max_vinf_mismatch_mps=0.,
        total_unresolved_vinf_mismatch_mps=0.,max_unresolved_vinf_mismatch_mps=0.,modeled_plus_unresolved_mismatch_kms=0.,
        periapsis_violation=False,min_turn_margin_deg=0.,max_single_dsm_kms=0.,max_powered_flyby_kms=0.,maneuver_budget_complete=True,
        initial_mass_kg=r['initial_mass_kg'],propellant_kg=r['propellant_kg'],final_mass_kg=r['final_mass_kg'],
        arrival_plane_target_result=(row or {}).get('arrival_plane_target_result'),arrival_inclination_deg=(row or {}).get('arrival_inclination_deg'),arrival_inclination_reference='Regular-moon equator',
        electric_refinement_source=(row or {}).get('refinement_source'),refinement_baseline=bool((row or {}).get('refinement_baseline')),inclination_improvement_deg=(row or {}).get('inclination_improvement_deg'),electric_delta_v_kms=r['integrated_thrust_delta_v_kms'],electric_vehicle=options['vehicle'],electric_source=reference,
        electric_warnings=(row or {}).get('warnings',[]),discovered_unix=(case/'electric_report.json').stat().st_mtime,
        model=r['model'],numerically_replayed=True,power_model=r.get('power_model'),capture_estimate=r.get('capture_estimate'),arrival_goal=(row or {}).get('arrival_goal','flyby'))
    if (row or {}).get('status')=='yellow':q['status']='electric_over_preference'
    return q


def progress_status(request,status,rows):
    total=status.get('total_attempts',1);done=status.get('completed_attempts',0);attempt=status.get('current_attempt',min(done+1,total))
    fit=status.get('fit') or {};message=status.get('message','Preparing electric study');lower=message.lower()
    if fit:phase='Retiming dates and steering';step=2;detail=f"{fit.get('evaluations',0):,} evaluations · {fit.get('backend',{}).get('selected','cpu').upper()} · {fit.get('cpu_workers',1)} CPU worker(s)"+((' · '+fit['message']) if fit.get('message') else '')
    elif any(word in lower for word in ('download','prepar','starting')):phase='Preparing ephemerides and starting guesses';step=1;detail=''
    elif 'leg' in lower:phase='Solving and independently replaying cruise arcs';step=3;detail=message
    else:phase='Checking connections and saving candidates';step=4;detail=message
    terminal=status.get('state') in ('finished','failed','cancelled')
    if terminal:done=total
    if terminal:step=4;phase={'finished':'Search complete','failed':'Search failed','cancelled':'Search stopped'}[status['state']];detail=message
    text=f"Step {step}/4 · {phase}"
    if not terminal and total:text+=f" · attempt {attempt}/{total}"
    if detail:text+=' · '+detail
    if fit.get('propellant_kg') is not None:text+=f" · trial xenon {fit['propellant_kg']:.1f} kg (not yet validated)"
    started=request.get('started_unix',time.time());now=request.get('_finished_unix',time.time()) if terminal else time.time()
    return dict(state='stopped' if status.get('state')=='cancelled' else status.get('state','running'),message=text,
        started_utc=datetime.fromtimestamp(started,timezone.utc).isoformat(),updated_utc=datetime.fromtimestamp(now,timezone.utc).isoformat(),
        phase=phase,step=step,completed_jobs=done,total_jobs=total,elapsed_seconds=now-started,
        progress_fraction=1. if terminal else min(.98,(done+{1:.05,2:.25,3:.65,4:.9}[step])/max(1,total)),
        connected_candidates=len(rows))


def publish(root,job,status,rows):
    root=Path(root);output=root/'electric'/job;request=read(output/'request.json',{})
    existing=read(root/'request.json',{})
    if existing and existing.get('propulsion_mode')!='electric':return None
    folder=root/'candidates';folder.mkdir(exist_ok=True)
    if not (root/'request.json').exists():atomic_json(root/'request.json',common_request(root.name,job,request))
    candidates=[];errors=[]
    for row in rows:
        identifier=row['id'];case=output/'candidates'/identifier if request.get('mode')=='search' else output
        path=folder/(identifier+'.json');q=read(path)
        if q is None or 'controls_sha256' not in q.get('electric_source',{}):
            try:q=candidate(case,root.name,job,identifier,row)
            except (OSError,ValueError,KeyError,TypeError) as exc:
                errors.append(dict(id=identifier,message='Could not publish validated electric candidate: '+str(exc)))
                continue
            atomic_json(path,q)
        candidates.append(q)
    from live_gallery import LiveGallery,plot_status
    gallery=LiveGallery(root,None,deferred=True,config=read(root/'request.json',{}))
    for q in candidates:gallery.placeholder(q)
    request.setdefault('started_unix',(output/'request.json').stat().st_mtime)
    if status.get('state') in ('finished','failed','cancelled'):request['_finished_unix']=(output/'status.json').stat().st_mtime
    state=progress_status(request,status,candidates)
    if errors:state.update(publication_errors=errors,message=state['message']+' · '+str(len(errors))+' incomplete/corrupt result(s) kept in study diagnostics')
    atomic_json(root/'gui_status.json',state)
    previous=read(root/'live.json',{});ids=[q['id'] for q in candidates]
    revision=previous.get('revision',0) if [q['id'] for q in previous.get('candidates',[])]==ids else time.time()
    atomic_json(root/'live.json',dict(revision=revision,progress=state,candidates=[dict(q,**plot_status(folder,q)) for q in candidates],
        distinct_accepted=sum(q['status'].startswith('passes') for q in candidates),raw_accepted=len(candidates),model='Finite-thrust electric propulsion',nbody_validated=False))
    if status.get('state')=='finished' and candidates:
        from electric_community import share_completed
        share_completed(root,candidates)
    return state


def phase_paths(rows,timeline,cancel=None):
    """Split the actual integrated samples at recorded engine-state boundaries."""
    from scipy.interpolate import CubicHermiteSpline
    epoch=rows[0,0];spline=CubicHermiteSpline((rows[:,0]-epoch)*DAY,rows[:,1:4],rows[:,4:7]);result=[]
    for interval in timeline:
        if cancel and cancel():
            from live_gallery import RenderPreempted
            raise RenderPreempted()
        start=max(float(rows[0,0]),interval['start_jd_tdb']);end=min(float(rows[-1,0]),interval['end_jd_tdb'])
        if end<=start:continue
        part=rows[(rows[:,0]>start)&(rows[:,0]<end)];stride=max(1,len(part)//500)
        dates=np.unique(np.r_[start,part[::stride,0],end])
        points=spline((dates-epoch)*DAY)/AU
        result.append(dict(engine_state=interval['engine_state'],phase=interval['phase'],reason=interval['reason'],
            leg=interval['leg'],start_jd_tdb=start,end_jd_tdb=end,points=points.tolist()))
    if not result:raise ValueError('Electric preview is missing its engine ON/OFF timeline')
    return result


def card_data(q,ep=None,cancel=None,runs=None,cache=None):
    from horizons_targets import register_target
    register_target(q.get('target_object'))
    case=source_folder(q,runs);rows=np.loadtxt(case/'trajectory.xyzv');plan=read(case/'plan.json');paths=[]
    for left,right in zip(plan['nodes'],plan['nodes'][1:]):
        part=rows[(rows[:,0]>=left['periapsis_jd_tdb']-1e-8)&(rows[:,0]<=right['periapsis_jd_tdb']+1e-8)]
        stride=max(1,len(part)//500);paths.append((part[np.unique(np.r_[np.arange(0,len(part),stride),len(part)-1]),1:4]/AU).tolist())
    if ep is None:ep=Ephemerides(cache or DATA_ROOT/'cache',q['bodies'],q['dates_jd_tdb'][0],q['dates_jd_tdb'][-1],1.,mercury_fine=False)
    dates=np.linspace(q['dates_jd_tdb'][0],q['dates_jd_tdb'][-1],250)
    orbits=[dict(body=b,points=[(ep.state(b,t)[:3]/AU).tolist() for t in dates]) for b in dict.fromkeys(q['bodies'])]
    report=read(case/'electric_report.json',{})
    return dict(q,paths=paths,planet_paths=orbits,electric_preview_version=1,propulsion_paths=phase_paths(rows,report.get('propulsion_timeline',[]),cancel),
        preview_source='Saved integrated XYZV states, split by independently replayed engine ON/OFF schedule')
