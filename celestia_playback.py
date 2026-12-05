"""Checked cubic playback thinning and bounded, continuous Celestia timelines."""
from pathlib import Path
from datetime import datetime,timezone
import math
import numpy as np
from scipy.interpolate import CubicHermiteSpline
from ephemeris import DAY,JD0,jd


def compact_samples(dates,values,encounter,position_tolerance_km=.05,velocity_tolerance_kms=1e-6,max_step_days=.25,progress=None,cancel=None,retain_dates=(),precision_windows=()):
    dates=np.asarray(dates,dtype=float);values=np.asarray(values,dtype=float)
    if len(dates)<2 or values.shape!=(len(dates),6) or not np.isfinite(values).all() or np.any(np.diff(dates)<=0):raise ValueError('Playback vectors must be finite and strictly chronological')
    seconds=(dates-dates[0])*DAY
    reference=CubicHermiteSpline(seconds,values[:,:3],values[:,3:],extrapolate=False)
    checks=np.ravel(np.c_[seconds[:-1],seconds[:-1]+np.diff(seconds)/4,seconds[:-1]+np.diff(seconds)/2,seconds[:-1]+3*np.diff(seconds)/4]);checks=np.r_[checks,seconds[-1]]
    truth=reference(checks);velocity=reference(checks,1)
    kept={0,len(dates)-1,int(np.argmin(abs(dates-encounter)))}
    for t in retain_dates:
        if dates[0]<=t<=dates[-1]:kept.add(int(np.argmin(abs(dates-t))))
    for a,b,*_ in precision_windows:
        for t in (a,b):
            if dates[0]<=t<=dates[-1]:kept.add(int(np.argmin(abs(dates-t))))
    edges=np.array(sorted(kept));left,right=edges[:-1],edges[1:];processed=0;maxp=maxv=0.
    while len(left):
        if cancel and cancel():raise InterruptedError('Celestia playback compression stopped')
        # Each row owns sorted quarter-point checks; evaluate the entire tree
        # level in arrays instead of constructing one Python spline per branch.
        counts=4*(right-left)-1;offset=np.r_[0,np.cumsum(counts)[:-1]]
        owner=np.repeat(np.arange(len(left)),counts);indices=np.repeat(4*left+1-offset,counts)+np.arange(int(counts.sum()))
        dt=seconds[right]-seconds[left];h=dt[owner];u=(checks[indices]-seconds[left[owner]])/h
        p0=values[left[owner],:3];p1=values[right[owner],:3];v0=values[left[owner],3:];v1=values[right[owner],3:]
        a=2*(p0-p1)+h[:,None]*(v0+v1);b=3*(p1-p0)-h[:,None]*(2*v0+v1)
        predicted=p0+u[:,None]*(h[:,None]*v0+u[:,None]*(b+u[:,None]*a))
        predicted_v=v0+u[:,None]*(2*b+3*u[:,None]*a)/h[:,None]
        pe=np.maximum.reduceat(np.linalg.norm(predicted-truth[indices],axis=1),offset);ve=np.maximum.reduceat(np.linalg.norm(predicted_v-velocity[indices],axis=1),offset)
        pt=np.full(len(left),position_tolerance_km,dtype=float);vt=np.full(len(left),velocity_tolerance_kms,dtype=float)
        for start,end,p_tol,v_tol in precision_windows:
            overlap=(dates[left]<end)&(dates[right]>start);pt[overlap]=np.minimum(pt[overlap],p_tol);vt[overlap]=np.minimum(vt[overlap],v_tol)
        bad=((pe>pt)|(ve>vt)|(dt>max_step_days*DAY))&(right-left>1)
        good=~bad;maxp=max(maxp,float(pe[good].max(initial=0)));maxv=max(maxv,float(ve[good].max(initial=0)))
        processed+=len(left)
        if not np.any(bad):break
        lo=left[bad];hi=right[bad];middle=(lo+hi)//2;kept.update(map(int,middle));left=np.r_[lo,middle];right=np.r_[middle,hi]
        if progress:progress(len(kept),len(dates),processed)
    if progress:progress(len(kept),len(dates),processed)
    indices=np.array(sorted(kept));out_dates=dates[indices];out=values[indices]
    return out_dates,out,dict(original_rows=len(dates),retained_rows=len(indices),position_tolerance_km=position_tolerance_km,velocity_tolerance_kms=velocity_tolerance_kms,
        maximum_checked_position_error_km=maxp,maximum_checked_velocity_error_kms=maxv,
        maximum_sample_step_minutes=float(np.diff(out_dates).max()*1440),precision_windows=[list(w) for w in precision_windows],
        method='Vectorized cubic Hermite checked at original source knots and quarter points; protected encounter windows and endpoints retained. Solver ephemerides unchanged.')


def event_epochs(folder,candidate=None,report=None):
    """Prefer the actual integrated encounters to nominal Lambert dates."""
    import csv
    folder=Path(folder);events=[];maneuvers=[]
    source=folder/'encounters.csv'
    if source.is_file():
        with source.open(encoding='utf-8',newline='') as stream:
            for row in csv.DictReader(stream):
                epoch=row.get('julian_date_tdb') or row.get('jd_tdb')
                if epoch:events.append(dict(body=row.get('body',''),julian_date_tdb=float(epoch)))
    if not events:
        events=list((report or {}).get('encounters') or (candidate or {}).get('events') or [])
    for name in ('burns.csv','mission_events.csv'):
        source=folder/name
        if source.is_file():
            with source.open(encoding='utf-8',newline='') as stream:
                for row in csv.DictReader(stream):
                    epoch=row.get('julian_date_tdb') or row.get('jd_tdb')
                    if epoch:maneuvers.append(float(epoch))
    for key in ('epoch_jd_tdb','target_epoch_jd_tdb','final_encounter_jd_tdb'):
        if (report or {}).get(key) is not None:events.append(dict(body=(report or {}).get('moon_body',''),julian_date_tdb=float(report[key])))
    return events,maneuvers


def spacecraft_samples(data,events,maneuvers=(),cancel=None):
    """Sparse coasts, protected close approaches, unchanged maneuver brackets."""
    data=np.asarray(data,dtype=float);events=sorted(set(float(t) for t in events if data[0,0]<=t<=data[-1,0]));pinned=[]
    for t in events+list(maneuvers):
        if not data[0,0]<=t<=data[-1,0]:continue
        i=int(np.argmin(abs(data[:,0]-t)));pinned.extend(data[max(0,i-1):min(len(data),i+2),0])
    # Exact event states are kept verbatim if present. If the producer omitted
    # an event row, insert its original Hermite state (no new integration).
    missing=[t for t in events if not np.any(data[:,0]==t)]
    if missing:
        curve=CubicHermiteSpline((data[:,0]-data[0,0])*DAY,data[:,1:4],data[:,4:],extrapolate=False)
        seconds=(np.asarray(missing)-data[0,0])*DAY;extra=np.c_[missing,curve(seconds),curve(seconds,1)]
        data=np.vstack([data,extra]);data=data[np.argsort(data[:,0])]
    dates,states,meta=compact_samples(data[:,0],data[:,1:],events[0] if events else data[0,0],25.,.01,16.,cancel=cancel,
        retain_dates=pinned+events,precision_windows=[(t-.125,t+.125,.05,1e-6) for t in events])
    meta.update(exact_source_encounters=len(events)-len(missing),interpolated_encounters=missing,encounter_epochs_jd_tdb=events)
    return dates,states,meta


def chunk_table(root,stem,dates,values,center,months=12):
    """Shared exact endpoint states prevent jumps at calendar boundaries."""
    root=Path(root);dates=np.asarray(dates);values=np.asarray(values);curve=CubicHermiteSpline((dates-dates[0])*DAY,values[:,:3],values[:,3:],extrapolate=False)
    start,end=float(dates[0]),float(dates[-1]);stamp=datetime.fromtimestamp((start-2440587.5)*DAY,timezone.utc);year,month=stamp.year,stamp.month
    month=(month-1)//months*months+1
    cuts=[start]
    while True:
        index=year*12+month-1+months;year,month=divmod(index,12);month+=1;t=jd(f'{year:04d}-{month:02d}-01')
        if t>=end:break
        if t>start:cuts.append(t)
    cuts.append(end);parts=[]
    for i,(a,b) in enumerate(zip(cuts[:-1],cuts[1:])):
        times=np.unique(np.r_[a,dates[(dates>a)&(dates<b)],b]);seconds=(times-dates[0])*DAY;states=np.c_[curve(seconds),curve(seconds,1)]
        # Preserve original boundary rows verbatim when they already exist.
        for endpoint in (a,b):
            hit=np.flatnonzero(dates==endpoint)
            if len(hit):states[np.flatnonzero(times==endpoint)[0]]=values[hit[0]]
        file=f'{stem}_{i+1:03d}.xyzv';np.savetxt(root/'data'/file,np.c_[times,states],fmt=['%.12f']+['%.10f']*6)
        parts.append(dict(source='data/'+file,center=center,start_jd_tdb=a,end_jd_tdb=b,rows=len(times),months=months))
    for a,b in zip(parts[:-1],parts[1:]):
        aa=np.loadtxt(root/a['source']);bb=np.loadtxt(root/b['source']);
        if not np.array_equal(aa[-1],bb[0]):raise ValueError('Playback chunk boundary states disagree')
    return parts


def single_table(root,stem,dates,values,center):
    """Keep one complete interplanetary trace while using the thinned samples."""
    import hashlib
    file=Path(root)/'data'/(stem+'.xyzv')
    np.savetxt(file,np.c_[dates,values],fmt=['%.12f']+['%.10f']*6)
    return [dict(source='data/'+file.name,center=center,start_jd_tdb=float(dates[0]),end_jd_tdb=float(dates[-1]),rows=len(dates),months=None,sha256=hashlib.sha256(file.read_bytes()).hexdigest())]


def prune_payload(root):
    """Ship only referenced playback plus compact reports; never edit solver data."""
    import re,hashlib
    root=Path(root).resolve();sources=set()
    for ssc in root.glob('*.ssc'):
        sources.update(re.findall(r'\bSource\s+"([^"]+\.xyzv)"',ssc.read_text(encoding='utf-8')))
    removed=[]
    files=[p for p in (root/'data').glob('*.xyzv') if p.name not in sources]
    files.extend(p for p in (root/'reports').rglob('*') if p.is_file() and p.name in {'preview.json','attempts.json','trajectory.csv','thrust_history.csv'})
    for path in files:
        if not path.resolve().is_relative_to(root):raise ValueError('Payload cleanup escaped addon folder')
        removed.append(dict(file=str(path.relative_to(root)).replace('\\','/'),bytes=path.stat().st_size,sha256=hashlib.sha256(path.read_bytes()).hexdigest()));path.unlink()
    for name in sources:
        if not (root/'data'/name).is_file():raise ValueError('Missing referenced playback file: '+name)
    result=dict(removed_bytes=sum(p['bytes'] for p in removed),removed_files=removed,retained_xyzv_files=sorted(sources),
        note='Unreferenced full trajectories and large redundant diagnostics omitted from Celestia package only. Original solver exports remain in their saved study/cache.')
    from ephemeris import atomic_json
    atomic_json(root/'reports/payload_cleanup.json',result)
    return result


def phases(parts,spin=' FixedRotation { }',beginning=True):
    result=[]
    for i,p in enumerate(parts):
        source=Path(p['source']).name
        result.append(' {\n'+(f" Beginning {p['start_jd_tdb']:.12f}\n" if i==0 and beginning else '')+f" Ending {p['end_jd_tdb']:.12f}\n OrbitFrame {{ EclipticJ2000 {{ Center \"{p['center']}\" }} }}\n SampledTrajectory {{ Source \"{source}\" DoublePrecision true Interpolation \"cubic\" }}\n"+spin+'\n }')
    return '\n'.join(result)


def chunk_patch(root,patch,months):
    root=Path(root);source=next(f for f in patch['files'] if f.endswith('.xyzv'));data=np.loadtxt(root/source)
    parts=chunk_table(root,Path(source).stem,data[:,0],data[:,1:],patch['center'],months)
    props=patch['original_properties'];old='\n'.join(props.values());spin='\n'.join(v for k,v in props.items() if k not in ('OrbitFrame','EllipticalOrbit','CustomOrbit'))
    # An inherited rotation period must not become the sampled file's duration.
    if patch['body']=='Titan' and 'UniformRotation' in props and 'Period' not in props['UniformRotation']:
        spin=spin.replace(props['UniformRotation'],props['UniformRotation'].replace('{','{\n Period 382.690104',1))
    ssc=next(f for f in patch['files'] if f.endswith('.ssc'));text=f'Modify "{patch["body"]}" "{patch["center"]}"\n{{\n Timeline [\n {{ Ending {parts[0]["start_jd_tdb"]:.12f}\n{old}\n }}\n'+phases(parts,spin,False)+f'\n {{\n{old}\n }}\n ]\n}}\n'
    (root/ssc).write_text(text,encoding='utf-8');patch['playback_chunks']=parts;patch['maximum_active_rows']=max(p['rows'] for p in parts);return patch
