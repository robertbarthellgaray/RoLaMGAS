"""Shared exports which preserve independently validated finite-thrust cruise."""
from pathlib import Path
from dataclasses import replace
import csv, hashlib, json, math, shutil
import numpy as np
from scipy.interpolate import CubicHermiteSpline
from scipy.optimize import least_squares
from ephemeris import AU, DAY, BODIES, atomic_json, calendar
from electric_bridge import read, source_folder


def replay(case, plan, options, status):
    from low_thrust import ElectricVehicle, integrate_adaptive
    vehicle=ElectricVehicle(**options['vehicle']);mass=vehicle.initial_mass_kg;checks=[]
    launch=plan['nodes'][0]['periapsis_jd_tdb']
    for i,(a,b) in enumerate(zip(plan['nodes'],plan['nodes'][1:]),1):
        status(f'Independent finite-thrust replay · leg {i}/{len(plan["nodes"])-1}')
        control=read(case/f'leg_{i:02d}_controls.json')
        v=replace(vehicle,initial_mass_kg=mass,array_age_days=vehicle.array_age_days+a['exit_jd_tdb']-launch)
        edges=np.asarray(control['edges_days']);u=np.asarray(control['controls'])
        if edges.ndim!=1 or len(edges)<2 or u.shape!=(len(edges)-1,3) or not np.isfinite(edges).all() or not np.isfinite(u).all() or np.any(np.diff(edges)<=0) or abs(edges[0])>1e-8 or abs(edges[-1]-(b['entry_jd_tdb']-a['exit_jd_tdb']))>1e-6 or np.max(np.linalg.norm(u,axis=1))>1+1e-7:
            raise ValueError('Invalid saved electric control history')
        _,y=integrate_adaptive(a['exit_state_km_kms'],edges,u,v)
        error=float(np.linalg.norm(y[-1,:3]-b['entry_state_km_kms'][:3]));velocity=float(np.linalg.norm(y[-1,3:6]-b['entry_state_km_kms'][3:])*1000)
        if error>options['position_tolerance_km'] or velocity>options['velocity_tolerance_mps'] or np.min(y[:,6])<vehicle.minimum_mass_kg-1e-5 or np.min(np.linalg.norm(y[:,:3],axis=1))/AU<vehicle.minimum_solar_radius_au-1e-8:
            raise ValueError(f'Electric replay did not connect leg {i}: {error:.3f} km / {velocity:.5f} m/s')
        mass=float(y[-1,6]);checks.append(dict(leg=i,position_error_km=error,velocity_error_mps=velocity,final_mass_kg=mass))
    return checks


def state_spline(rows):
    epoch=rows[0,0];s=CubicHermiteSpline((rows[:,0]-epoch)*DAY,rows[:,1:4],rows[:,4:7])
    return lambda t:np.r_[s((t-epoch)*DAY),s((t-epoch)*DAY,1)]


def retarget(rows,node,ep,altitude,inclination,spans,refine,status,plane_target=None):
    """Solve a finite arrival with a single explicit impulse in a genuine coast.

    Position is matched by Lambert from the burn point to the finite SOI entry;
    incoming velocity is matched by varying the arrival asymptote/B-plane.
    No impulse is inserted at SOI entry. Existing thrust commands are untouched.
    """
    from dynamics import lambert
    from electric_multiple_shooting import tangent_axes
    from electric_propulsion import node_from_peri,hyperbolic_state,electric_parameters,relative_patch_state
    from arrival_geometry import planet_pole,target_plane_axis,closest_plane_axis,validate_plane_target
    plane_target=validate_plane_target(plane_target)
    from integrate_export import solar_piece
    last_thrust=max((s['end_jd_tdb'] for s in spans if s.get('active_thrust')),default=-float('inf'))
    coast=next((s for s in reversed(spans) if s['center']=='Sun' and not s['active_thrust'] and s['start_jd_tdb']>=last_thrust-1e-9 and s['end_jd_tdb']<=node['entry_jd_tdb']+1e-7),None)
    if coast is None or coast['end_jd_tdb']-coast['start_jd_tdb']<.01:
        raise ValueError('Arrival retargeting needs an unpowered final solar coast; extend the electric cutoff earlier and solve again')
    original=state_spline(rows);uin=np.array(node['incoming_vinf_kms']);speed=np.linalg.norm(uin);a=uin/speed
    lon=math.atan2(a[1],a[0]);lat=math.asin(a[2]);p=np.array(node['peri_r_km']);p/=np.linalg.norm(p)
    q,w=tangent_axes(a);side=p-a*(p@a);phi=math.atan2(side@w,side@q)
    radius=electric_parameters(node['body'])[2]+altitude;mu=electric_parameters(node['body'])[1];date=node['periapsis_jd_tdb'];pole=planet_pole(node['body'],date) if inclination is not None else None
    if plane_target:
        pole=np.array(plane_target['pole_vector']);axis=closest_plane_axis(a,pole);side=np.cross(a,axis);phi=math.atan2(side@w,side@q)
    if inclination is not None:
        axis=target_plane_axis(a,pole,np.cross(node['peri_r_km'],node['peri_v_kms']),inclination)
        side=np.cross(a,axis);phi=math.atan2(side@w,side@q)
    initial=np.array([speed,lon,lat,phi]);best=None
    start=coast['start_jd_tdb']+2/DAY;end=coast['end_jd_tdb']-2/DAY
    for fraction in ([0.,.25,.5] if refine else [0.]):
        burn=start+fraction*(end-start);before=original(burn)
        status(f'Targeting finite arrival · correction timing {fraction:.0%} into final coast')
        def evaluate(x):
            speed,lon,lat,phi=x;a=np.array([math.cos(lat)*math.cos(lon),math.cos(lat)*math.sin(lon),math.sin(lat)])
            q,w=tangent_axes(a);side=math.cos(phi)*q+math.sin(phi)*w
            if plane_target:side=np.cross(a,closest_plane_axis(a,pole))
            alpha=math.asin(1/(1+radius*speed*speed/mu)) if mu else 0.
            p=math.sin(alpha)*a+math.cos(alpha)*side;t=math.cos(alpha)*a-math.sin(alpha)*side
            n=node_from_peri(node['body'],date,radius*p,math.sqrt(speed*speed+2*mu/radius)*t,ep,'arrival')
            if n['entry_jd_tdb']<=burn:raise ValueError('Arrival SOI begins before the available coast correction')
            departure,arrival=lambert(before[:3],np.array(n['entry_state_km_kms'][:3]),n['entry_jd_tdb']-burn,(0,True))
            residual=list(arrival-np.array(n['entry_state_km_kms'][3:]))
            if inclination is not None:
                h=np.cross(p,t);residual.append(10*(h@pole-math.cos(math.radians(inclination))))
            else:residual.append(1e-5*(phi-initial[3]))
            return np.array(residual),n,departure
        def residual(x):
            try:return evaluate(x)[0]
            except (ValueError,RuntimeError):return np.ones(4)*1e4
        fit=least_squares(residual,initial,bounds=([.15,lon-math.pi,-math.pi/2+1e-5,phi-2*math.pi],[max(100.,speed*3),lon+math.pi,math.pi/2-1e-5,phi+2*math.pi]),diff_step=2e-5,xtol=1e-11,ftol=1e-11,gtol=1e-11,max_nfev=160)
        result,n,velocity=evaluate(fit.x)
        if np.linalg.norm(result[:3])*1000>0.05 or (inclination is not None and abs(result[3])>1e-6):continue
        delta=velocity-before[3:];cost=float(np.linalg.norm(delta))
        if best is None or cost<best[0]:best=(cost,burn,before,delta,n)
    if best is None:raise ValueError('Arrival altitude/inclination did not connect without an SOI burn; try another inclination or an earlier electric cutoff')
    cost,burn,before,delta,n=best
    reference=dict(start_jd=burn,end_jd=n['entry_jd_tdb'],r=before[:3].tolist(),v=(before[3:]+delta).tolist())
    solar=solar_piece(burn,n['entry_jd_tdb'],before[:3],np.array(n['entry_state_km_kms'][:3]),reference,True,boundary_velocities=(before[3:]+delta,np.array(n['entry_state_km_kms'][3:])))
    if solar['numerical_error_km']>1. or np.linalg.norm(solar['state'](n['entry_jd_tdb'])[3:]-np.array(n['entry_state_km_kms'][3:]))>.00005:
        raise ValueError('Retargeted solar arc did not independently join the planetary SOI')
    def arrival(t):return ep.state(n['body'],t)+relative_patch_state(n,t)
    patch=dict(start=n['entry_jd_tdb'],end=date,state=arrival,kind='planet',body=n['body'],force_center=n['body'],numerical_error_km=0.)
    left=burn-.5/DAY;prefix=np.vstack([rows[rows[:,0]<left],np.r_[left,original(left)]])
    solar['start']=burn+.5/DAY
    burn_row=dict(kind='electric_arrival_correction',label='Arrival targeting during final unpowered coast',julian_date_tdb=burn,date=calendar(burn),magnitude_kms=cost,delta_v_x_kms=delta[0],delta_v_y_kms=delta[1],delta_v_z_kms=delta[2])
    return prefix,[solar]+([patch] if date>n['entry_jd_tdb'] else []),n,burn_row


def object_continuation(node,ep,end):
    from electric_propulsion import electric_parameters,relative_patch_state
    from dynamics import kepler
    date=node['periapsis_jd_tdb'];pieces=[];last=min(end,node['exit_jd_tdb'])
    if last>date:
        pieces.append(dict(start=date,end=last,state=lambda t:ep.state(node['body'],t)+relative_patch_state(node,t),kind='planet',body=node['body'],force_center=node['body'],numerical_error_km=0.))
    else:last=date
    if end>last:
        state=ep.state(node['body'],last)+relative_patch_state(node,last)
        pieces.append(dict(start=last,end=end,state=lambda t:np.r_[kepler(state[:3],state[3:],(t-last)*DAY)],kind='solar',force_center='Sun',numerical_error_km=0.))
    return pieces


def export(candidate,config,output,arrival_altitude_km=None,powered_flybys=None,post_flyby_months=0.,arrival_inclination_deg=None,refine_patches=True,patch_epoch_shift_days=2.):
    from app_paths import APP_VERSION
    from electric_propulsion import prepare_ephemerides,electric_parameters,electric_target
    from integrate_export import validate_post_flyby_months,MONTH_DAYS,post_flyby_pieces,sample_piece,clearances
    from arrival_geometry import validate_inclination,capture_assessment
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    def status(message):atomic_json(output/'integration_status.json',dict(state='running',message=message))
    q=read(candidate);case=source_folder(q);source=read(case/'electric_report.json');plan=read(case/'plan.json');options=read(case/'options.json')
    for filename,key in [('trajectory.xyzv','trajectory_sha256'),('plan.json','plan_sha256')]:
        if hashlib.sha256((case/filename).read_bytes()).hexdigest()!=q['electric_source'][key]:raise ValueError('Saved electric source changed; reopen the validated candidate')
    for filename,digest in q['electric_source'].get('controls_sha256',{}).items():
        if Path(filename).name!=filename or hashlib.sha256((case/filename).read_bytes()).hexdigest()!=digest:raise ValueError('Saved electric controls changed; reopen the validated candidate')
    if not source.get('feasible'):raise ValueError('Electric cruise has not connected')
    descriptor=q.get('target_object') or options.get('target_object') or config.get('target_object')
    if descriptor:electric_target(descriptor)
    rows=np.loadtxt(case/'trajectory.xyzv');checks=replay(case,plan,options,status);node=plan['nodes'][-1]
    if abs(checks[-1]['final_mass_kg']-source['final_mass_kg'])>.01:raise ValueError('Saved vehicle or controls no longer reproduce the validated fuel use')
    from arrival_geometry import validate_plane_target
    plane_target=validate_plane_target(config.get('_arrival_plane_target'))
    if plane_target and arrival_inclination_deg is not None:raise ValueError('Choose a reference-plane target or arrival inclination, not both')
    months=validate_post_flyby_months(post_flyby_months);inclination=validate_inclination(arrival_inclination_deg)
    altitude=node['altitude_km'] if arrival_altitude_km is None else float(arrival_altitude_km)
    if not math.isfinite(altitude) or altitude<=0:raise ValueError('Arrival altitude must be positive and finite')
    encounter=node['periapsis_jd_tdb'];end=encounter+months*MONTH_DAYS
    # SOI reconstruction needs margin before launch and beyond final periapsis.
    margin=max(400.,2*(node['periapsis_jd_tdb']-node['entry_jd_tdb']))
    ep=prepare_ephemerides(config.get('cache',str(case.parents[3]/'cache')),q['bodies'],rows[0,0]-margin,max(end,encounter+margin),lambda **k:status(k['message']))
    spans=[]
    for s in source['propulsion_timeline']:
        center='Sun' if s['phase']=='Solar cruise' else next(n['body'] for n in plan['nodes'] if n['entry_jd_tdb']-1e-7<=s['start_jd_tdb'] and s['end_jd_tdb']<=n['exit_jd_tdb']+1e-7)
        span=dict(center=center,start_jd_tdb=s['start_jd_tdb'],end_jd_tdb=s['end_jd_tdb'],active_thrust=s['engine_state']=='ON',propulsion='electric' if s['engine_state']=='ON' else 'coast')
        if spans and center=='Sun' and not span['active_thrust'] and spans[-1]['center']=='Sun' and not spans[-1]['active_thrust'] and abs(spans[-1]['end_jd_tdb']-span['start_jd_tdb'])<1e-7:spans[-1]['end_jd_tdb']=span['end_jd_tdb']
        else:spans.append(span)
    pieces=[];burns=[]
    if abs(altitude-node['altitude_km'])>1e-6 or inclination is not None or plane_target:
        rows,pieces,node,burn=retarget(rows,node,ep,altitude,inclination,spans,refine_patches,status,plane_target);burns.append(burn)
        spans=[dict(s,end_jd_tdb=min(s['end_jd_tdb'],burn['julian_date_tdb'])) for s in spans if s['start_jd_tdb']<burn['julian_date_tdb']]
    relative=np.r_[node['peri_r_km'],node['peri_v_kms']];initial=ep.state(node['body'],encounter)+relative
    assessment=capture_assessment(node['body'],encounter,electric_parameters(node['body'])[1],np.array(node['incoming_vinf_kms']),relative[:3],relative[3:],inclination) if node['body'] in BODIES else None
    if node['body'] not in BODIES and inclination is not None:raise ValueError('This target has no supported equatorial pole; leave arrival inclination blank')
    arrival=dict(body=node['body'],epoch_jd_tdb=encounter,epoch=calendar(encounter),frame='Target-centered Ecliptic J2000; geometric km, km/s; TDB',position_km=relative[:3].tolist(),velocity_kms=relative[3:].tolist(),heliocentric_state_km_kms=initial.tolist(),planet_state_km_kms=ep.state(node['body'],encounter).tolist(),altitude_km=node['altitude_km'],capture_assessment=assessment,note='Incoming periapsis; no capture burn has been applied.')
    if months:
        n=dict(body=node['body'],date=encounter,rp=np.linalg.norm(relative[:3]),peri_position=relative[:3],peri_in_velocity=relative[3:],soi=node['soi_radius_km'])
        pieces+=post_flyby_pieces(n,ep,end,initial) if node['body'] in BODIES else object_continuation(node,ep,end)
    status('Sampling the preserved cruise and auditing planetary clearances')
    groups=[[(float(r[0]),r[1:]) for r in rows]];prefix=dict(start=rows[0,0],end=rows[-1,0],state=state_spline(rows),kind='electric',numerical_error_km=max(c['position_error_km'] for c in checks))
    for p in pieces:
        group=sample_piece(p)
        if group[0][0]<=groups[-1][-1][0]:group=group[1:]
        groups.append(group);spans.append(dict(center=p.get('force_center','Sun'),start_jd_tdb=p['start'],end_jd_tdb=p['end'],active_thrust=False,propulsion='coast'))
    flattened=np.array([np.r_[t,y] for g in groups for t,y in g]);audit=clearances([prefix]+pieces,groups,ep)
    if np.any(np.diff(flattened[:,0])<=0) or not np.isfinite(flattened).all():raise ValueError('Export dates must be finite and increasing')
    np.savetxt(output/'trajectory.xyzv',flattened,fmt=['%.12f']+['%.9f']*6,header='Validated electric cruise plus explicit arrival corrections; Sun/ECLIPJ2000 km km/s JD TDB')
    np.savetxt(output/'trajectory.csv',flattened,delimiter=',',comments='',header='julian_date_tdb,x_km,y_km,z_km,vx_kms,vy_kms,vz_kms')
    def table(name,data,empty=()):
        with (output/(name+'.csv')).open('w',encoding='utf-8',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for r in data for k in r)) or list(empty));writer.writeheader();writer.writerows(data)
    table('burns',burns,('kind','label','julian_date_tdb','date','magnitude_kms'));table('planet_clearances',audit)
    table('encounters',[dict(body=n['body'],julian_date_tdb=n['periapsis_jd_tdb'],date=calendar(n['periapsis_jd_tdb']),altitude_km=n['altitude_km']) for n in plan['nodes'][:-1]+[node]])
    atomic_json(output/'arrival_state.json',arrival);table('arrival_state',[dict(julian_date_tdb=encounter,**dict(zip(['x_km','y_km','z_km','vx_kms','vy_kms','vz_kms'],relative)))])
    for filename in ['electric_report.json','electric_report.html','propulsion_timeline.csv','mission_events.csv','thrust_schedule.csv','thrust_history.csv']:
        if (case/filename).exists():shutil.copy2(case/filename,output/filename)
    chemical=sum(b['magnitude_kms'] for b in burns);violations=list(q.get('electric_warnings',[]))
    if chemical>config.get('max_single_dsm_kms',.7):violations.append('Added arrival correction exceeds the individual chemical burn cap')
    if chemical>config.get('max_dsm_kms',1.):violations.append('Added arrival correction exceeds the chemical correction budget')
    report=dict(engine_version=APP_VERSION,propulsion_mode='electric',model=source['model'],propagation_model='finite_thrust_patched_conics',nbody_propagation=False,
        candidate_id=q['id'],target_object=descriptor,arrival_model=node.get('arrival_model','Finite two-body gravitational arrival patch'),source_candidate_sha256=hashlib.sha256(Path(candidate).read_bytes()).hexdigest(),force_segments=sorted(spans,key=lambda s:s['start_jd_tdb']),
        force_model=dict(heliocentric_coasts='Sun gravity plus commanded electric acceleration during engine ON intervals',planetary_patches='Single encounter planet only',simultaneous_multiple_gravity_sources=False),
        arrival_plane_target_option=plane_target,arrival_altitude_option_km=arrival_altitude_km,arrival_inclination_option_deg=arrival_inclination_deg,arrival_state=arrival,
        final_encounter_jd_tdb=encounter,post_flyby_months=months,post_flyby_end_date=calendar(end),start_jd_tdb=float(flattened[0,0]),end_jd_tdb=float(flattened[-1,0]),rows=len(flattened),
        numerical_validation_passed=True,electric_replay=checks,maximum_arc_endpoint_error_km=max(c['position_error_km'] for c in checks),maximum_position_join_residual_km=max(c['position_error_km'] for c in checks),
        no_sample_bracketed_planet_or_sun_impacts=all(r['altitude_km']>0 for r in audit),planet_clearances=audit,planets_checked=list(ep.splines),planets_omitted_from_clearance_check=[b for b in BODIES if b not in ep.splines],
        exported_launch_c3_km2_s2=q['launch_c3_km2_s2'],exported_arrival_vinf_kms=node['vinf_kms'],initial_mass_kg=source['initial_mass_kg'],final_mass_kg=source['final_mass_kg'],electric_propellant_kg=source['propellant_kg'],electric_delta_v_kms=source['integrated_thrust_delta_v_kms'],
        total_onboard_delta_v_kms=source['integrated_thrust_delta_v_kms']+chemical,chemical_correction_delta_v_kms=chemical,patch_join_delta_v_kms=chemical,candidate_dsm_kms=0.,powered_flybys_active=False,
        candidate_passes_requested_limits=not violations,requirement_violations=violations,passes_original_onboard_budget=chemical<=config.get('max_dsm_kms',1.),requested_limits={k:config.get(k) for k in ('min_c3','max_c3','max_dsm_kms','max_single_dsm_kms','max_arrival_vinf_kms','max_years')},
        refine_patches_option=bool(refine_patches),patch_epoch_shift_days_option=patch_epoch_shift_days,finite_targeting=dict(applied=False),ephemeris_sources=ep.manifest,
        limitations=['Electric cruise preserved; independently replayed with saved controls. Numerical endpoint tolerances do not constitute a navigation or n-body validation.', 'Arrival changes add an explicit chemical coast correction. Its propellant is not deducted from the xenon mass; chemical propulsion sizing remains separate.', 'Capture burns are estimates only. Moon/ring and spacecraft engineering constraints are not included.'])
    atomic_json(output/'finite_targeting.json',dict(applied=bool(burns),propulsion_mode='electric',corrections=burns,note='Continuous electric cruise preserved. Arrival correction, if requested, is applied in the final engine-OFF coast; no SOI-entry impulse.'))
    atomic_json(output/'integration_report.json',report)
    atomic_json(output/'integration_status.json',dict(state='finished',message='Electric trajectory validated and exported; finite-thrust cruise preserved.'))
    return report
