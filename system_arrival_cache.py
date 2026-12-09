"""Reuse validated incoming arrivals independently of capture/tour options."""
from pathlib import Path
import hashlib,json,math
import numpy as np
from ephemeris import atomic_json,BODIES


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def config_value(path):
    value=json.loads(Path(path).read_text(encoding='utf-8'))
    # Cache location and an already derived display estimate do not alter an arc.
    return {k:v for k,v in value.items() if k not in ('cache','_system_ops_finite_arrival')}


def signature(request,parent,altitude):
    value=dict(model='system-incoming-finite-patch-v1',candidate_sha256=sha(request['candidate_file']),
        config=config_value(request['config_file']),parent=parent,altitude_km=float(altitude),
        arrival_inclination_deg=None,refine_patches=True,patch_epoch_shift_days=2.,post_flyby_months=0.)
    if request.get('_arrival_plane_target'):
        from arrival_geometry import validate_plane_target
        value['arrival_plane_target']=validate_plane_target(request['_arrival_plane_target'])
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def validate(folder,request,parent,altitude):
    folder=Path(folder)
    report=json.loads((folder/'integration_report.json').read_text(encoding='utf-8'))
    state=json.loads((folder/'arrival_state.json').read_text(encoding='utf-8'))
    q=json.loads(Path(request['candidate_file']).read_text(encoding='utf-8'))
    if not report.get('numerical_validation_passed') or report.get('source_candidate_sha256')!=sha(request['candidate_file']):raise ValueError('Cached arrival belongs to a different or unvalidated candidate')
    from moon_targets import canonical_parent
    if report.get('candidate_id')!=q['id'] or canonical_parent(state.get('body'))!=parent:raise ValueError('Cached arrival body/identity mismatch')
    y=np.r_[state['position_km'],state['velocity_kms']]
    if y.shape!=(6,) or not np.isfinite(y).all() or not math.isfinite(state['epoch_jd_tdb']):raise ValueError('Invalid cached incoming state')
    if abs(np.linalg.norm(y[:3])-BODIES[parent][2]-altitude)>.001:raise ValueError('Cached arrival altitude differs')
    from arrival_geometry import validate_plane_target
    if validate_plane_target(report.get('arrival_plane_target_option'))!=validate_plane_target(request.get('_arrival_plane_target')):raise ValueError('Cached export uses a different arrival B-plane target')
    if report.get('arrival_inclination_option_deg') is not None or report.get('post_flyby_months',0)!=0:raise ValueError('Cached export uses different arrival/extension options')
    if report.get('refine_patches_option',True) is not True or report.get('patch_epoch_shift_days_option',2.)!=2.:raise ValueError('Cached export uses different finite-patch settings')
    if state.get('capture_assessment',{}).get('capture_applied'):raise ValueError('Cached state already contains capture')
    recorded=report.get('arrival_state')
    if recorded is not None and recorded!=state:raise ValueError('Cached incoming state differs from its validated report')
    if not (folder/'trajectory.xyzv').is_file():raise ValueError('Cached arrival trajectory is missing')
    return dict(state,body=parent)


def remember(folder,request,parent,altitude):
    folder=Path(folder).resolve();state=validate(folder,request,parent,altitude)
    key=signature(request,parent,altitude)
    source_index=Path(request['cache'])/'system_arrivals'/'sources'/(hashlib.sha256(str(folder).encode()).hexdigest()+'.json')
    if source_index.is_file():
        previous=json.loads(source_index.read_text(encoding='utf-8'))
        if previous.get('key')!=key:raise ValueError('Saved arrival was built from different export settings')
    record=dict(key=key,folder=str(folder),files={n:sha(folder/n) for n in ('arrival_state.json','integration_report.json','trajectory.xyzv')})
    atomic_json(Path(request['cache'])/'system_arrivals'/(key+'.json'),record)
    atomic_json(source_index,record)
    return folder,state


def find(request,parent,altitude):
    key=signature(request,parent,altitude);index=Path(request['cache'])/'system_arrivals'/(key+'.json')
    try:
        record=json.loads(index.read_text(encoding='utf-8'));folder=Path(record['folder'])
        if record['key']!=key or any(sha(folder/n)!=record['files'][n] for n in ('arrival_state.json','integration_report.json','trajectory.xyzv')):raise ValueError('Cached arrival changed')
        return folder,validate(folder,request,parent,altitude)
    except (OSError,ValueError,KeyError,TypeError):pass
    # Adopt existing studies on first use; no reintegration or copying of large
    # cruise files is needed. Cross-run reuse requires the exact source/config.
    q=json.loads(Path(request['candidate_file']).read_text(encoding='utf-8'));identifier=q['id']
    if len(identifier)!=12 or any(c not in 'abcdef0123456789' for c in identifier):return None
    runs=Path(request['cache']).parent/'runs'
    reports=sorted(runs.glob(f'*/system_ops/{identifier}/*/source_export/integration_report.json'),key=lambda p:p.stat().st_mtime,reverse=True)
    wanted=config_value(request['config_file'])
    for path in reports:
        try:
            if config_value(path.parent.parent/'source_config.json')!=wanted:continue
            return remember(path.parent,request,parent,altitude)
        except (OSError,ValueError,KeyError,TypeError):continue
    return None
