"""Numeric lunar optimizer controls, re-evaluated against local JPL on import."""
from copy import deepcopy
import math
import numpy as np
from ephemeris import BODIES


def record(q):
    from lunar_seed_library import seed_from_candidate
    seed_from_candidate(q)  # Only independently replayed, passing solutions.
    r=q['lunar_departure'];p=r['patch'];paired=r.get('model_kind')=='lunar_earth_pair'
    return dict(schema_version=1,sequence=q['sequence'],body_ids=['301' if b=='Moon' else str(BODIES[b][0]) for b in q['bodies']],
        dates_jd_tdb=q['dates_jd_tdb'],lunar_solution=dict(model_kind='lunar_earth_pair' if paired else 'early_departure',
        reference=r['reference'],controls=r['controls'],dsm_legs=r.get('dsm_legs',[]),moon_altitude_km=float(np.linalg.norm(np.asarray(p['peri_state'] if paired else p['moon']['peri_state'])[:3]))-1737.4,
        parking_altitude_km=200. if paired else p['parking_radius_km']-BODIES['Earth'][2]),
        metrics={k:q[k] for k in ('launch_c3_km2_s2','total_dsm_kms','arrival_vinf_kms')})


def checked(value):
    from mission_search import resolve_route,load_database
    r=deepcopy(value);route=resolve_route(r.get('sequence',''),load_database());s=r.get('lunar_solution') or {}
    if not route.get('lunar_departure') or r.get('schema_version')!=1:raise ValueError('Invalid lunar sequence')
    mode='lunar_earth_pair' if route['lunar_mode']=='paired_return' else 'early_departure'
    if s.get('model_kind')!=mode:raise ValueError('Lunar geometry does not match sequence semantics')
    ref=s.get('reference') or {};n=len(route['bodies'])
    if ref.get('bodies')!=route['bodies']:raise ValueError('Lunar reference bodies differ')
    dsm_legs=s.get('dsm_legs',[])
    if dsm_legs!=route['dsm_legs']:raise ValueError('Lunar DSM controls differ from the sequence')
    dates=np.asarray(ref.get('dates_jd_tdb',[]),float);controls=np.asarray(s.get('controls',[]),float)
    if dates.shape!=(n,) or controls.shape!=(n+4+4*len(dsm_legs),) or not np.isfinite(np.r_[dates,controls]).all() or np.any(np.diff(dates)<=0):raise ValueError('Invalid lunar controls or epochs')
    branches=ref.get('branches')
    if not isinstance(branches,list) or len(branches)!=n-1 or any(not isinstance(b,list) or len(b) not in (2,3) or type(b[0]) is not int or not 0<=b[0]<=20 or any(type(v) is not bool for v in b[1:]) for b in branches):raise ValueError('Invalid lunar reference branches')
    actual=np.asarray(r.get('dates_jd_tdb',[]),float)
    if actual.shape!=(n+1,) or not np.isfinite(actual).all() or np.any(np.diff(actual)<=0) or not np.all((actual>2000000)&(actual<3000000)):raise ValueError('Invalid lunar encounter dates')
    expected=['399','301',*[str(BODIES[b][0]) for b in route['bodies'][1:]]]
    if route.get('earth_first'):expected[1],expected[2]=expected[2],expected[1]
    if r.get('body_ids')!=expected:raise ValueError('Lunar target identities differ')
    for key,lo,hi in [('parking_altitude_km',150,2000),('moon_altitude_km',50,10000)]:
        if type(s.get(key)) not in (int,float) or not math.isfinite(s[key]) or not lo<=s[key]<=hi:raise ValueError('Invalid lunar altitude')
    if any(type(r.get('metrics',{}).get(k)) not in (int,float) or not math.isfinite(r['metrics'][k]) or r['metrics'][k]<0 for k in ('launch_c3_km2_s2','total_dsm_kms','arrival_vinf_kms')):raise ValueError('Invalid lunar costs')
    reference={k:ref[k] for k in ('bodies','dates_jd_tdb','branches','launch_c3_km2_s2')}
    return dict(schema_version=1,sequence=route['id'],body_ids=expected,dates_jd_tdb=actual.tolist(),metrics=r['metrics'],
        lunar_solution=dict(model_kind=mode,reference=reference,controls=controls.tolist(),dsm_legs=dsm_legs,moon_altitude_km=s['moon_altitude_km'],parking_altitude_km=s['parking_altitude_km']))


def materialize(record,config,route,ep):
    from relative_ephemeris import cached_vectors
    from horizons_targets import register_target
    r=checked(record);s=r['lunar_solution'];ref=s['reference'];paired=s['model_kind']=='lunar_earth_pair'
    if route['id']!=r['sequence']:raise ValueError('Imported lunar sequence differs from settings')
    if s['moon_altitude_km']+1e-5<config['lunar_flyby_altitude_km']:raise ValueError('Saved Moon flyby is below the current lunar altitude floor')
    if not paired and abs(s['parking_altitude_km']-config['lunar_parking_altitude_km'])>.1:raise ValueError('Saved lunar departure uses a different parking altitude')
    register_target(dict(name='Moon',id='301',command='301',kind='natural_satellite',parent_body='Earth'))
    epoch=(ref['dates_jd_tdb'][1]+(1 if route.get('earth_first') else -1) if paired else ref['dates_jd_tdb'][0]+4)+s['controls'][0]
    relative=cached_vectors(config['cache'],'Moon',epoch-8,epoch+8,.125,lambda *a,**kw:None,lambda:False,399)
    moon=lambda t:relative.state('Moon',t)
    if paired:
        from lunar_earth_pair import PairProblem,audit_pair,pair_samples
        from lunar_earth_pair_search import candidate
        model=PairProblem(ref,ep.state,moon,s['moon_altitude_km'],config,dsm_legs=s.get('dsm_legs',[]),earth_first=route.get('earth_first',False));result=model.trial(s['controls']);p=result['patch']
        gap=max(np.linalg.norm(result['boundary_gaps_kms'][:3]),np.linalg.norm(result['boundary_gaps_kms'][3:]),max(abs(result['flyby_gaps_kms']),default=0))*1000
        result.update(feasible=bool(gap<.1 and max(result['turn_violations'],default=0)<1e-7 and p['earth_altitude_km']>=config['minimum_altitude_km'].get('Earth',200)-1e-5 and 0<p['pair_gap_hours']<=config['lunar_earth_max_gap_hours']))
    else:
        from lunar_departure import DepartureProblem,audit_departure,departure_samples
        from lunar_search import candidate
        model=DepartureProblem(ref,ep.state,moon,s['parking_altitude_km'],s['moon_altitude_km'],constraints=config,dsm_legs=s.get('dsm_legs',[]));result=model.trial(s['controls'])
        gap=max(np.linalg.norm(result['boundary_gap_kms']),max(abs(result['flyby_gaps_kms']),default=0))*1000
        radius=abs(result['patch']['parking_radius_km']-model.parking)
        result.update(feasible=bool(gap<.1 and radius<.1 and max(result['turn_violations'],default=0)<1e-7),parking_radius_error_km=radius)
    from lunar_dsm import budget
    from lunar_event_windows import satisfied
    result['feasible']=result['feasible'] and not np.any(budget(model,result)>1e-6) and satisfied(model,result)
    result.update(controls=s['controls'],reference=ref,branches=ref['branches'],maximum_velocity_gap_mps=gap)
    result['numerical_audit']=audit_pair(result,ep.state,moon,config) if paired else audit_departure(result,lambda t:ep.state('Earth',t),moon,ep.state)
    if not result['numerical_audit']['passed']:raise ValueError('Imported lunar controls failed independent arc replay')
    q=candidate(result,route,config,ep.state,moon)
    if max(abs(a-b) for a,b in zip(q['dates_jd_tdb'],r['dates_jd_tdb']))>1e-7 or abs(q['launch_c3_km2_s2']-r['metrics']['launch_c3_km2_s2'])>.02 or abs(q['total_dsm_kms']-r['metrics']['total_dsm_kms'])>.001:raise ValueError('Local JPL data did not reproduce the saved lunar solution')
    q['lunar_departure_preview']=(pair_samples(result,ep.state,moon) if paired else departure_samples(result,lambda t:ep.state('Earth',t),moon)).tolist()
    return q
