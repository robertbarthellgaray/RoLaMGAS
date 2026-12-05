"""Build a self-contained Celestia addon folder and ZIP using user spacecraft meshes."""
from pathlib import Path
import csv
import hashlib
import json
import re
import shutil
import struct
import zipfile
import numpy as np
from ephemeris import AU,atomic_json

HERE=Path(__file__).resolve().parent
MODELS={'Panels':'LowPolySatPanels.3ds','RTG':'LowPolySatRTG.3ds'}
DWARF_NAMES=('ceres','pluto','eris','haumea','makemake')


def choose_model(candidate,config,maximum_distance_au,override='auto'):
    if override not in ('auto','Panels','RTG'):
        raise ValueError('Choose auto, Panels or RTG')
    if override!='auto':
        return override,'Selected manually in the package exporter.'
    obj=config.get('target_object') or {}
    label=str(obj.get('name') or config.get('target') or candidate['bodies'][-1]).casefold()
    if any(re.search(r'\b'+name+r'\b',label) for name in DWARF_NAMES):
        return 'RTG','Dwarf-planet destination; RTG selected by your packaging rule.'
    if any(b in ('Saturn','Uranus','Neptune') for b in candidate['bodies']):
        return 'RTG','The mission visits a planet beyond Jupiter.'
    if not obj and candidate['bodies'][-1] in ('Mercury','Venus','Earth','Mars','Jupiter'):
        return 'Panels','Planetary mission at Jupiter or closer.'
    if float(obj.get('semimajor_axis_au') or 0)>6 or maximum_distance_au>6:
        return 'RTG','The object orbit or integrated trajectory extends into the outer Solar System.'
    return 'Panels','The integrated small-body mission stays in the inner/Jupiter region.'


def texture_references(path):
    data=path.read_bytes()
    if len(data)<6 or struct.unpack_from('<H',data)[0]!=0x4d4d:
        raise ValueError('Expected a valid 3DS mesh: '+path.name)
    references=[]
    containers={0x4d4d,0x3d3d,0xafff,0xa200,0xa210,0xa220,0xa230,0xa240,0xa250,0xa252,0xa33a}
    def walk(start,end):
        cursor=start
        while cursor+6<=end:
            kind,size=struct.unpack_from('<HI',data,cursor)
            if size<6 or cursor+size>end:
                break
            if kind==0xa300:
                references.append(data[cursor+6:cursor+size].split(b'\0',1)[0].decode('latin1'))
            elif kind in containers:
                walk(cursor+6,cursor+size)
            cursor+=size
    walk(0,len(data))
    return list(dict.fromkeys(references))


def export_report(output,moon_branch=None):
    """Validate the actual branch, without claiming a full-system impact audit."""
    output=Path(output)
    if moon_branch is None:
        report=json.loads((output/'integration_report.json').read_text(encoding='utf-8'))
        if not report.get('numerical_validation_passed'):raise ValueError('The integrated trajectory did not pass its numerical check. Inspect the report first.')
        if not report.get('no_sample_bracketed_planet_or_sun_impacts'):raise ValueError('The integrated clearance screen found a planet/Sun impact. Inspect the report before packaging.')
        return report
    report=json.loads((output/'moon_report.json').read_text(encoding='utf-8'))
    baseline=json.loads((output/'source_export/integration_report.json').read_text(encoding='utf-8'))
    if not report.get('numerical_validation_passed') or not report.get('independent_sun_and_parent_moon_propagation_passed'):
        raise ValueError('The selected moon branch has not passed independent propagation')
    if not baseline.get('no_sample_bracketed_planet_or_sun_impacts') or report.get('minimum_sampled_parent_altitude_km',-1)<=0:
        raise ValueError('The moon branch has a failed source/parent clearance screen')
    # A deliberate impact endpoint is allowed. Other modes must stay above the
    # modeled mean-radius surface; the numerical solve permits metre errors.
    if report['target_mode']!='impact' and report['achieved_altitude_km']<=0:raise ValueError('Moon branch endpoint is below the surface')
    with (output/'burns.csv').open(newline='',encoding='utf-8') as stream:
        patch_burns=sum(float(r['magnitude_kms']) for r in csv.DictReader(stream) if r['kind']=='finite_patch_junction')
    return dict(report,export_kind='moon',moon_branch=moon_branch,patch_join_delta_v_kms=patch_burns,
        clearance_note='Source interplanetary clearance screen retained; new leg checks the parent and targeted moon. Other moons, rings, atmosphere and surface topography are not modeled. Intentional impact is allowed only at the selected moon endpoint.')


def build_package(output,candidate,config,override='auto',patch_dwarf_planet=False,dwarf_catalog_path=None,moon_branch=None,patch_planet=False,patch_moon=False,patch_days=None,patch_step_days=None):
    if moon_branch is not None and not re.fullmatch(r'[a-f0-9]{12}',str(moon_branch)):raise ValueError('Invalid moon branch ID')
    if not isinstance(patch_dwarf_planet,bool):raise ValueError('Patch small body must be a boolean')
    output=Path(output)
    if not isinstance(patch_planet,bool) or not isinstance(patch_moon,bool):raise ValueError('JPL patch options must be boolean')
    report=export_report(output,moon_branch)
    maximum=0.
    with (output/'trajectory.csv').open(newline='',encoding='utf-8') as stream:
        for row in csv.DictReader(stream):
            maximum=max(maximum,(sum(float(row[k])**2 for k in ('x_km','y_km','z_km')))**.5/AU)
    selected,reason=choose_model(candidate,config,maximum,override)
    filename=MODELS[selected]
    source=next((p for p in (HERE.parent/filename,HERE/'model_assets'/filename) if p.is_file()),None)
    if source is None:
        raise ValueError(f'Model missing: put {filename} in mission_designer or explorer/model_assets')
    references=texture_references(source)
    identifier=candidate['id']
    if not re.fullmatch(r'[a-f0-9]{12}',identifier):
        raise ValueError('Invalid candidate ID')
    addon_name=f'Trajectory_{identifier}_{selected}'+('_Moon_'+moon_branch if moon_branch else '')+('_JPL' if patch_dwarf_planet or patch_planet or patch_moon else '')
    root=output/'celestia_package'/addon_name
    for sub in ('data','models','reports'):
        (root/sub).mkdir(parents=True,exist_ok=True)
    old_manifest=root/'package_manifest.json'
    if old_manifest.is_file():
        old=json.loads(old_manifest.read_text(encoding='utf-8'));previous=old.get('small_body_patch') or old.get('dwarf_planet_patch') or {}
        for name in previous.get('files',[]):
            stale=(root/name).resolve()
            if not stale.is_relative_to(root.resolve()):raise ValueError('Invalid previous patch artifact path')
            if stale.is_file():stale.unlink()
        for part in (old.get('playback') or {}).get('chunks',[]):
            stale=(root/part['source']).resolve()
            if not stale.is_relative_to(root.resolve()):raise ValueError('Invalid previous playback path')
            stale.unlink(missing_ok=True)
        for item in (old.get('planet_moon_patches') or {}).get('patches',[]):
            for name in item['files']+[p['source'] for p in item.get('playback_chunks',[])]:
                stale=(root/name).resolve()
                if not stale.is_relative_to(root.resolve()):raise ValueError('Invalid previous patch artifact path')
                if stale.is_file():stale.unlink()
        (root/'reports/planet_moon_patches.json').unlink(missing_ok=True)
    trajectory_name='trajectory_'+identifier+'.xyzv'
    shutil.copy2(output/'trajectory.xyzv',root/'data'/trajectory_name)
    shutil.copy2(source,root/'models'/filename)
    for reference in references:
        basename=Path(reference.replace('\\','/')).name
        if not basename or basename!=reference:
            raise ValueError('Use a relative texture filename in the model before packaging: '+reference)
        choices=[source.parent/basename,source.parent/'textures'/'medres'/basename,source.parent/'textures'/basename]
        texture=next((p for p in choices if p.is_file()),None)
        if texture is None:
            raise ValueError('Referenced texture not found: '+reference)
        destination=root/'textures'/'medres'/basename
        destination.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(texture,destination)
    object_name=f'Trajectory {identifier} {selected}'+(' '+report['moon_body']+' '+moon_branch[:6] if moon_branch else '')
    ssc=f'''"{object_name}" "Sol"
{{
    Class "spacecraft"
    Mesh "{filename}"
    NormalizeMesh true
    Radius 0.005
    Albedo 0.7
    Beginning {report['start_jd_tdb']:.12f}
    Ending {report['end_jd_tdb']:.12f}
    OrbitFrame {{ EclipticJ2000 {{ Center "Sol" }} }}
    FixedRotation {{ }}
    SampledTrajectory {{ Source "{trajectory_name}" DoublePrecision true Interpolation "Cubic" }}
}}
'''
    (root/(addon_name+'.ssc')).write_text(ssc,encoding='utf-8')

    from celestia_playback import event_epochs,spacecraft_samples,chunk_table,phases,chunk_patch,single_table,prune_payload
    actual_events,maneuvers=event_epochs(output,candidate,report)
    data=np.loadtxt(output/'trajectory.xyzv',ndmin=2)
    dates,states,compression=spacecraft_samples(data,[e['julian_date_tdb'] for e in actual_events],maneuvers)
    chunks=single_table(root,'spacecraft',dates,states,'Sol')
    ssc=f'"{object_name}" "Sol"\n{{\n Class "spacecraft"\n Mesh "{filename}"\n NormalizeMesh true\n Radius 0.005\n Albedo 0.7\n Timeline [\n'+phases(chunks)+'\n ]\n}\n'
    (root/(addon_name+'.ssc')).write_text(ssc,encoding='utf-8')
    playback=dict(compression=compression,chunks=chunks,maximum_active_rows=max(c['rows'] for c in chunks),
        note='Sparse cubic playback; exact source encounter rows and maneuver brackets retained. A single file preserves the full interplanetary trace. Dense source trajectory stays in the saved study.')
    atomic_json(root/'reports/playback.json',playback)

    for name in ('integration_report.json','moon_report.json','burns.csv','encounters.csv','planet_clearances.csv','trajectory.csv','arrival_state.json','arrival_state.csv','attempts.json','electric_report.json','electric_report.html','propulsion_timeline.csv','mission_events.csv','thrust_schedule.csv','thrust_history.csv'):
        if (output/name).is_file():shutil.copy2(output/name,root/'reports'/name)
    if moon_branch:
        shutil.copytree(output/'source_export',root/'reports/source_export',dirs_exist_ok=True)
        atomic_json(root/'reports/export_report.json',report)
    patch=None
    from ephemeris import BODIES
    patch_small=patch_dwarf_planet or (patch_planet and not moon_branch and config.get('target') not in BODIES)
    if patch_small:
        from dwarf_planet_patch import create_patch
        patch=create_patch(root,candidate,config,report,dwarf_catalog_path,patch_days,patch_step_days)
    planet_moon_patches=None
    if (patch_planet and not patch_small) or patch_moon:
        from planet_moon_patch import create_patches
        planet_moon_patches=create_patches(root,config,report,patch_planet,patch_moon,patch_days,patch_step_days)
    if planet_moon_patches:
        for item in planet_moon_patches['patches']:
            chunk_patch(root,item,12 if item['center']=='Sol' else 1)
            item['source_trajectory_sha256']=item.pop('trajectory_sha256',None)
            item['files']=[f for f in item['files'] if not f.endswith('.xyzv')]+[p['source'] for p in item['playback_chunks']]
        atomic_json(root/'reports/planet_moon_patches.json',planet_moon_patches)
    from app_paths import APP_VERSION
    manifest=dict(engine_version=APP_VERSION,playback=playback,candidate_id=identifier,model=selected,model_filename=filename,model_selection_reason=reason,
                  source_model_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                  trajectory_sha256=hashlib.sha256((output/'trajectory.xyzv').read_bytes()).hexdigest(),
                  maximum_heliocentric_distance_au=maximum,celestia_object='Sol/'+object_name,
                  normalized_model_radius_km=.005,start_jd_tdb=report['start_jd_tdb'],end_jd_tdb=report['end_jd_tdb'],
                  additional_patch_burns_kms=report['patch_join_delta_v_kms'],
                  post_flyby_months=report.get('post_flyby_months',0.),
                  powered_flybys_active=report.get('powered_flybys_active',False),
                  candidate_powered_flyby_delta_v_kms=report.get('candidate_powered_flyby_delta_v_kms',0.),
                  source_candidate_status=report.get('source_candidate_status',candidate.get('status')),
                  candidate_passes_requested_limits=report.get('candidate_passes_requested_limits'),
                  requirement_violations=report.get('requirement_violations',[]),
                  passes_original_onboard_budget=report['passes_original_onboard_budget'],
                  small_body_patch=patch,dwarf_planet_patch=patch,planet_moon_patches=planet_moon_patches,
                  export_kind='moon' if moon_branch else 'planet',moon_branch=moon_branch,
                  moon_target=report.get('moon_body'),moon_target_mode=report.get('target_mode'),
                  moon_targeting_delta_v_kms=report.get('added_correction_delta_v_kms'),
                  clearance_note=report.get('clearance_note'))
    manifest['payload_cleanup']=prune_payload(root)
    atomic_json(root/'package_manifest.json',manifest)
    (root/'README.txt').write_text(
        f'CELESTIA TRAJECTORY PACKAGE\n\nExtract the ZIP and copy this entire {addon_name} folder into Celestia/extras.\n'
        f'In Celestia select: {object_name}\nFull object path: Sol/{object_name}\n'
        f'Mission interval (JD TDB): {report["start_jd_tdb"]} to {report["end_jd_tdb"]}\n'
        f'Included model: {filename}\nSelection: {reason}\n'
        'The mesh is normalized to a 5 m reference radius; edit Radius in the SSC to change the displayed scale.\n'
        'Playback uses one Sun-centered cubic XYZV file: sparse between encounters, precise near flybys. Dense source files remain in the saved study.\nThe frame is Ecliptic J2000, JD TDB, km and km/s.\n\n'
        f'Additional finite-patch junction burns: {report["patch_join_delta_v_kms"]:.6f} km/s.\n'
        f'Source candidate status: {candidate.get("status","unknown")}.\n'
        f'Requested-limit violations: {"; ".join(report.get("requirement_violations",[])) or "See integration report and source search."}\n'
        'Numerical conic validation is not an optimized fuel budget or continuous n-body validation.\n'
        'See reports/ and reports/burns.csv for all maneuvers and limitations.\n'+
        (f'\nSELECTED MOON BRANCH {moon_branch}: {report["moon_body"]} {report["target_mode"]}.\n'
         f'Added moon-targeting cruise burn: {report["added_correction_delta_v_kms"]*1000:.3f} m/s.\n'
         +report['clearance_note']+'\n' if moon_branch else '')+
        ('\nJPL PLANET/MOON OVERRIDES\n'+planet_moon_patches['limitations']+'\n'+
         '\n'.join(f'{p["celestia_object"]}: {p["start_date"]} through {p["end_date"]}' for p in planet_moon_patches['patches'])+'\n' if planet_moon_patches else '')+
        (f'\nOPTIONAL JPL SMALL-BODY PATCH\n{patch["celestia_object"]}: {patch["start_date"]} through {patch["end_date"]}.\n'
         +patch['limitations']+'\nOriginal orbit-field source license: '+patch['source_license']+'. See patch provenance for attribution.\n'
         f'Remove {patch["files"][0]} to disable this override. See {patch["report_file"]}.\n' if patch else ''),encoding='utf-8')
    zip_name=addon_name+'.zip'
    temporary=output/(zip_name+'.tmp')
    with zipfile.ZipFile(temporary,'w',compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(root.rglob('*')):
            if path.is_file():archive.write(path,path.relative_to(root.parent))
    temporary.replace(output/zip_name)
    result=dict(state='finished',filename=zip_name,folder=str(root.parent),addon_folder=str(root),**manifest)
    atomic_json(output/('package_'+selected+'.json'),result)
    return result
