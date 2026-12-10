"""Collect validated lunar solutions as small, portable optimizer warm starts.

No host paths, machine identifiers or user settings enter the bundled records.
Collected audit reports describe patched-conic replay, not n-body validation.
"""
import hashlib,json,math
from pathlib import Path
import numpy as np
from ephemeris import atomic_json
from lunar_departure import EARTH_MU,EARTH_RADIUS,MOON_RADIUS


def seed_from_candidate(q):
    if not q.get('status','').startswith('passes'):raise ValueError('Candidate is not passing')
    result=q.get('lunar_departure') or {};p=result.get('patch') or {};audit=result.get('numerical_audit') or {}
    if 'MoE' in q['sequence'] and result.get('model_kind')!='lunar_earth_pair':
        raise ValueError('Legacy early lunar departure is not a paired Mo–Earth return')
    reference=result.get('reference');controls=np.asarray(result.get('controls',[]),float)
    if not reference or reference['bodies'][0]!='Earth':raise ValueError('Missing original planetary reference')
    if result.get('model_kind')=='lunar_earth_pair':return paired_seed(q)
    count=len(reference['bodies'])
    dates=np.asarray(reference['dates_jd_tdb'],float);arrivals=np.asarray(result.get('dates',[]),float)
    if controls.shape!=(count+4+4*len(result.get('dsm_legs',[])),) or dates.shape!=(count,) or arrivals.shape!=(count-1,):raise ValueError('Inconsistent lunar seed dimensions')
    if not np.isfinite(np.r_[controls,dates,arrivals]).all() or np.any(np.diff(dates)<=0) or np.any(np.diff(arrivals)<=0):raise ValueError('Invalid lunar seed epochs')
    if audit.get('passed') is not True or result.get('feasible') is not True:raise ValueError('Finite arc audit did not pass')
    for key,limit in [('maximum_velocity_gap_mps',.1),('parking_radius_error_km',.1)]:
        v=result.get(key)
        if not isinstance(v,(int,float)) or not math.isfinite(v) or v>=limit:raise ValueError('Lunar boundary or parking residual exceeds tolerance')
    checks=audit.get('arcs',[])
    if not checks or any(not 0<=a.get('position_error_km',math.inf)<1 or not 0<=a.get('velocity_error_mps',math.inf)<.1 for a in checks):raise ValueError('Independent arc errors exceed tolerance')
    if not 0<=audit.get('frame_join_state_error',math.inf)<1e-6:raise ValueError('Lunar frame join failed')
    if not 0<(p['epoch']-p['launch_date'])*24<=48.+1e-7:raise ValueError('Earth–Moon departure is not a local encounter within 48 hours')
    state=np.asarray(p.get('launch_state',[]),float);peri=np.asarray(p.get('moon',{}).get('peri_state',[]),float)
    if state.shape!=(6,) or peri.shape!=(6,) or not np.isfinite(np.r_[state,peri]).all():raise ValueError('Missing finite departure states')
    energy=float(state[3:]@state[3:]-2*EARTH_MU/np.linalg.norm(state[:3]));reported=float(p['launch_c3_km2_s2'])
    if not math.isfinite(reported) or reported<0 or abs(energy-reported)>1e-5:raise ValueError('Departure energy disagrees with launch state')
    altitude=float(p['moon_altitude_km']);parking=float(p['parking_radius_km'])-EARTH_RADIUS
    if abs(np.linalg.norm(peri[:3])-MOON_RADIUS-altitude)>1e-3 or altitude<50:raise ValueError('Lunar periapsis disagrees with state')
    if abs(np.linalg.norm(state[:3])-p['parking_radius_km'])>.1:raise ValueError('Parking radius disagrees with state')
    fingerprint=dict(sequence=q['sequence'],reference=reference,controls=controls.tolist(),parking_altitude_km=parking,moon_altitude_km=altitude)
    key=hashlib.sha256(json.dumps(fingerprint,sort_keys=True,allow_nan=False).encode()).hexdigest()
    return dict(name=q['sequence']+' validated lunar departure seed',sequence=q['sequence'],seed_id=key,reference=reference,
        controls=controls.tolist(),dsm_legs=result.get('dsm_legs',[]),launch_jd_tdb=p['launch_date'],moon_jd_tdb=p['epoch'],dates_jd_tdb=arrivals.tolist(),
        launch_c3_km2_s2=reported,parking_altitude_km=parking,moon_altitude_km=altitude,
        maximum_velocity_gap_mps=result['maximum_velocity_gap_mps'],audit=audit,
        departure_state=dict(launch_state=p['launch_state'],earth_escape_jd_tdb=p['escape_date'],heliocentric_escape_state=p['escape_state']),
        provenance='Locally solved lunar search; independent two-body arc replay passed. No n-body validation.')


def identity(seed):
    ref=seed['reference']
    return (seed['sequence'],tuple(ref['bodies']),tuple(round(float(t),6) for t in ref['dates_jd_tdb']),
        json.dumps(ref['branches']),round(seed.get('parking_altitude_km',200.)),round(seed.get('moon_altitude_km',100.),3))


def collect(run,library):
    run=Path(run);library=Path(library)
    data=json.loads((run/'results.json').read_text(encoding='utf-8'))
    existing=json.loads(library.read_text(encoding='utf-8')) if library.exists() else dict(schema_version=1,kind='finite_lunar_departure_study_seeds',missions=[])
    selected={identity(s):s for s in existing.get('missions',[])};added=improved=skipped=0;rejected=[]
    for q in data.get('candidates',[]):
        try:seed=seed_from_candidate(q)
        except (ValueError,KeyError,TypeError) as exc:rejected.append(dict(candidate=q.get('id'),reason=str(exc)));continue
        key=identity(seed);old=selected.get(key)
        if old and old['launch_c3_km2_s2']<=seed['launch_c3_km2_s2']+1e-8:skipped+=1;continue
        if old:improved+=1
        else:added+=1
        selected[key]=seed
    existing.update(enabled_in_regular_chemical_search=True,missions=sorted(selected.values(),key=lambda s:(s['sequence'],s['launch_jd_tdb'])))
    atomic_json(library,existing)
    return dict(added=added,improved=improved,skipped=skipped,rejected=rejected,total=len(selected))


def warm_controls(items,reference,window=25.,dsm_legs=None):
    """Prefer exact solutions, then nearby shared Earth/Moon/first-planet prefixes.

    Prefix transfers are starting guesses only: every new route is re-solved
    and must pass the full independent audit before becoming a candidate.
    """
    dsm_legs=list(dsm_legs or []);found=[];epoch=reference['dates_jd_tdb'][0]+4;count=len(reference['bodies'])
    for item in sorted(items,key=lambda s:s['launch_c3_km2_s2']):
        if item.get('model_kind')=='lunar_earth_pair':continue
        ref=item['reference'];original=np.asarray(item['controls'],float)
        if ref['bodies'][:2]!=reference['bodies'][:2] or abs(item['moon_jd_tdb']-epoch)>window:continue
        if item.get('dsm_legs') and item.get('dsm_legs')!=dsm_legs:continue
        if len(original)!=len(ref['bodies'])+4+4*len(item.get('dsm_legs',[])):continue
        x=np.r_[original[:5],np.zeros(count-1)];x[0]=item['moon_jd_tdb']-epoch
        for i in range(min(count,len(ref['bodies']))-1):
            if ref['bodies'][i+1]!=reference['bodies'][i+1]:break
            shift=item['dates_jd_tdb'][i]-reference['dates_jd_tdb'][i+1]
            if abs(shift)>min(100.,18+25*i):break
            x[5+i]=shift
        exact=ref['bodies']==reference['bodies'] and len(ref['dates_jd_tdb'])==len(reference['dates_jd_tdb']) and max(abs(a-b) for a,b in zip(ref['dates_jd_tdb'],reference['dates_jd_tdb']))<1e-5
        tail=original[len(ref['bodies'])+4:] if exact and item.get('dsm_legs')==dsm_legs else np.tile([.5,0.,0.,0.],len(dsm_legs))
        found.append((0 if exact else 1,np.r_[x,tail]))
    found.sort(key=lambda pair:pair[0]);return [x for _,x in found[:4]]


def paired_seed(q):
    result=q['lunar_departure'];p=result['patch'];audit=result.get('numerical_audit') or {}
    ref=result['reference'];n=len(ref['bodies']);controls=np.asarray(result['controls'],float)
    if ref['bodies'][:2]!=['Earth','Earth'] or controls.shape!=(n+4+4*len(result.get('dsm_legs',[])),) or not np.isfinite(controls).all():raise ValueError('Invalid paired-return controls')
    if not result.get('feasible') or not audit.get('passed') or result['maximum_velocity_gap_mps']>=.1:raise ValueError('Paired return did not connect')
    if not 0<p['pair_gap_hours']<=48 or p['earth_altitude_km']<0:raise ValueError('Invalid paired-return timing or Earth clearance')
    if not audit.get('arcs') or any(a['position_error_km']>=1 or a['velocity_error_mps']>=.1 for a in audit['arcs']):raise ValueError('Paired-return replay failed')
    fingerprint=dict(sequence=q['sequence'],reference=ref,controls=controls.tolist(),model_kind='lunar_earth_pair',dsm_legs=result.get('dsm_legs',[]))
    return dict(fingerprint,seed_id=hashlib.sha256(json.dumps(fingerprint,sort_keys=True).encode()).hexdigest(),
        name=q['sequence']+' validated lunar–Earth return seed',launch_jd_tdb=q['dates_jd_tdb'][0],moon_jd_tdb=p['epoch'],
        dates_jd_tdb=q['dates_jd_tdb'][2:],launch_c3_km2_s2=q['launch_c3_km2_s2'],moon_altitude_km=float(np.linalg.norm(p['peri_state'][:3]))-MOON_RADIUS,
        pair_gap_hours=p['pair_gap_hours'],audit=audit,maximum_velocity_gap_mps=result['maximum_velocity_gap_mps'])
