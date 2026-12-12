"""Extend a completed planet-centered tour from its saved final six-state."""
from pathlib import Path
import hashlib,json,shutil
import numpy as np
from ephemeris import DAY,BODIES,atomic_json,calendar


def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def saved_inclination_reference(folder,report,rows):
    """Recover legacy metadata offline, preserving the tour's original plane.

    In particular, pre-reference Neptune reports used the planet's north pole.
    Applying today's automatic Triton plane would silently change their angles.
    Candidate poles must reproduce the saved initial/final inclination values.
    """
    def pole(value):
        try:
            p=np.asarray(value,dtype=float);length=float(np.linalg.norm(p))
            return p/length if p.shape==(3,) and np.isfinite(p).all() and length>1e-12 else None
        except (ValueError,TypeError):return None
    explicit=report.get('inclination_reference')
    if isinstance(explicit,dict) and pole(explicit.get('pole_vector')) is not None:return explicit
    preview=json.loads((Path(folder)/'preview.json').read_text(encoding='utf-8'));options=report.get('options') or {}
    candidates=[]
    def add(value,name,source):
        p=pole(value)
        if p is not None:candidates.append(dict(name=name,pole_vector=p.tolist(),estimated=False,recovered_legacy=True,recovered_from=source))
    add(options.get('_reference_pole'),options.get('_reference_name') or 'Saved reference plane','saved options')
    saved=preview.get('inclination_reference') or {}
    if isinstance(saved,dict):add(saved.get('pole_vector'),saved.get('name') or 'Saved reference plane','saved preview reference')
    add(preview.get('pole_vector'),'Legacy planet-pole equator','saved preview pole')
    from arrival_geometry import planet_pole
    from arrival_plane_objective import regular_pole
    north=None;north_drift=0.
    try:
        north=planet_pole(report['parent'],report['start_jd_tdb'])
        # Some old continuations measured their final angle using the pole at
        # the extension's start rather than the original capture date. Bound
        # that difference by actual IAU pole motion over the saved interval.
        north_drift=max(float(np.degrees(np.arccos(np.clip(north@planet_pole(report['parent'],t),-1,1)))) for t in np.linspace(report['start_jd_tdb'],report['end_jd_tdb'],33))
        add(north,'Legacy IAU north-pole equator','IAU planet pole at original start')
        add(regular_pole(report['parent'],report['start_jd_tdb']),'Regular-moon equator','regular-moon equator at original start')
    except ValueError:pass
    add([0,0,1],'Ecliptic J2000','legacy ecliptic-plane fallback')
    expected=[(rows[0,1:],report.get('initial_inclination_deg')),(rows[-1,1:],report.get('final_inclination_deg'))]
    checked=[(np.cross(y[:3],y[3:]),float(angle)) for y,angle in expected if angle is not None]
    for candidate in candidates:
        p=np.asarray(candidate['pole_vector']);errors=[]
        for h,angle in checked:
            n=np.linalg.norm(h)
            if n<=1e-12:continue
            errors.append(abs(float(np.degrees(np.arccos(np.clip(h@p/n,-1,1))))-angle))
        endpoint_tolerance=.01
        if north is not None and abs(float(p@north))>1-1e-10:endpoint_tolerance=max(endpoint_tolerance,north_drift+.001)
        if not errors or (errors[0]<.001 and max(errors)<endpoint_tolerance):
            candidate['maximum_saved_angle_residual_deg']=max(errors,default=0.)
            candidate['estimated']=not bool(errors)
            candidate['legacy_pole_motion_bound_deg']=north_drift
            candidate['note']='Recovered missing legacy reference metadata from saved vectors/angles; original trajectory, burns and report file unchanged.'
            return candidate
    raise ValueError('This older tour omits its inclination reference, and the saved vectors cannot reproduce its reported angles. Original study preserved.')


def read_parent(folder,candidate_id=None,expected=None):
    folder=Path(folder);report=json.loads((folder/'report.json').read_text(encoding='utf-8'))
    if not report.get('complete') or not report.get('numerical_validation_passed') or report.get('passes_moon_altitude_floor') is False:
        raise ValueError('Continue a completed tour that passed its continuity and clearance checks')
    if candidate_id and (report.get('source') or {}).get('candidate_id')!=candidate_id:
        raise ValueError('The saved tour belongs to a different candidate')
    hashes={name:digest(folder/name) for name in ('report.json','trajectory.csv','trajectory.xyzv','preview.json')}
    if expected and any(hashes.get(name)!=value for name,value in expected.items()):
        raise ValueError('The parent tour changed after continuation was requested')
    rows=np.loadtxt(folder/'trajectory.csv',delimiter=',',skiprows=1,ndmin=2)
    if rows.shape[1]!=7 or len(rows)<2 or not np.isfinite(rows).all() or np.any(np.diff(rows[:,0])<=0):
        raise ValueError('The saved tour has invalid trajectory samples')
    if abs(rows[-1,0]-report['end_jd_tdb'])*DAY>.002 or abs(rows[0,0]-report['start_jd_tdb'])*DAY>.002:
        raise ValueError('The saved tour dates disagree with its trajectory')
    report['inclination_reference']=saved_inclination_reference(folder,report,rows)
    return report,rows,hashes


def write_extended(output,folder,old,rows,hashes,parent,start,initial,tour,moons,moon_state,options,source,complete,cancel):
    from system_ops import write_solution,_table
    output=Path(output);tail=output/'added_portion'
    dummy=dict(kind='continuation_start',body=parent,date=calendar(start),julian_date_tdb=start,
        position_km=initial[:3].tolist(),magnitude_mps=0.,delta_v_kms=[0.,0.,0.])
    added=write_solution(tail,parent,start,initial,dummy,tour,moons,moon_state,options,source,complete,cancel)
    tail_rows=np.loadtxt(tail/'trajectory.csv',delimiter=',',skiprows=1,ndmin=2)
    first=tour['arcs'][0]['state'](start)
    impulses=sum((np.asarray(b['delta_v_kms']) for b in tour['burns'] if abs(b['julian_date_tdb']-start)*DAY<.05),np.zeros(3))
    pos=float(np.linalg.norm(first[:3]-initial[:3]));vel=float(np.linalg.norm(first[3:]-initial[3:]-impulses)*1000)
    if pos>=.1 or vel>=.001:raise ValueError('Continuation does not join the saved final position/velocity with its explicit burns')
    # Retain every historical sample verbatim, including the last pre-burn sample.
    # For an impulse at the continuation boundary, bracket only on the new side.
    if np.linalg.norm(impulses)>1e-10:
        t=start+.01/DAY;tail_rows[0]=np.r_[t,tour['arcs'][0]['state'](t)]
    else:tail_rows=tail_rows[tail_rows[:,0]>rows[-1,0]+1e-12]
    if not len(tail_rows) or tail_rows[0,0]<=rows[-1,0]:raise ValueError('Continuation did not advance time')
    for name,comma in [('trajectory.csv',True),('trajectory.xyzv',False)]:
        prefix=(Path(folder)/name).read_bytes()
        with (output/name).open('wb') as f:
            f.write(prefix)
            if not prefix.endswith(b'\n'):f.write(b'\n')
            for row in tail_rows:
                f.write(((',' if comma else ' ').join([f'{row[0]:.12f}']+[f'{v:.10f}' for v in row[1:]])+'\n').encode('utf-8'))
    report=dict(old)
    from system_ops import orbit_elements
    pole=np.asarray(options.get('_reference_pole',added['inclination_reference']['pole_vector']))
    original_orbit=orbit_elements(rows[0,1:],BODIES[parent][1],pole)
    report.update(initial_orbit=original_orbit,initial_inclination_deg=original_orbit['inclination_deg'],inclination_reference=added['inclination_reference'])
    report.update({key:added[key] for key in ('end_jd_tdb','final_orbit','final_apoapsis_km','final_inclination_deg','complete')})
    report.pop('moon_insertion_estimate',None)
    if added.get('moon_insertion_estimate') is not None:report['moon_insertion_estimate']=added['moon_insertion_estimate']
    import copy
    from scipy.interpolate import CubicHermiteSpline
    # Re-express historical plane angles from the preserved physical samples;
    # changing the reference cannot alter a single position, velocity or burn.
    interp=CubicHermiteSpline((rows[:,0]-rows[0,0])*DAY,rows[:,1:4],rows[:,4:7],extrapolate=False)
    historical=copy.deepcopy(old.get('encounters',[]))
    for event in historical:
        for key,time_key in [('before_orbit','entry_jd_tdb'),('after_orbit','exit_jd_tdb')]:
            t=event.get(time_key)
            if key in event and t is not None and rows[0,0]<=t<=rows[-1,0]:
                seconds=(t-rows[0,0])*DAY;y=np.r_[interp(seconds),interp(seconds,1)]
                event[key]['inclination_deg']=orbit_elements(y,BODIES[parent][1],pole)['inclination_deg']
                event['inclination_reference']=added['inclination_reference']['name']
    encounters=historical+tour['encounters'];burns=old.get('burns',[])+tour['burns']
    incoming=copy.deepcopy(old.get('incoming_conditions'))
    original_burn=next((b for b in old.get('burns',[]) if b.get('kind')=='planet_capture'),None)
    if incoming and original_burn:
        from arrival_geometry import unit
        y=original_burn.get('incoming_state_km_kms')
        if y is None:y=np.r_[rows[0,1:4],rows[0,4:7]-np.asarray(original_burn['delta_v_kms'])]
        h=unit(np.cross(y[:3],y[3:]));incoming['reference_inclination_deg']=float(np.degrees(np.arccos(np.clip(h@pole,-1,1))))
        incoming['inclination_reference']=added['inclination_reference']['name'];report['incoming_conditions']=incoming
    counts=dict(added.get('counters',{}))
    for key in ('center_screened','finite_shots','branches_expanded'):counts[key]=counts.get(key,0)+old.get('counters',{}).get(key,0)
    report.update(checkpoint_id=added.get('checkpoint_id'),kept_checkpoint=added.get('kept_checkpoint'),priority_moon=added.get('priority_moon'),counters=counts,gravitational_assists=sum(e.get('kind')!='moon_observation' for e in encounters),observation_flybys=sum(e.get('kind')=='moon_observation' for e in encounters),focus_moon=added.get('focus_moon'),tour_objective=options['tour_objective'])
    used=float(old.get('total_correction_mps',0.))+float(tour['correction_mps'])
    report.update(encounters=encounters,flybys_by_moon={m['name']:sum(e['body']==m['name'] for e in encounters) for m in moons},burns=burns,moon_assists=len(encounters),count=len(encounters),capture_only=not encounters,
        total_correction_mps=used,total_system_delta_v_mps=old['capture_burn_mps']+used,source=source,options=options,
        maximum_position_join_residual_km=max(old.get('maximum_position_join_residual_km',0),added['maximum_position_join_residual_km'],pos),
        maximum_unaccounted_velocity_join_mps=max(old.get('maximum_unaccounted_velocity_join_mps',0),added['maximum_unaccounted_velocity_join_mps'],vel),
        numerical_validation_passed=bool(old['numerical_validation_passed'] and added['numerical_validation_passed']),
        continuation=dict(parent_job=Path(folder).name,parent_hashes=hashes,start_jd_tdb=start,
            added_duration_days=options['duration_days'],correction_budget_scope=options.get('correction_budget_scope','tour_total'),leg_correction_budget_mps=options['max_total_correction_mps'],added_moon_assists=len(tour['encounters']),
            previous_correction_mps=old.get('total_correction_mps',0.),additional_correction_mps=tour['correction_mps'],
            starts_from_saved_final_state=True,additional_capture_burn_mps=0.),
        total_duration_days=added['end_jd_tdb']-old['start_jd_tdb'],
        message=f'Tour extended by {options["duration_days"]:g} days with {len(tour["encounters"])} additional moon assists. Earlier arcs and capture retained.')
    if added.get('disposal'):
        report.update(disposal=added['disposal'],passes_intentional_entry_check=added['passes_intentional_entry_check'],message=added['message'])
    report['attempt_log_coverage']='complete_finite_attempts' if old.get('attempt_log_coverage')==added.get('attempt_log_coverage')=='complete_finite_attempts' else 'mixed_saved_examples'
    report['leg_limits']=dict(added.get('leg_limits',{}),start_jd_tdb=start,end_jd_tdb=added['end_jd_tdb'])
    report['total_onboard_including_source_mps']=report.get('upstream_onboard_delta_v_mps',0.)+report['total_system_delta_v_mps']
    from system_moon_capture import opportunity
    report['moon_capture_opportunity']=opportunity(report,moons,options)
    import math
    fraction=1-math.exp(-report['total_system_delta_v_mps']/(9.80665*options['chemical_isp_seconds']))
    report['propellant_estimate']=dict(wet_mass_kg=options['wet_mass_kg'],isp_seconds=options['chemical_isp_seconds'],fraction=fraction,required_kg=fraction*options['wet_mass_kg'])
    if complete:
        audit=old.get('moon_clearances',[])+added.get('moon_clearances',[])
        report.update(moon_clearances=audit,no_moon_impacts=all(a['altitude_km']>0 for a in audit),
            passes_moon_altitude_floor=all(a['altitude_km']>=options['min_moon_altitude_km']-.001 for a in audit),
            passes_planet_floor=bool(old.get('passes_planet_floor') and added.get('passes_planet_floor')))
    preview=json.loads((Path(folder)/'preview.json').read_text(encoding='utf-8'))
    new_preview=json.loads((tail/'preview.json').read_text(encoding='utf-8'))
    for path in preview['paths']:
        if 'dates_jd_tdb' in path or 'start_jd_tdb' not in path:continue
        historical_rows=rows[(rows[:,0]>=path['start_jd_tdb'])&(rows[:,0]<=path['end_jd_tdb'])]
        if not len(historical_rows):continue
        take=np.unique(np.r_[np.arange(0,len(historical_rows),max(1,len(historical_rows)//1500)),len(historical_rows)-1]);path['points']=historical_rows[take,1:4].tolist();path['dates_jd_tdb']=historical_rows[take,0].tolist()
    preview.update(paths=preview['paths']+new_preview['paths'],events=preview.get('events',[])+[e for e in new_preview['events'] if e.get('kind')!='capture'],
        moon_orbits=new_preview['moon_orbits'],extent_km=max(preview['extent_km'],new_preview['extent_km']),complete=complete)
    from system_scene import tracks
    visual=tracks(parent,moons,moon_state,old['start_jd_tdb'],added['end_jd_tdb'])
    preview['moon_tracks']=visual['moon_tracks']
    preview['planet_pole_vector']=new_preview.get('planet_pole_vector',preview.get('planet_pole_vector'))
    preview['start_jd_tdb']=old['start_jd_tdb'];preview['end_jd_tdb']=added['end_jd_tdb']
    preview['sunlight']=sorted(preview.get('sunlight',[])+new_preview.get('sunlight',[]),key=lambda s:s['jd_tdb'])
    atomic_json(output/'preview.json',preview);atomic_json(output/'report.json',report)
    _table(output/'burns.csv',burns);_table(output/'encounters.csv',encounters)
    attempts=json.loads((Path(folder)/'attempts.json').read_text(encoding='utf-8')) if (Path(folder)/'attempts.json').is_file() else []
    atomic_json(output/'attempts.json',attempts+tour.get('attempts',[]))
    from system_plan_history import save as remember_plan
    remember_plan(output,report,preview,np.loadtxt(output/'trajectory.xyzv',comments='#'))
    return report


def run(request,output,progress,cancel):
    from system_ops import normalize_options,usable_moons,coast_arc,search_tour,_PARENT_AUDIT,prepare_reference
    from system_ops_ephemerides import load
    q=json.loads(Path(request['candidate_file']).read_text(encoding='utf-8'))
    folder=Path(request['continuation_folder']);old,rows,hashes=read_parent(folder,q['id'],request.get('continuation_hashes'))
    if old.get('source_candidate_sha256') and old['source_candidate_sha256']!=digest(request['candidate_file']):
        raise ValueError('The candidate changed since the original tour was created')
    if old.get('disposal',{}).get('completed'):raise ValueError('This branch ends at atmospheric entry; select an earlier tour to continue')
    parent=old['parent'];options=normalize_options(request.get('options',{}),parent);_PARENT_AUDIT[0]=parent
    if options['automatic_goal']!='manual':
        import math
        options['max_total_correction_mps']=min(10000.,max(0.,-math.log1p(-options['max_propellant_fraction'])*9.80665*options['chemical_isp_seconds']-old['total_system_delta_v_mps']))
        options['correction_budget_scope']='additional_leg'
    spent=float(old.get('total_correction_mps',0.));remaining=options['max_total_correction_mps']-(0. if options.get('correction_budget_scope')=='additional_leg' else spent)
    if remaining<-.000001:raise ValueError(f'The tour already spent {spent:.3f} m/s of corrections; raise the total correction budget to continue')
    # Capture settings describe the existing insertion; they cannot alter history.
    for key in ('capture_periapsis_altitude_km','capture_apoapsis_km','capture_burn_cap_mps','prefer_low_inclination'):
        if key in old.get('options',{}):options[key]=old['options'][key]
    start=float(rows[-1,0]);initial=rows[-1,1:].copy();audit=[m for m in usable_moons(parent) if m.get('group')=='main' or m['id'] in options['moon_ids']]
    selected=[m for m in audit if m['id'] in options['moon_ids']]
    progress('Continuing from the saved final state; retaining the original capture and flybys...',phase='continuation')
    moon_state,sources=load(request['cache'],parent,audit,start,start+options['duration_days'],progress,cancel,(old.get('source') or {}).get('ephemeris_sources'))
    prepare_reference(request['cache'],parent,old['start_jd_tdb'],options,progress,cancel,(old.get('source') or {}).get('ephemeris_sources'))
    from system_ops_limits import check_state,bind_automatic_inclination
    bind_automatic_inclination(initial,parent,options,original_state=rows[0,1:])
    check_state(initial,parent,options,'Saved starting orbit; raise/clear the hard limit or undo later flybys')
    source=dict(old.get('source') or {},ephemeris_sources=sources,moons_checked=[m['name'] for m in audit],moons_selected_for_assists=[m['name'] for m in selected])
    def save(tour,complete=False):
        return write_extended(output,folder,old,rows,hashes,parent,start,initial,tour,audit,moon_state,options,source,complete,cancel)
    baseline=dict(arcs=[coast_arc(start,start+options['duration_days'],initial,BODIES[parent][1])],burns=[],encounters=[],attempts=[],counters={},correction_mps=0.)
    save(baseline)
    prior={m['name']:sum(e['body']==m['name'] for e in old.get('encounters',[])) for m in selected}
    tail_options=dict(options,max_total_correction_mps=max(0.,remaining),_prior_moon_counts=prior)
    tour=search_tour(parent,start,initial,selected,moon_state,tail_options,progress,cancel,save,audit)
    from system_tour_checkpoint import final_cancel
    cancel=final_cancel(cancel,tour)
    progress('Auditing the added arcs and preserving the earlier tour...',phase='clearance_audit')
    return save(tour,True)
