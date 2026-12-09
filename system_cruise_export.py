"""Reuse the validated cruise and audit its explicit capture/frame handoff."""
from pathlib import Path
import hashlib,json,shutil
import numpy as np
from scipy.interpolate import CubicHermiteSpline
from ephemeris import DAY


def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def vector(value):
    result=np.asarray(value,dtype=float)
    if result.shape!=(6,) or not np.isfinite(result).all():raise ValueError('Invalid cruise/capture six-state')
    return result


def samples(path):
    data=np.loadtxt(path,ndmin=2)
    if data.shape[1]!=7 or len(data)<2 or not np.isfinite(data).all() or np.any(np.diff(data[:,0])<=0):
        raise ValueError('Invalid saved interplanetary trajectory samples')
    return data


def locate(study,report,candidate,cache):
    """A moved continuation may still refer to an older source-export directory."""
    study=Path(study);source=report.get('source') or {};folders=[]
    def add(value):
        if not value:return
        path=Path(value)
        if not path.is_absolute():path=study/path
        if path not in folders:folders.append(path)
    add(source.get('baseline_folder'));add(study/'source_export')
    # Resolve old absolute AppData paths in a copied computer's data tree.
    from pathlib import PureWindowsPath
    current_runs=next((p for p in study.parents if p.name=='runs'),None)
    if current_runs is not None and source.get('baseline_folder'):
        parts=PureWindowsPath(source['baseline_folder']).parts
        if 'runs' in parts:add(current_runs.joinpath(*parts[parts.index('runs')+1:]))
    if report.get('source_interplanetary_report'):add(Path(report['source_interplanetary_report']).parent)
    # Cache indexes are hints only; identity, hashes and arrival state are checked below.
    index=Path(cache)/'system_arrivals'
    if index.is_dir():
        for file in index.glob('*.json'):
            try:add(json.loads(file.read_text(encoding='utf-8')).get('folder'))
            except (OSError,ValueError,TypeError):continue
    existing=[p for p in folders if (p/'trajectory.xyzv').is_file() and (p/'arrival_state.json').is_file() and (p/'integration_report.json').is_file()]
    for folder in existing:
        upstream=json.loads((folder/'integration_report.json').read_text(encoding='utf-8'))
        if upstream.get('candidate_id')!=candidate['id']:continue
        if upstream.get('source_candidate_sha256')!=digest(study/'source_candidate.json'):continue
        expected=source.get('arrival_state_sha256')
        if expected and digest(folder/'arrival_state.json')!=expected:continue
        return folder,upstream
    raise ValueError('The validated interplanetary cruise for this exact tour is missing or changed. Restore its original source_export folder/cache before exporting the complete mission.')


def prepare(study,report,rows,candidate,cache):
    folder,upstream=locate(study,report,candidate,cache)
    if upstream.get('numerical_validation_passed') is not True:raise ValueError('The source interplanetary cruise did not pass numerical validation')
    arrival=json.loads((folder/'arrival_state.json').read_text(encoding='utf-8'))
    if upstream.get('arrival_state') is not None and upstream['arrival_state']!=arrival:raise ValueError('The saved cruise arrival differs from its validated report')
    parent=report['parent'];epoch=float(arrival['epoch_jd_tdb'])
    from moon_targets import canonical_parent
    if canonical_parent(arrival.get('body'))!=parent or abs(epoch-report['start_jd_tdb'])*DAY>.002:raise ValueError('The cruise arrival does not match this tour planet/date')
    written_tour=samples(Path(study)/'trajectory.xyzv')
    if abs(written_tour[0,0]-rows[0,0])*DAY>.002 or np.linalg.norm(written_tour[0,1:4]-rows[0,1:4])>.001 or np.linalg.norm(written_tour[0,4:]-rows[0,4:])*1000>.001:
        raise ValueError('The written planet-centered XYZV differs from the saved tour start')
    cruise=samples(folder/'trajectory.xyzv')
    if abs(cruise[-1,0]-epoch)*DAY>.002 or abs(cruise[0,0]-upstream['start_jd_tdb'])*DAY>.002:raise ValueError('The saved cruise does not end at the tour capture epoch')
    planet=vector(arrival['planet_state_km_kms']);incoming=vector(arrival['heliocentric_state_km_kms'])
    relative=vector([*arrival['position_km'],*arrival['velocity_kms']])
    if np.linalg.norm(incoming[:3]-planet[:3]-relative[:3])>.001 or np.linalg.norm(incoming[3:]-planet[3:]-relative[3:])*1000>.001:
        raise ValueError('Inconsistent Sun/planet frames in the saved arrival')
    if np.linalg.norm(cruise[-1,1:4]-incoming[:3])>.001 or np.linalg.norm(cruise[-1,4:]-incoming[3:])*1000>.001:
        raise ValueError('The cruise XYZV endpoint differs from its validated incoming state')
    capture=[b for b in report.get('burns',[]) if b.get('kind')=='planet_capture' and abs(b['julian_date_tdb']-epoch)*DAY<.002]
    if len(capture)!=1:raise ValueError('Exactly one recorded capture burn is required at the cruise/tour handoff')
    delta=np.asarray(capture[0]['delta_v_kms'],dtype=float)
    if delta.shape!=(3,) or not np.isfinite(delta).all():raise ValueError('Invalid capture burn vector')
    if abs(np.linalg.norm(delta)*1000-capture[0]['magnitude_mps'])>.001:raise ValueError('The capture burn vector and reported magnitude disagree')
    pos=float(np.linalg.norm(rows[0,1:4]-relative[:3]));vel=float(np.linalg.norm(rows[0,4:]-relative[3:]-delta)*1000)
    if pos>.001 or vel>.001:raise ValueError('The interplanetary cruise and moon tour do not join through the recorded capture burn')
    sources=next((v for k,v in (upstream.get('ephemeris_sources') or {}).items() if canonical_parent(k)==parent),None)
    if not sources:raise ValueError('The validated cruise has no JPL destination-planet provenance for a continuous frame switch')
    return dict(folder=folder,report=upstream,arrival=arrival,rows=cruise,planet_source=sources,
        epoch=epoch,planet=planet,incoming=incoming,captured=written_tour[0,1:].copy(),capture_delta_v=delta,
        position_residual_km=pos,unaccounted_velocity_mps=vel)


def copy_cruise(cruise,root):
    folder=cruise['folder'];root=Path(root);shutil.copy2(folder/'trajectory.xyzv',root/'data/cruise.xyzv')
    reports=root/'reports/interplanetary';reports.mkdir(parents=True,exist_ok=True)
    for name in ('integration_report.json','arrival_state.json','arrival_state.csv','trajectory.csv','burns.csv','encounters.csv',
                 'mission_events.csv','finite_targeting.json','electric_report.json','electric_report.html',
                 'propulsion_timeline.csv','thrust_schedule.csv','thrust_history.csv'):
        if (folder/name).is_file():shutil.copy2(folder/name,reports/name)


def write_spacecraft(file,object_name,parent,mesh,start,capture,end,cruise_parts=None,tour_parts=None):
    if cruise_parts is not None:
        from celestia_playback import phases
        phase_text=phases(cruise_parts)+"\n"+phases(tour_parts,beginning=False)
        file.write_text(f'"{object_name}" "Sol/{parent}"\n{{\n Class "spacecraft"\n Mesh "{mesh}"\n NormalizeMesh true\n Radius 0.005\n Albedo 0.7\n Timeline [\n'+phase_text+'\n ]\n}\n',encoding='utf-8');return
    file.write_text(f'''"{object_name}" "Sol/{parent}"
{{
 Class "spacecraft"
 Mesh "{mesh}"
 NormalizeMesh true
 Radius 0.005
 Albedo 0.7
 Timeline [
  {{
   Beginning {start:.12f}
   Ending {capture:.12f}
   OrbitFrame {{ EclipticJ2000 {{ Center "Sol" }} }}
   SampledTrajectory {{ Source "cruise.xyzv" DoublePrecision true Interpolation "Cubic" }}
   FixedRotation {{ }}
  }}
  {{
   Ending {end:.12f}
   OrbitFrame {{ EclipticJ2000 {{ Center "Sol/{parent}" }} }}
   SampledTrajectory {{ Source "trajectory.xyzv" DoublePrecision true Interpolation "Cubic" }}
   FixedRotation {{ }}
  }}
 ]
}}
''',encoding='utf-8')


def verify_handoff(cruise,patches,root,parent,*,allow_unpatched=False):
    patch=next((p for p in patches.get('patches',[]) if p['body']==parent),None)
    if patch is None:
        if not allow_unpatched:raise ValueError('The complete mission requires a JPL destination planet patch')
        # Audit the saved source vectors without claiming to know the orbit in
        # the user's Celestia installation. No replacement position is invented.
        post=cruise['planet']+cruise['captured'];incoming=cruise['rows'][-1,1:]
        pos=float(np.linalg.norm(post[:3]-incoming[:3]));velocity=float(np.linalg.norm(post[3:]-incoming[3:]-cruise['capture_delta_v'])*1000)
        if pos>.001 or velocity>.001:raise ValueError('Saved source cruise/tour states would jump')
        return dict(passed=None,source_continuity_passed=True,celestia_frame_verified=False,
            epoch_jd_tdb=cruise['epoch'],source_position_jump_km=pos,source_unaccounted_velocity_jump_mps=velocity,
            capture_burn_mps=float(np.linalg.norm(cruise['capture_delta_v'])*1000),
            exact_planet_sample_retained=False,planet_patch_model='installed_celestia_orbit_unverified',
            note='Destination patch disabled by user. Source JPL vectors join, but the installed Celestia orbit was not checked. A visible position jump at the frame switch is possible.')
    epoch=cruise['epoch']
    from celestia_kepler_patch import patch_state
    planet=patch_state(patch,root,epoch);post=planet+cruise['captured'];incoming=cruise['rows'][-1,1:]
    pos=float(np.linalg.norm(post[:3]-incoming[:3]));velocity=float(np.linalg.norm(post[3:]-incoming[3:]-cruise['capture_delta_v'])*1000)
    if pos>.001 or velocity>.001:raise ValueError('Celestia frame handoff would jump: the written JPL patch does not join the saved cruise/tour')
    return dict(passed=True,source_continuity_passed=True,celestia_frame_verified=True,epoch_jd_tdb=epoch,position_jump_km=pos,unaccounted_velocity_jump_mps=velocity,
        capture_burn_mps=float(np.linalg.norm(cruise['capture_delta_v'])*1000),
        exact_planet_sample_retained=True,planet_patch_model=patch.get('model','sampled_xyzv'),
        note='Compared the written Sun-centered cruise endpoint to the written encounter planet orbit plus the first planet-centered tour state. Only the recorded capture impulse changes velocity; no position reset or trajectory reintegration.')
