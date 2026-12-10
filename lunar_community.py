"""Public finite-lunar controls plus a bounded numeric visualization, never host data."""
from datetime import datetime,timezone
import hashlib,json,time
import numpy as np


def public_record(q,c,route):
    from community import quality
    from dynamics import supported_launch_energy
    from trajectory_policy import public_energy_reason,public_small_body_reason
    from lunar_transfer import record,checked
    from lunar_seed_library import seed_from_candidate
    from app_paths import APP_VERSION
    classification=quality(q,c)
    if classification=='red' or not supported_launch_energy(q.get('launch_c3_km2_s2')):return None
    if public_energy_reason(dict(bodies=q['bodies'],c3=q['launch_c3_km2_s2'])):return None
    # A yellow search-limit result may still have passed the independent finite
    # arc audit. This temporary status is used only to validate its dynamics.
    audited=dict(q,status='passes_screening')
    try:
        seed_from_candidate(audited)
        portable=checked(record(audited))
    except (ValueError,KeyError,TypeError):return None
    if public_small_body_reason(dict(body_ids=portable['body_ids'],dates_jd_tdb=q['dates_jd_tdb'],metrics=q)):return None
    rows=np.asarray(q.get('lunar_departure_preview',[]),float)
    if rows.ndim!=2 or rows.shape[1]!=7 or len(rows)<2 or not np.isfinite(rows).all() or np.any(np.diff(rows[:,0])<=0):return None
    result=q['lunar_departure'];p=result['patch']
    # Early-departure saved previews also contain the first solar coast. Share
    # that coast analytically, retaining only the finite Earth/Moon samples here.
    if result.get('model_kind')!='lunar_earth_pair':rows=rows[rows[:,0]<=p['escape_date']+1e-10]
    if len(rows)>700:
        critical=[p['epoch'],p.get('earth_periapsis_jd_tdb',p['epoch'])]
        keep=np.unique(np.r_[np.linspace(0,len(rows)-1,696).astype(int),[np.argmin(abs(rows[:,0]-t)) for t in critical]])
        rows=rows[keep]
    flybys=[dict(event_index=f['event_index'],vinf_in_kms=f['vinf_in_kms'],vinf_out_kms=f['vinf_out_kms'],
        mismatch_mps=f['speed_mismatch_mps'],turn_deg=f['turn_angle_deg'],altitude_km=f['conservative_equal_speed_altitude_km'],
        altitude_floor_km=f['minimum_altitude_km']) for f in q['flybys']]
    preview=dict(states=rows.tolist(),event_states=[e['planet_state_km_kms'] for e in q['events']],flybys=flybys,
        burns=[dict(jd=b['julian_date_tdb'],magnitude_kms=b['magnitude_kms'],r=b['position_km']) for b in q.get('dsms',[])])
    solution=portable['lunar_solution']
    branches=solution['reference']['branches']
    key=dict(sequence=q['sequence'],body_ids=portable['body_ids'],dates_jd_tdb=q['dates_jd_tdb'],branches=branches,dsm_controls=[],lunar_solution=solution)
    identifier=hashlib.sha256(json.dumps(key,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
    return dict(key,id=identifier,schema_version=1,engine_version=APP_VERSION,classification=classification,
        solved_at=datetime.fromtimestamp(q.get('discovered_unix',time.time()),timezone.utc).isoformat(),
        metrics={k:float(q[k]) for k in ('launch_c3_km2_s2','total_dsm_kms','arrival_vinf_kms','duration_years','max_vinf_mismatch_mps')},
        segments=[{k:s[k] for k in ('start_jd','end_jd','r','v')} for s in q['segments']],lunar_preview=preview)
