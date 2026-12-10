"""Package a complete local-system tour with matching geometric JPL body patches."""
import bootstrap  # noqa: F401
from pathlib import Path
import argparse,hashlib,json,math,re,shutil,zipfile
import numpy as np
from ephemeris import BODIES,DAY,JD0,MU_SUN,atomic_json,calendar


def validate_options(options,parent):
    from system_ops import usable_moons
    if not isinstance(options,dict):raise ValueError('System package options must be an object')
    profile=options.get('patch_profile','encounter_keplerian')
    if profile not in ('encounter_keplerian','precision','all_moons_low_res'):raise ValueError('Select encounter Keplerian, full-tour JPL precision or all-moons low-resolution patches')
    model=options.get('model','auto')
    if model not in ('auto','Panels','RTG'):raise ValueError('Select auto, Panels or RTG')
    patch=options.get('patch_planet',True)
    if not isinstance(patch,bool):raise ValueError('Patch planet must be boolean')
    moons=options.get('moon_ids',[m['id'] for m in usable_moons(parent)])
    if not isinstance(moons,list):raise ValueError('Select moon patch IDs as a list')
    moons=list(dict.fromkeys(str(v) for v in moons));valid={m['id'] for m in usable_moons(parent)}
    if any(m not in valid for m in moons):raise ValueError('Unsupported moon patch')
    padding=float(options.get('padding_days',3.))
    if not math.isfinite(padding) or not 0<=padding<=365.25:raise ValueError('Patch padding must be between zero and 365.25 days on each side')
    step=options.get('step_minutes')
    if step in (None,''):step=None
    else:
        step=float(step)
        if not math.isfinite(step) or not 1<=step<=1440:raise ValueError('Patch sample spacing must be between one minute and one day')
    cruise_planets=options.get('cruise_planets')
    if cruise_planets is not None:
        if not isinstance(cruise_planets,list) or any(not isinstance(name,str) or name not in BODIES for name in cruise_planets):
            raise ValueError('Select valid cruise planet names as a list')
        cruise_planets=list(dict.fromkeys(name for name in cruise_planets if name!=parent))
    return dict(model=model,patch_planet=patch,cruise_planets=cruise_planets,moon_ids=moons,padding_days=padding,step_minutes=step,patch_profile=profile)


def make_patches(root,parent,moons,start,end,cache,sources,options,progress,cancel,events,*,parent_source=None,parent_start=None,parent_anchor=None,encounter_epochs=None):
    from planet_moon_patch import templates,compact_vectors,spline_states,orbital_period_days
    from system_ops_ephemerides import load,restore,load_parent
    if options.get('patch_profile','encounter_keplerian')=='encounter_keplerian':
        moons=[m for m in moons if (encounter_epochs or {}).get(m['name'])]
    _,provenance=load(cache,parent,moons,start,end,progress,cancel,sources)
    splines={name:restore(cache,provenance[name]) for name in [m['name'] for m in moons]}
    middle=(start+end)/2;parent_state=np.zeros(6)
    periods={m['name']:orbital_period_days(parent_state,spline_states(splines[m['name']],(middle-JD0)*DAY),BODIES[parent][1],m['gm']) for m in moons}
    if options.get('patch_profile','encounter_keplerian')=='encounter_keplerian':
        # Drift checks also need geometric coverage at both ends of every fitted
        # orbital period, including long-period moons near the tour boundaries.
        from celestia_kepler_patch import from_state
        for moon in moons:
            for epoch in (encounter_epochs or {}).get(moon['name'],[]):
                elements=from_state(spline_states(splines[moon['name']],(epoch-JD0)*DAY),epoch,BODIES[parent][1]+moon['gm'])
                half=elements['Period']*365.25/2
                start=min(start,epoch-half);end=max(end,epoch+half)
    else:
        # Full-tour sampled profiles retain their common coverage window.
        span=max(end-start,max(periods.values(),default=0.));start=middle-span/2;end=middle+span/2
    if any(s.x[0]>(start-JD0)*DAY or s.x[-1]<(end-JD0)*DAY for s in splines.values()):
        _,provenance=load(cache,parent,moons,start,end,progress,cancel,provenance)
        splines={name:restore(cache,provenance[name]) for name in splines}
    if options['patch_planet']:
        saved_parent=provenance.get(parent)
        if parent_source is not None:saved_parent=dict(original_tables=parent_source,extension_tables=saved_parent) if saved_parent else parent_source
        planet_epochs=(encounter_epochs or {}).get(parent) or ([parent_anchor[0]] if parent_anchor is not None else list(events))
        # Planets are patched only around their own encounters, never from launch
        # through a distant arrival or throughout a later moon tour.
        splines[parent],provenance[parent]=load_parent(cache,parent,min(planet_epochs)-2,max(planet_epochs)+2,progress,cancel,saved_parent)
    stock=templates();patches=[]
    bodies=([dict(name=parent)] if options['patch_planet'] else [])+moons
    for body_index,body in enumerate(bodies,1):
        if cancel():raise InterruptedError('Celestia package stopped')
        name=body['name'];center='Sol' if name==parent else 'Sol/'+parent
        body_start=min(start,parent_start) if name==parent and parent_start is not None else start;body_end=end
        def step(message,phase='jpl_patch',**extra):progress(f'{body_index}/{len(bodies)} · {name} · '+message,phase=phase,body=name,body_index=body_index,body_count=len(bodies),**extra)
        step('sampling cached JPL vectors',phase='patch_sampling')
        row=next((r for r in stock['objects'] if r['name']==name and r['parent']==center),None)
        fallback=row is None
        if fallback:
            if name==parent:raise ValueError('No original Celestia orbital definition available for '+name)
            from celestia_kepler_patch import from_state,orbit_text
            from ephemeris import AU
            elements=from_state(spline_states(splines[name],(middle-JD0)*DAY),middle,BODIES[parent][1]+body['gm'])
            elements['SemiMajorAxis']*=AU;elements['Period']*=365.25
            row=dict(properties={'OrbitFrame':f'OrbitFrame {{ EclipticJ2000 {{ Center "{center}" }} }}','EllipticalOrbit':orbit_text(elements)})
            step('stock orbit unavailable; using JPL sampled patch with approximate osculating orbit outside coverage',phase='patch_fallback')
        if name==parent:
            from celestia_kepler_patch import create_patch
            if parent_anchor is not None:
                anchor_jd,anchor_state=parent_anchor;predicted=spline_states(splines[parent],(anchor_jd-JD0)*DAY)
                if np.linalg.norm(predicted[:3]-np.asarray(anchor_state)[:3])>.001 or np.linalg.norm(predicted[3:]-np.asarray(anchor_state)[3:])*1000>.001:
                    raise ValueError('JPL destination source disagrees with the original arrival state')
            def planet_state(t):return np.asarray(parent_anchor[1]) if parent_anchor is not None and t==parent_anchor[0] else spline_states(splines[name],(t-JD0)*DAY)
            patches.append(create_patch(root,name,row['properties'],planet_epochs,planet_state,MU_SUN+BODIES[name][1],provenance[name],half_days=2.))
            step('finished · encounter-local Keplerian orbit · no planet XYZV',phase='patch_complete',output_samples=0,retained_samples=0,source_samples=len(planet_epochs),checked_intervals=0)
            continue
        if options.get('patch_profile','encounter_keplerian')=='encounter_keplerian':
            epochs=(encounter_epochs or {}).get(name,[])
            if not epochs:
                step('no flybys · original Celestia orbit retained',phase='patch_complete',output_samples=0)
                continue
            from celestia_kepler_patch import create_patch
            patch=create_patch(root,name,row['properties'],epochs,
                lambda t:spline_states(splines[name],(t-JD0)*DAY),
                BODIES[parent][1]+body['gm'],provenance[name],center=center,one_period=True)
            patch.update(stock_orbit_available=not fallback,outside_window_model='original Celestia orbit' if not fallback else 'approximate JPL osculating two-body orbit')
            patches.append(patch)
            step(f'finished · {len(epochs)} encounter Keplerian windows · no moon XYZV',phase='patch_complete',output_samples=0)
            continue
        used=[splines[name]]
        a=(body_start-JD0)*DAY;b=(body_end-JD0)*DAY
        extra=np.array([(float(t)-JD0)*DAY for t in events if body_start<=float(t)<=body_end])
        times=np.unique(np.r_[a,b,extra,*[s.x[(s.x>a)&(s.x<b)] for s in used]])
        dates=JD0+times/DAY
        values=spline_states(splines[name],times)
        low_res=options.get('patch_profile','precision')=='all_moons_low_res'
        maxstep=8. if name==parent else min(.25,periods.get(name,8.)/(8 if low_res else 32))
        if options['step_minutes'] is not None:maxstep=min(maxstep,options['step_minutes']/1440)
        # Add requested spacing before thinning, without degrading solver data.
        if np.max(np.diff(dates))>maxstep+1e-10:
            dates=np.unique(np.r_[dates,np.arange(body_start,body_end,maxstep)])
            times=(dates-JD0)*DAY;values=spline_states(splines[name],times)
        if name==parent and parent_anchor is not None:
            anchor_jd,anchor_state=parent_anchor;anchor_state=np.asarray(anchor_state,dtype=float)
            predicted=spline_states(splines[parent],(anchor_jd-JD0)*DAY)
            if np.linalg.norm(predicted[:3]-anchor_state[:3])>.001 or np.linalg.norm(predicted[3:]-anchor_state[3:])*1000>.001:
                raise ValueError('The JPL destination source disagrees with the original arrival planet state')
            if not np.any(dates==anchor_jd):
                dates=np.r_[dates,anchor_jd];values=np.vstack([values,anchor_state]);order=np.argsort(dates);dates=dates[order];values=values[order]
            else:values[np.flatnonzero(dates==anchor_jd)[0]]=anchor_state
        step(f'compressing {len(dates):,} source samples',phase='patch_compression')
        def compressed(kept,total,processed):step(f'compression · {kept:,} samples retained · {processed:,} intervals checked',phase='patch_compression',retained_samples=kept,source_samples=total,checked_intervals=processed)
        near_dates=(encounter_epochs or {}).get(name,events if name==parent else [])
        windows=[(t-.125,t+.125,.01 if name==parent else .05,1e-7 if name==parent else 1e-6) for t in near_dates]
        dates,values,compression=compact_vectors(dates,values,middle,
            position_tolerance_km=(1. if name==parent else 100.) if low_res else .05,velocity_tolerance_kms=.01 if low_res else 1e-6,
            max_step_days=maxstep,progress=compressed,cancel=cancel,retain_dates=events,precision_windows=windows)
        step(f'writing {len(dates):,} XYZV samples',phase='patch_writing',output_samples=len(dates))
        if not np.isfinite(values).all():raise ValueError('Nonfinite JPL patch vectors for '+name)
        props=row['properties'];old='\n'.join(props.values());spin='\n'.join(v for k,v in props.items() if k not in ('OrbitFrame','EllipticalOrbit','CustomOrbit'))
        if name=='Titan' and 'UniformRotation' in props and not re.search(r'\bPeriod\b',re.sub(r'#[^\n]*','',props['UniformRotation'])):
            spin=spin.replace(props['UniformRotation'],props['UniformRotation'].replace('{','{\n Period 382.690104',1))
        stem='jpl_'+name.casefold();file=stem+'.xyzv';ssc=stem+'_patch.ssc'
        np.savetxt(root/'data'/file,np.c_[dates,values],fmt=['%.12f']+['%.10f']*6)
        text=(f'# JPL system-tour patch; original orbit restored outside this window.\nModify "{name}" "{center}"\n{{\n Timeline [\n'
            f' {{ Ending {body_start:.12f}\n{old}\n }}\n'
            f' {{ Ending {body_end:.12f}\n OrbitFrame {{ EclipticJ2000 {{ Center "{center}" }} }}\n'
            f' SampledTrajectory {{ Source "{file}" DoublePrecision true Interpolation "cubic" }}\n{spin}\n }}\n'
            f' {{\n{old}\n }}\n ]\n}}\n')
        (root/ssc).write_text(text,encoding='utf-8')
        step(f'finished · {len(dates):,} XYZV samples',phase='patch_complete',output_samples=len(dates))
        patches.append(dict(stock_orbit_available=not fallback,outside_window_model='original Celestia orbit' if not fallback else 'approximate JPL osculating two-body orbit',body=name,center=center,start_jd_tdb=body_start,end_jd_tdb=body_end,rows=len(dates),
            orbital_period_days=periods.get(name),compression=compression,files=[ssc,'data/'+file],
            trajectory_sha256=hashlib.sha256((root/'data'/file).read_bytes()).hexdigest(),
            ephemeris_sources={k:provenance[k] for k in [name]},original_properties=props))
    metadata=dict(patches=patches,source_catalog={k:v for k,v in stock.items() if k!='objects'},
        frame='Geometric Ecliptic J2000; JD TDB, km, km/s',
        profile=options.get('patch_profile','encounter_keplerian'),note='Encounter Keplerian moons match the geometric JPL state at each flyby and run for one orbital period centered on it, clipped at midpoints when windows overlap. Full-tour JPL profiles use checked Hermite interpolation. Original Celestia orbits resume outside patch windows; saved solver data is unchanged.')
    atomic_json(root/'reports/planet_moon_patches.json',metadata)
    return metadata


def audit_encounters(root,report,parts,patches):
    """Read back written spacecraft and moon orbits at actual local periapses."""
    from scipy.interpolate import CubicHermiteSpline
    from celestia_kepler_patch import patch_state
    root=Path(root);curves={};checks=[]
    for event in report.get('encounters',[]):
        epoch=event['julian_date_tdb'];name=event['body']
        patch=next((p for p in patches['patches'] if p['body']==name),None)
        if patch is None:continue
        part=next(p for p in parts if p['start_jd_tdb']<=epoch<=p['end_jd_tdb'])
        source=part['source']
        if source not in curves:
            data=np.loadtxt(root/source,ndmin=2)
            curves[source]=CubicHermiteSpline((data[:,0]-JD0)*DAY,data[:,1:4],data[:,4:7],extrapolate=False)
        craft=curves[source]((epoch-JD0)*DAY);moon=patch_state(patch,root,epoch)
        radius=float(np.linalg.norm(craft-moon[:3]));expected=float(event['periapsis_radius_km'])
        error=abs(radius-expected)
        if not math.isfinite(error) or error>.1:
            raise ValueError(f'{name} written Celestia encounter differs from the saved periapsis by {error:.6g} km')
        checks.append(dict(body=name,epoch_jd_tdb=epoch,expected_radius_km=expected,written_radius_km=radius,
            altitude_km=float(event['altitude_km']),radius_error_km=error,passed=True))
    return dict(passed=True,encounters=checks,maximum_radius_error_km=max((r['radius_error_km'] for r in checks),default=0.),
        note='Written XYZV and SSC readback at actual local periapsis epochs. Other installed addons can override the same moons; use only one active orbital override for each body.')


def build(request,output,progress,cancel):
    from system_ops_continuation import read_parent,digest
    from system_ops import usable_moons
    from celestia_package import choose_model,MODELS,texture_references,HERE
    from app_paths import RESOURCE_ROOT,APP_VERSION
    folder=Path(request['study_folder']);candidate=json.loads((folder/'source_candidate.json').read_text(encoding='utf-8'))
    config=json.loads((folder/'source_config.json').read_text(encoding='utf-8'))
    report,rows,hashes=read_parent(folder,candidate['id'],request.get('study_hashes'))
    if report.get('source_candidate_sha256') and report['source_candidate_sha256']!=digest(folder/'source_candidate.json'):
        raise ValueError('The tour source candidate changed')
    from system_bodies import ensure_parent
    parent=ensure_parent(report['parent']);options=validate_options(request.get('options',{}),parent)
    from system_cruise_export import prepare,copy_cruise,write_spacecraft,verify_handoff
    progress('Locating the original validated interplanetary cruise...',phase='cruise_source')
    cruise=prepare(folder,report,rows,candidate,request['cache'])
    selected,reason=choose_model(candidate,config,0.,options['model']);filename=MODELS[selected]
    model=next((p for p in (HERE.parent/filename,RESOURCE_ROOT/'model_assets'/filename) if p.is_file()),None)
    if model is None:raise ValueError('Missing spacecraft model: '+filename)
    job=folder.name
    if not re.fullmatch(r'[a-f0-9]{12}',candidate['id']) or not re.fullmatch(r'[a-f0-9]{12}',job):raise ValueError('Invalid system-tour identity')
    addon=f'SystemTour_{candidate["id"]}_{job}_{selected}';output=Path(output);root=output/addon
    for sub in ('data','models','reports'):(root/sub).mkdir(parents=True,exist_ok=True)
    progress('Packaging the interplanetary cruise and complete system tour...',phase='package')
    shutil.copy2(model,root/'models'/filename);shutil.copy2(folder/'trajectory.xyzv',root/'data/trajectory.xyzv')
    for reference in texture_references(model):
        if Path(reference).name!=reference:raise ValueError('Invalid model texture path')
        texture=next((p for p in (model.parent/reference,model.parent/'textures/medres'/reference,model.parent/'textures'/reference) if p.is_file()),None)
        if texture is None:raise ValueError('Missing model texture: '+reference)
        (root/'textures/medres').mkdir(parents=True,exist_ok=True);shutil.copy2(texture,root/'textures/medres'/reference)
    object_name=f'RoLaMGAS {parent} tour {job}'
    copy_cruise(cruise,root)
    write_spacecraft(root/(addon+'.ssc'),object_name,parent,filename,float(cruise['rows'][0,0]),report['start_jd_tdb'],report['end_jd_tdb'])
    for name in ('report.json','preview.json','burns.csv','encounters.csv','trajectory.csv','attempts.json'):
        if (folder/name).is_file():shutil.copy2(folder/name,root/'reports'/name)
    patches=dict(patches=[],profile=options['patch_profile'])
    if options['patch_profile']=='all_moons_low_res':
        visited={str(e.get('moon_id','')) for e in report.get('encounters',[])}
        visited_names={e.get('body') for e in report.get('encounters',[])}
        options['moon_ids']=[m['id'] for m in usable_moons(parent) if m.get('group')=='main' or m['id'] in visited or m['name'] in visited_names]
    moons=[m for m in usable_moons(parent) if m['id'] in options['moon_ids']]
    if options['patch_planet'] or moons:
        sources=(report.get('source') or {}).get('ephemeris_sources')
        if not sources:raise ValueError('The saved tour has no JPL source tables; rerun it with the original cache available')
        events=[report['start_jd_tdb']]+[e['julian_date_tdb'] for e in report.get('encounters',[]) if 'julian_date_tdb' in e]
        patches=make_patches(root,parent,moons,report['start_jd_tdb']-options['padding_days'],report['end_jd_tdb']+options['padding_days'],request['cache'],sources,options,progress,cancel,events,parent_source=cruise['planet_source'],parent_start=report['start_jd_tdb']-2,parent_anchor=(cruise['epoch'],cruise['planet']),encounter_epochs={name:[e['julian_date_tdb'] for e in report.get('encounters',[]) if e['body']==name] for name in [m['name'] for m in moons]})
    # Patch interplanetary encounter planets from the same geometric sources.
    # This avoids displaying a close flyby against Celestia's different planet orbit.
    from collections import defaultdict
    from celestia_playback import event_epochs,spacecraft_samples
    actual_cruise_events,cruise_maneuvers=event_epochs(cruise['folder'],candidate,cruise['report'])
    encounter_epochs=defaultdict(list)
    for e in actual_cruise_events:
        if e.get('body') in BODIES:encounter_epochs[e['body']].append(e['julian_date_tdb'])
    assist_patches=[]
    for body,epochs in encounter_epochs.items():
        if body==parent or (options['cruise_planets'] is not None and body not in options['cruise_planets']):continue
        provenance=(cruise['report'].get('ephemeris_sources') or {}).get(body)
        if not provenance:continue
        progress('Writing the original JPL '+body+' encounter patch...',phase='assist_planet_patch')
        metadata=make_patches(root,body,[],min(epochs)-3,max(epochs)+3,request['cache'],{body:provenance},dict(options,patch_planet=True),progress,cancel,epochs,encounter_epochs={body:epochs})
        assist_patches.extend(metadata['patches'])
    patches['patches'].extend(assist_patches)
    handoff=verify_handoff(cruise,patches,root,parent,allow_unpatched=not options['patch_planet'])
    atomic_json(root/'reports/frame_handoff.json',handoff)
    from celestia_playback import compact_samples,chunk_table,chunk_patch,single_table,prune_payload
    dates,values,cruise_thinning=spacecraft_samples(cruise['rows'],[e['julian_date_tdb'] for e in actual_cruise_events],cruise_maneuvers,cancel)
    cruise_parts=single_table(root,'cruise',dates,values,'Sol')
    dates,values,tour_thinning=spacecraft_samples(rows,[report['start_jd_tdb']]+[e['julian_date_tdb'] for e in report.get('encounters',[])],[b['julian_date_tdb'] for b in report.get('burns',[]) if b.get('julian_date_tdb') is not None],cancel)
    tour_parts=chunk_table(root,'tour',dates,values,'Sol/'+parent,12)
    write_spacecraft(root/(addon+'.ssc'),object_name,parent,filename,float(cruise['rows'][0,0]),report['start_jd_tdb'],report['end_jd_tdb'],cruise_parts,tour_parts)
    for patch in patches['patches']:
        if patch.get('model')=='encounter_osculating_keplerian':continue
        chunk_patch(root,patch,12 if patch['center']=='Sol' else 1)
        patch['source_trajectory_sha256']=patch.pop('trajectory_sha256',None)
        patch['files']=[f for f in patch['files'] if not f.endswith('.xyzv')]+[p['source'] for p in patch['playback_chunks']]
    payload=prune_payload(root)
    encounter_audit=audit_encounters(root,report,tour_parts,patches)
    atomic_json(root/'reports/encounter_audit.json',encounter_audit)
    atomic_json(root/'reports/planet_moon_patches.json',patches)
    playback_report=dict(cruise=cruise_thinning,tour=tour_thinning,cruise_chunks=cruise_parts,tour_chunks=tour_parts,maximum_active_spacecraft_rows=max(p['rows'] for p in cruise_parts+tour_parts),moon_chunk_months=1,spacecraft_chunk_months=12,interplanetary_single_file=True,payload_cleanup=payload,
        note='One thinned interplanetary cruise file; yearly local-tour and monthly moon files. Earth/arrival planets use encounter-local Keplerian patches. Duplicate dense files and redundant diagnostics omitted; saved source studies remain unchanged.')
    atomic_json(root/'reports/playback.json',playback_report)

    manifest=dict(engine_version=APP_VERSION,parent=parent,candidate_id=candidate['id'],job=job,
        celestia_object='Sol/'+parent+'/'+object_name,model=selected,model_selection_reason=reason,
        start_jd_tdb=float(cruise['rows'][0,0]),system_start_jd_tdb=report['start_jd_tdb'],end_jd_tdb=report['end_jd_tdb'],source_hashes=hashes,
        spacecraft_frame='Timeline: Sun-centered cruise, then '+parent+'-centered system tour; Ecliptic J2000; km and km/s; JD TDB',
        complete_mission=True,frame_handoff=handoff,encounter_audit=encounter_audit,playback=playback_report,
        timeline=cruise_parts+tour_parts,
        cruise_trajectory_sha256=digest(root/'data/cruise.xyzv'),
        interplanetary_source_hashes={n:digest(cruise['folder']/n) for n in ('trajectory.xyzv','arrival_state.json','integration_report.json')},
        source_trajectory_sha256=digest(folder/'trajectory.xyzv'),options=options,planet_moon_patches=patches,
        continuation=report.get('continuation'))
    atomic_json(root/'package_manifest.json',manifest)
    for name in ('LICENSE','THIRD_PARTY_NOTICES.md'):
        if (RESOURCE_ROOT/name).is_file():shutil.copy2(RESOURCE_ROOT/name,root/'reports'/name)
    handoff_note=('The written destination Keplerian patch plus local tour position was checked against the cruise endpoint; the recorded capture impulse accounts for the velocity change.' if options['patch_planet'] else 'Destination patch disabled: source JPL cruise/tour continuity was checked, but Celestia uses its installed destination orbit. A visible frame-switch offset is possible; Celestia continuity is unverified.')
    selected_patch_names=', '.join(dict.fromkeys(p['body'] for p in patches['patches'])) or 'none'
    (root/'README.txt').write_text(f'''RoLaMGAS system tour of {parent}
Extract this entire folder into Celestia's extras directory. Select {manifest['celestia_object']}.
Mission: {calendar(manifest['start_jd_tdb'])} through {calendar(report['end_jd_tdb'])}.
One Sun-centered cruise.xyzv covers the entire interplanetary mission, preserving its complete growing orbit trace. Planet-centered tour files use yearly segments and moon patches use monthly segments. Exact endpoint states are shared. Only referenced XYZV files are shipped; full source trajectories and redundant diagnostics remain in the saved study/cache. Ecliptic J2000, km and km/s, JD TDB.
Frame switch and capture: {calendar(report['start_jd_tdb'])}. {handoff_note} See reports/frame_handoff.json. Selected body patches: {selected_patch_names}.
Enabled planet patches are short osculating Keplerian windows spanning two days before/after each encounter, matching JPL position and velocity at the encounter epoch. The original Celestia planetary orbit resumes between/outside those windows. When selected, the destination is patched only around arrival, not during the earlier cruise or the rest of the moon tour. With encounter Keplerian moon patches, each flyby has a state-matched orbit lasting one orbital period, half before and half after; overlapping windows hand over halfway between encounters. Original moon orbits resume outside these windows. Full-tour JPL moon patches remain selectable. Two-body drift away from each encounter is quantified in reports/planet_moon_patches.json.
JPL patches retain the solver's original ephemerides, preserve original rotations, and restore Celestia's original orbital model outside the patch dates. Disable conflicting addons for the same bodies.
The interplanetary cruise is reused from the validated source that produced the saved tour arrival; it is not reintegrated or replaced with a new candidate. A disposal branch stops at its recorded entry/contact endpoint; atmospheric drag, heating and destruction are not modeled.
This is a preliminary patched-conic tour; solar tides, J2, rings and simultaneous perturbations are omitted. See reports/report.json for burns, clearance checks and limitations.
''',encoding='utf-8')
    if cancel():raise InterruptedError('Celestia package stopped')
    archive=output/(addon+'.zip')
    progress('Compressing the Celestia ZIP archive...',phase='zip_archive')
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for path in sorted(root.rglob('*')):
            if cancel():raise InterruptedError('Celestia package stopped')
            if path.is_file():z.write(path,Path(addon)/path.relative_to(root))
    return dict(package_filename=archive.name,addon_name=addon,manifest=manifest,message='Complete Celestia mission ready: interplanetary cruise, capture, system tour and JPL patches.')


def main():
    from system_ops_worker import execute
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--request',required=True)
    execute(parser.parse_args().request,build)


if __name__=='__main__':main()
