"""Finite-thrust sharing stays distinct from Lambert coasts and chemical seeds."""
from pathlib import Path
from datetime import datetime,timezone
import base64,copy,gzip,hashlib,json,threading,time
import numpy as np
from ephemeris import atomic_json
from app_paths import APP_VERSION
from system_mission_transfer import ELECTRIC,sanitized,digest
_lock=threading.Lock();_active=set()

def record(q,config,route):
    from community import body_ids
    from electric_bridge import source_folder,read
    if q.get('propulsion_mode')!='electric' or not q.get('numerically_replayed') or not 5<=q.get('launch_c3_km2_s2',0)<=250:return None
    case=source_folder(q);report=read(case/'electric_report.json',{});plan=read(case/'plan.json',{})
    if not report.get('feasible'):return None
    ids=body_ids(config,route)
    if not all(ids):return None
    from trajectory_policy import public_small_body_reason,public_energy_reason
    if public_small_body_reason(dict(body_ids=ids,dates_jd_tdb=q['dates_jd_tdb'],metrics=dict(launch_c3_km2_s2=q['launch_c3_km2_s2']))) or public_energy_reason(dict(bodies=q['bodies'],c3=q['launch_c3_km2_s2'])):return None
    data=np.loadtxt(case/'trajectory.xyzv',ndmin=2)
    if data.shape[1]!=7 or len(data)<2 or not np.isfinite(data).all() or np.any(np.diff(data[:,0])<=0):raise ValueError('Invalid electric science states')
    indices=set(np.linspace(0,len(data)-1,min(600,len(data)),dtype=int).tolist())
    for t in q['dates_jd_tdb']:indices.add(int(np.argmin(abs(data[:,0]-t))))
    preview=data[sorted(indices)].tolist()
    history=[dict(start_jd_tdb=float(t['start_jd_tdb']),end_jd_tdb=float(t['end_jd_tdb']),engine_state=t['engine_state']) for t in report.get('propulsion_timeline',[])]
    if len(history)>600:raise ValueError('Electric timeline exceeds public limit')
    signature=digest((case/'trajectory.xyzv').read_bytes())
    key=dict(sequence=q['sequence'],body_ids=ids,dates_jd_tdb=q['dates_jd_tdb'],branches=[],dsm_controls=[],propulsion_mode='electric',electric_signature=signature)
    return dict(**key,id=digest(json.dumps(key,sort_keys=True,separators=(',',':'),allow_nan=False).encode()),schema_version=1,engine_version=APP_VERSION,
        classification='pass' if q['status'].startswith('passes') else 'yellow',solved_at=datetime.fromtimestamp(q.get('discovered_unix',time.time()),timezone.utc).isoformat(),
        metrics=dict(launch_c3_km2_s2=q['launch_c3_km2_s2'],total_dsm_kms=0.,arrival_vinf_kms=q['arrival_vinf_kms'],duration_years=q['duration_years'],max_vinf_mismatch_mps=0.),segments=[],
        electric=dict(initial_mass_kg=report['initial_mass_kg'],propellant_kg=report['propellant_kg'],delta_v_kms=report['integrated_thrust_delta_v_kms'],states=preview,timeline=history))

def document(q):
    from electric_bridge import source_folder
    case=source_folder(q);files={}
    import re
    for p in case.iterdir():
        if p.name not in ELECTRIC and not re.fullmatch(r'leg_\d{2}_controls.json',p.name):continue
        data=p.read_bytes()
        if p.suffix=='.json':data=json.dumps(sanitized(json.loads(data)),separators=(',',':'),allow_nan=False).encode()
        files['electric/'+p.name]=dict(data=base64.b64encode(data).decode(),sha256=digest(data))
    payload=dict(candidate=q['id'],job=q['electric_source']['job'],files=files)
    raw=json.dumps(payload,separators=(',',':'),allow_nan=False).encode()
    if len(raw)>120_000_000:raise ValueError('Electric mission exceeds transfer limit')
    packed=gzip.compress(raw,mtime=0)
    return dict(format='rolamgas-electric-mission',version=1,encoding='gzip+base64',sha256=digest(packed),payload=base64.b64encode(packed).decode())

def install(document,runs,cache):
    from system_mission_transfer import unpack,read
    from electric_bridge import candidate,common_request
    import tempfile,shutil
    payload,files=unpack(document);run='electric_import_'+document['sha256'][:20];runs=Path(runs);root=runs/run;job=payload['job'];identifier=payload['candidate']
    if root.exists():return dict(run=run,candidate=identifier)
    with tempfile.TemporaryDirectory(prefix='electric-import-') as temp:
        staging=Path(temp)/'run';case=staging/'electric'/job/'candidates'/identifier;case.mkdir(parents=True)
        for name,data in files.items():
            if not name.startswith('electric/'):raise ValueError('Unexpected electric mission member')
            (case/Path(name).name).write_bytes(data)
        q=candidate(case,run,job,identifier)
        options=read(case/'options.json');options['cache']=str(cache);atomic_json(case/'options.json',options)
        request=dict(mode='search',options=options,search=dict(target=q['bodies'][-1]),started_unix=time.time())
        atomic_json(staging/'electric'/job/'request.json',request);atomic_json(staging/'candidates'/(identifier+'.json'),q)
        atomic_json(staging/'request.json',common_request(run,job,request));atomic_json(staging/'gui_status.json',dict(state='finished',message='Imported validated electric mission; no optimization started',elapsed_seconds=0))
        atomic_json(staging/'live.json',dict(revision=time.time(),candidates=[q],distinct_accepted=1,raw_accepted=1))
        atomic_json(staging/'electric'/job/'candidates.json',[dict(id=identifier)]);atomic_json(staging/'electric'/job/'status.json',dict(state='finished',message='Imported electric mission'))
        runs.mkdir(parents=True,exist_ok=True);shutil.copytree(staging,root)
    return dict(run=run,candidate=identifier)

def share_completed(root,candidates):
    """One background queue per completed job; persistent acknowledgments and near-duplicate filter."""
    from community import settings
    root=Path(root);pref=settings()
    if not pref['share_candidates'] or not pref['endpoint']:return
    fingerprint=digest(json.dumps(sorted(q['id'] for q in candidates)).encode())
    try:
        previous=json.loads((root/'electric_community_upload.json').read_text(encoding='utf-8'))
        if previous.get('endpoint')==pref['endpoint'] and (previous.get('retry_after',0)>time.time() or previous.get('fingerprint')==fingerprint and not previous.get('errors')):return
    except (OSError,ValueError):pass
    key=(str(root),pref['endpoint'])
    with _lock:
        if key in _active:return
        _active.add(key)
    def work():
        try:
            from community import exchange,SharedRouteIndex,share_summary
            from mission_sharing import publish
            path=root/'electric_community_upload.json'
            try:saved=json.loads(path.read_text(encoding='utf-8'))
            except (OSError,ValueError):saved={}
            if saved.get('endpoint')!=pref['endpoint']:saved={}
            sent=SharedRouteIndex()
            for r in saved.get('records',[]):sent.add(r)
            history=list(saved.get('records',[]));errors=[]
            config=json.loads((root/'request.json').read_text(encoding='utf-8'))
            for q in sorted(candidates,key=lambda q:(q.get('electric_warnings')!=[],q['launch_c3_km2_s2'])):
                if not settings()['share_candidates']:break
                try:
                    route=dict(id=q['sequence'],bodies=q['bodies'],dsm_legs=[]);r=record(q,config,route)
                    if r is None or list(sent.matches(r)):continue
                    publish(r,document(q),kind='electric',label='')
                    sent.add(r);history.append(share_summary(r));atomic_json(path,dict(endpoint=pref['endpoint'],records=history,errors=errors))
                except Exception as e:errors.append(dict(candidate=q['id'],error=str(e)))
            atomic_json(path,dict(endpoint=pref['endpoint'],records=history,errors=errors,fingerprint=fingerprint,retry_after=time.time()+600 if errors else 0))
        finally:
            with _lock:_active.discard(key)
    threading.Thread(target=work,daemon=True).start()
