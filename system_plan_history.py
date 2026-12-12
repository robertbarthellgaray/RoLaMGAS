"""Bounded, compressed history of displayed connected moon-tour revisions."""
from pathlib import Path
import json,re
import numpy as np
from ephemeris import atomic_json,DAY,BODIES


def save(folder,report,preview,rows):
    token=report.get('checkpoint_id')
    if not token or not re.fullmatch('[a-f0-9]{32}',token) or report.get('complete'):return
    root=Path(folder)/'checkpoints';root.mkdir(exist_ok=True)
    pack=lambda v:np.frombuffer(json.dumps(v,allow_nan=False).encode(),dtype=np.uint8)
    path=root/(token+'.npz')
    with path.open('wb') as f:np.savez_compressed(f,rows=rows,report=pack(report),preview=pack(preview))
    index=list_rows(folder);index=[r for r in index if r['token']!=token]
    index.append(dict(token=token,flybys=len(report.get('encounters',[])),moons=[e['body'] for e in report.get('encounters',[])],date=report.get('encounters',[])[-1]['date'] if report.get('encounters') else 'Capture/orbit adjustment',end_jd_tdb=report['end_jd_tdb']))
    while len(index)>8 or (len(index)>2 and sum((root/(r['token']+'.npz')).stat().st_size for r in index)>64*1024*1024):
        old=index.pop(0);(root/(old['token']+'.npz')).unlink(missing_ok=True)
    atomic_json(root/'index.json',index)


def list_rows(folder):
    try:
        rows=json.loads((Path(folder)/'checkpoints/index.json').read_text(encoding='utf-8'))
        return [r for r in rows if isinstance(r,dict) and re.fullmatch('[a-f0-9]{32}',str(r.get('token',''))) and (Path(folder)/'checkpoints'/(r['token']+'.npz')).is_file()]
    except (OSError,ValueError):return []


def run(request,output,progress,cancel):
    from scipy.interpolate import CubicHermiteSpline
    from system_ops import write_solution,normalize_options,usable_moons,_PARENT_AUDIT
    from system_ops_ephemerides import load
    token=request['restore_checkpoint'];folder=Path(request['restore_checkpoint_folder'])
    if not re.fullmatch('[a-f0-9]{32}',token):raise ValueError('Invalid plan checkpoint')
    with np.load(folder/'checkpoints'/(token+'.npz'),allow_pickle=False) as data:
        old=json.loads(data['report'].tobytes());preview=json.loads(data['preview'].tobytes());rows=data['rows']
    if old.get('source',{}).get('candidate_id')!=request['source_candidate_id']:raise ValueError('Plan checkpoint belongs to a different cruise')
    if not old.get('numerical_validation_passed'):raise ValueError('Plan checkpoint did not pass continuity checks')
    parent=old['parent'];_PARENT_AUDIT[0]=parent;opts=normalize_options(old['options'],parent)
    events=old.get('encounters',[])
    cut=max([old['start_jd_tdb']]+[e['exit_jd_tdb'] for e in events]+[b['julian_date_tdb']+.01/DAY for b in old['burns'] if b['kind']!='planet_capture'])
    cut=max(cut,old['start_jd_tdb']+.01/DAY)
    if cut>rows[-1,0]:raise ValueError('Checkpoint is missing its final completed state')
    moons=[m for m in usable_moons(parent) if m['group']=='main' or m['id'] in opts['moon_ids']]
    progress('Restoring the superseded plan through its last completed maneuver; auditing without a new search…',phase='retained_tour_audit')
    states,sources=load(request['cache'],parent,moons,old['start_jd_tdb'],cut,progress,cancel,(old.get('source') or {}).get('ephemeris_sources'))
    epoch=rows[0,0];curve=CubicHermiteSpline((rows[:,0]-epoch)*DAY,rows[:,1:4],rows[:,4:7],extrapolate=False)
    arcs=[]
    for p in preview['paths']:
        start=p['start_jd_tdb'];end=min(cut,p['end_jd_tdb'])
        if end<=start:continue
        def state(t,start=start):
            for b in old['burns']:
                if abs(t-b['julian_date_tdb'])*DAY<1e-5:
                    key='outgoing_state_km_kms' if abs(t-start)*DAY<1e-5 else 'incoming_state_km_kms'
                    if b.get(key) is not None:return np.asarray(b[key])
            return np.r_[curve((t-epoch)*DAY),curve((t-epoch)*DAY,1)]
        arc=dict(start=start,end=end,state=state,kind=p['kind'],body=p.get('body',parent))
        if arc['kind']=='moon':
            event=next(e for e in events if e['body']==arc['body'] and start<=e['julian_date_tdb']<=end)
            moon=next(m for m in moons if m['name']==event['body']);arc.update(peri=event['julian_date_tdb'],peri_radius=moon['radius_km']+event['altitude_km'])
        arcs.append(arc)
    capture=next(b for b in old['burns'] if b['kind']=='planet_capture');burns=[b for b in old['burns'] if b['kind']!='planet_capture' and b['julian_date_tdb']<=cut]
    tour=dict(arcs=arcs,burns=burns,encounters=events,attempts=[],counters={},correction_mps=sum(b['magnitude_mps'] for b in burns))
    report=write_solution(output,parent,epoch,rows[0,1:],capture,tour,moons,states,opts,dict(old['source'],ephemeris_sources=sources),True,cancel)
    report.update(restored_checkpoint=dict(token=token,parent_job=folder.name,remaining_days=max(0.,old['end_jd_tdb']-cut)),
        message='Superseded plan restored at its last completed maneuver. Adjust settings and continue; original and newer plans remain saved.')
    atomic_json(Path(output)/'report.json',report)
    return report
