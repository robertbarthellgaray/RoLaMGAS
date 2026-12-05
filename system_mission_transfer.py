"""Portable, explicitly shared science-only missions. Never executes imported code."""
from pathlib import Path,PurePosixPath
import base64,gzip,hashlib,io,json,math,re,shutil,tempfile,time,zipfile
import numpy as np
from ephemeris import atomic_json

FORMAT='rolamgas-system-mission';MAX_RAW=256_000_000;MAX_GZIP=80_000_000
STUDY={'source_candidate.json','source_config.json','report.json','preview.json','trajectory.csv','trajectory.xyzv','burns.csv','encounters.csv'}
CRUISE={'trajectory.xyzv','trajectory.csv','integration_report.json','arrival_state.json','burns.csv','encounters.csv','finite_targeting.json'}
ELECTRIC={'plan.json','options.json','electric_report.json','trajectory.xyzv','trajectory.csv','mission_events.json','mission_events.csv','propulsion_timeline.csv','thrust_schedule.csv'}
def read(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def digest(b):return hashlib.sha256(b).hexdigest()
def source_tables(value):
    if isinstance(value,list):return [r for item in value for r in source_tables(item)]
    if not isinstance(value,dict):return []
    if 'raw_file' in value:return [value]
    return [r for child in value.values() if isinstance(child,(dict,list)) for r in source_tables(child)]
def safe_name(name):
    p=PurePosixPath(name)
    if not isinstance(name,str) or p.is_absolute() or '..' in p.parts or '\\' in name or ':' in name or len(p.parts)<2:raise ValueError('Invalid mission member path')
    group=p.parts[0];leaf=p.name
    valid=(group=='study' and len(p.parts)==2 and leaf in STUDY or group=='cruise' and len(p.parts)==2 and leaf in CRUISE or group=='electric' and len(p.parts)==2 and (leaf in ELECTRIC or re.fullmatch(r'leg_\d{2}_controls.json',leaf)) or group=='cache' and leaf.endswith('.npz') and all(re.fullmatch(r'[A-Za-z0-9_.-]+',v) for v in p.parts))
    if not valid:raise ValueError('Unsupported mission member: '+name)
    return p
def sanitized(value,key=''):
    if isinstance(value,dict):return {k:sanitized(v,k) for k,v in value.items() if k not in ('username','hostname','device_id','email','token','endpoint')}
    if isinstance(value,list):return [sanitized(v,key) for v in value]
    if isinstance(value,str) and (re.match(r'^[A-Za-z]:[\\/]',value) or value.startswith(('\\\\','/Users/','/home/'))):return Path(value).name if key=='raw_file' else '<local>'
    return value
def build(study,cache,public=False):
    from system_ops_continuation import read_parent
    from system_cruise_export import prepare
    study=Path(study);cache=Path(cache);q=read(study/'source_candidate.json');report,rows,_=read_parent(study,q['id'])
    cruise=prepare(study,report,rows,q,cache);folder=Path(cruise['folder']) if 'folder' in cruise else None
    if folder is None:
        from system_cruise_export import locate
        folder,_=locate(study,report,q,cache)
    files={}
    def add(path,name):
        if not path.is_file():return
        safe_name(name);data=path.read_bytes()
        if public and path.suffix=='.json':data=json.dumps(sanitized(json.loads(data)),separators=(',',':'),allow_nan=False).encode()
        files[name]=dict(sha256=digest(data),data=base64.b64encode(data).decode())
    for name in STUDY:add(study/name,'study/'+name)
    for name in CRUISE:add(folder/name,'cruise/'+name)
    if q.get('propulsion_mode')=='electric':
        from electric_bridge import source_folder
        electric=source_folder(q)
        for p in electric.iterdir():
            if p.name in ELECTRIC or re.fullmatch(r'leg_\d{2}_controls.json',p.name):add(p,'electric/'+p.name)
    for source in (report.get('source') or {}).get('ephemeris_sources',{}).values():
        for entry in source_tables(source):
            sub=PurePosixPath(entry.get('cache_subdir',''));name=str(sub/Path(entry['raw_file']).with_suffix('.npz').name)
            safe_name('cache/'+name);path=cache.joinpath(*PurePosixPath(name).parts)
            if not path.is_file() or digest(path.read_bytes())!=entry.get('npz_sha256'):raise ValueError('Original JPL moon vectors missing: '+path.name)
            add(path,'cache/'+name)
    payload=dict(candidate=q['id'],job=study.name,files=files)
    raw=json.dumps(payload,separators=(',',':'),allow_nan=False).encode()
    if len(raw)>MAX_RAW:raise ValueError('Mission exceeds portable data size limit')
    packed=gzip.compress(raw,mtime=0)
    if len(packed)>MAX_GZIP:raise ValueError('Mission exceeds compressed data size limit')
    return dict(format=FORMAT,version=1,encoding='gzip+base64',sha256=digest(packed),payload=base64.b64encode(packed).decode())
def unpack(document):
    if not isinstance(document,dict) or document.get('format') not in (FORMAT,'rolamgas-electric-mission') or document.get('version')!=1 or document.get('encoding')!='gzip+base64':raise ValueError('Unsupported mission JSON')
    try:packed=base64.b64decode(document['payload'],validate=True)
    except (ValueError,KeyError):raise ValueError('Invalid mission encoding') from None
    if len(packed)>MAX_GZIP or digest(packed)!=document.get('sha256'):raise ValueError('Mission checksum or size mismatch')
    with gzip.GzipFile(fileobj=io.BytesIO(packed)) as stream:raw=stream.read(MAX_RAW+1)
    if len(raw)>MAX_RAW:raise ValueError('Expanded mission exceeds size limit')
    payload=json.loads(raw);files=payload.get('files')
    if not re.fullmatch(r'[a-f0-9]{12}',str(payload.get('candidate',''))) or not re.fullmatch(r'[a-f0-9]{12}',str(payload.get('job',''))) or not isinstance(files,dict) or len(files)>2500:raise ValueError('Invalid mission identity or member count')
    decoded={};size=0
    for name,item in files.items():
        safe_name(name);data=base64.b64decode(item['data'],validate=True);size+=len(data)
        if size>MAX_RAW or digest(data)!=item['sha256']:raise ValueError('Mission member checksum/size mismatch')
        if name.endswith('.json'):json.loads(data)
        if name.endswith('.npz'):
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                if sum(i.file_size for i in z.infolist())>MAX_RAW:raise ValueError('Expanded JPL table exceeds size limit')
            with np.load(io.BytesIO(data),allow_pickle=False) as t:
                times=t['times'];states=t['states']
                if times.ndim!=1 or states.shape!=(len(times),6) or not np.isfinite(times).all() or not np.isfinite(states).all() or np.any(np.diff(times)<=0):raise ValueError('Invalid JPL table')
        decoded[name]=data
    if document['format']=='rolamgas-electric-mission':
        for required in ('plan.json','options.json','electric_report.json','trajectory.xyzv'):
            if 'electric/'+required not in decoded:raise ValueError('Incomplete electric mission')
        return payload,decoded
    for required in ('source_candidate.json','source_config.json','report.json','preview.json','trajectory.csv','trajectory.xyzv'):
        if 'study/'+required not in decoded:raise ValueError('Incomplete moon mission: '+required)
    if json.loads(decoded['study/source_candidate.json']).get('id')!=payload['candidate']:raise ValueError('Mission candidate identity mismatch')
    return payload,decoded
def install(document,runs,cache):
    from system_ops_continuation import read_parent
    from system_cruise_export import prepare
    payload,files=unpack(document);runs=Path(runs);cache=Path(cache);runs.mkdir(parents=True,exist_ok=True)
    run='mission_import_'+digest(document['payload'].encode())[:20];destination=runs/run
    candidate=payload['candidate'];job=payload['job'];relative=Path('system_ops')/candidate/job
    if destination.exists():
        read_parent(destination/relative,candidate);return dict(run=run,candidate=candidate,job=job,existing=True)
    with tempfile.TemporaryDirectory(prefix='mission-transfer-') as temp:
        staging=Path(temp)/'run';study=staging/relative;study.mkdir(parents=True);local_cache=Path(temp)/'cache'
        for name,data in files.items():
            p=PurePosixPath(name);group=p.parts[0];tail=Path(*p.parts[1:]);base={'study':study,'cruise':study/'source_export','cache':local_cache,'electric':staging/'electric'/job/'candidates'/candidate}[group]
            output=base/tail;output.parent.mkdir(parents=True,exist_ok=True);output.write_bytes(data)
        q=read(study/'source_candidate.json');config=read(study/'source_config.json');report=read(study/'report.json')
        if q.get('propulsion_mode')=='electric':
            electric=staging/'electric'/job/'candidates'/candidate
            q['electric_source'].update(run=run,job=job,case=candidate,plan_sha256=digest((electric/'plan.json').read_bytes()),trajectory_sha256=digest((electric/'trajectory.xyzv').read_bytes()),controls_sha256={p.name:digest(p.read_bytes()) for p in electric.glob('leg_*_controls.json')})
        config['cache']=str(cache);atomic_json(study/'source_candidate.json',q);atomic_json(study/'source_config.json',config)
        sha=digest((study/'source_candidate.json').read_bytes());final_study=destination/relative
        report['source']=dict(report.get('source') or {},candidate_id=candidate,baseline_folder=str(final_study/'source_export'),arrival_state_sha256=digest((study/'source_export/arrival_state.json').read_bytes()))
        report['source_candidate_sha256']=sha;report['source_interplanetary_report']='source_export/integration_report.json'
        atomic_json(study/'report.json',report)
        upstream=read(study/'source_export/integration_report.json');upstream['source_candidate_sha256']=sha;atomic_json(study/'source_export/integration_report.json',upstream)
        request=dict(candidate_file=str(final_study/'source_candidate.json'),config_file=str(final_study/'source_config.json'),cache=str(cache),options=report['options'],source_candidate_id=candidate,source_candidate_sha256=sha,source_run=run,created_unix=time.time())
        atomic_json(study/'request.json',request);atomic_json(study/'status.json',dict(state='finished',message='Imported complete interplanetary mission and saved moon tour',started_unix=time.time(),updated_unix=time.time(),phase='complete'))
        atomic_json(staging/'candidates'/(candidate+'.json'),q);atomic_json(staging/'request.json',config)
        atomic_json(staging/'live.json',dict(revision=time.time(),candidates=[q],distinct_accepted=1,raw_accepted=1))
        atomic_json(staging/'gui_status.json',dict(state='finished',message='Imported complete moon mission; no search started',elapsed_seconds=0))
        # Validate imported numerical files and the explicit capture handoff before installing.
        checked,rows,_=read_parent(study,candidate)
        checked['source']['baseline_folder']=str(study/'source_export')
        prepare(study,checked,rows,q,local_cache)
        from system_ops_ephemerides import restore
        for source in checked.get('source',{}).get('ephemeris_sources',{}).values():restore(local_cache,source)
        for p in local_cache.rglob('*.npz'):
            out=cache/p.relative_to(local_cache);out.parent.mkdir(parents=True,exist_ok=True)
            if out.exists() and digest(out.read_bytes())!=digest(p.read_bytes()):raise ValueError('Different JPL table already exists; original cache preserved')
        for p in local_cache.rglob('*.npz'):
            out=cache/p.relative_to(local_cache)
            if not out.exists():shutil.copy2(p,out)
        shutil.copytree(staging,destination)
    return dict(run=run,candidate=candidate,job=job,existing=False)
