"""Moon-orbit matching diagnostics and explicit apoapsis-raise candidates.

Insertion estimates relax encounter phase and node geometry. They are lower
bounds for ranking, never an executed insertion or a promised rendezvous.
"""
import math
import numpy as np
from ephemeris import BODIES,DAY,calendar


def jupiter_penalty(parent,moon,options):
    if parent!='Jupiter' or not options.get('prefer_outer_jovian_moons',True):return 0.
    if options.get('priority_moon_name')==moon or str(options.get('focus_moon_id'))=={'Io':'501','Europa':'502'}.get(moon):return 0.
    return {'Io':.6,'Europa':.25}.get(moon,0.)


def insertion_estimate(parent,state,target_state,moon,altitude):
    from system_ops import orbit_elements
    mu=BODIES[parent][1];y=np.asarray(state);m=np.asarray(target_state)
    orbit=orbit_elements(y,mu);target=orbit_elements(m,mu)
    if orbit['apoapsis_km'] is None or target['apoapsis_km'] is None:return None
    radius=target['semimajor_axis_km'];h=np.cross(y[:3],y[3:]);mh=np.cross(m[:3],m[3:])
    cosine=float(np.clip(h@mh/(np.linalg.norm(h)*np.linalg.norm(mh)),-1,1))
    vt=np.linalg.norm(h)/radius;vc=math.sqrt(mu/radius)
    radial2=2*(orbit['specific_energy_km2_s2']+mu/radius)-vt*vt
    tolerance=max(1e-6,radius*1e-10)
    crosses=orbit['periapsis_km']-tolerance<=radius<=orbit['apoapsis_km']+tolerance
    # Relax position/phase: the best local tangent alignment still pays for
    # radial velocity and mutual plane tilt. Non-crossing orbits are flagged.
    vinf=math.sqrt(max(0.,radial2)+max(0.,vt*vt+vc*vc-2*vt*vc*cosine))
    from system_ops_resonance import moon_orbit_distance
    mismatch=moon_orbit_distance(orbit,target)
    rp=moon['radius_km']+altitude;gm=moon['gm']
    capture=(math.sqrt(vinf*vinf+2*gm/rp)-math.sqrt(gm/rp))*1000 if gm>0 else None
    return dict(moon=moon['name'],orbit_crosses_target_radius=bool(crosses),target_radius_km=radius,
        relative_speed_lower_bound_kms=vinf,circular_insertion_lower_bound_mps=capture,
        insertion_altitude_km=altitude,mutual_inclination_deg=math.degrees(math.acos(cosine)),
        radial_orbit_error=mismatch,match_score=mismatch+.5*(1-cosine)+.25*(vinf/vc)**2,
        insertion_score=(capture/1000 if capture is not None else vinf)+mismatch,
        is_lower_bound=True,insertion_executed=False,
        note='Phase/node geometry is relaxed; the moon orbit is approximated as circular at its semimajor axis. A finite targeted encounter and capture solve are still required. This estimated insertion is not included in spent delta-v.')


def diverse_choices(choices,limit):
    """Keep a verified route through each moon, including useful inner assists."""
    ordered=sorted(choices,key=lambda t:t['score']);kept=[];seen=set()
    for trial in ordered:
        name=trial['encounter']['body']
        if name not in seen and len(kept)<limit:kept.append(trial);seen.add(name)
    retained={id(t) for t in kept}
    kept.extend(t for t in ordered if id(t) not in retained)
    return sorted(kept[:limit],key=lambda t:t['score'])


def raise_candidates(parent,date,state,end,moons,moon_state,options,audit_moons,cancel):
    """One prograde impulse at the next apoapsis; charge every actual m/s."""
    from system_ops import coast_arc,orbit_elements,_safe_parent,close_approaches,_cancel,_PARENT_AUDIT
    from system_ops_limits import check_state
    if not options.get('allow_periapsis_raise',True) or options['tour_objective'] not in ('balanced','circularize','radius_match','match_moon','moon_capture'):return []
    _PARENT_AUDIT[0]=parent
    y=np.asarray(state);mu=BODIES[parent][1];orbit=orbit_elements(y,mu)
    if orbit['apoapsis_km'] is None or orbit['eccentricity']<1e-4 or not moons:return []
    # Exact eccentric-anomaly time to apoapsis, rather than a sampled maximum.
    a=orbit['semimajor_axis_km'];e=orbit['eccentricity'];r=np.linalg.norm(y[:3])
    anomaly=math.atan2(float(y[:3]@y[3:])/math.sqrt(mu*a)/e,(1-r/a)/e)
    mean=(anomaly-e*math.sin(anomaly))%(2*math.pi)
    dt=((math.pi-mean)%(2*math.pi))/math.sqrt(mu/a**3)/DAY
    if dt<1e-8:dt=.01/DAY
    tb=date+dt
    if tb>=end-.2:return []
    before=coast_arc(date,tb,y,mu)['state'](tb) if dt else y.copy()
    ra=np.linalg.norm(before[:3]);radial=before[:3]/ra
    tangent=before[3:]-radial*(radial@before[3:]);tangent/=np.linalg.norm(tangent)
    target_id=options.get('priority_moon_id') or options.get('focus_moon_id')
    targets=[m for m in moons if not target_id or str(m['id'])==target_id]
    target_radii=[np.linalg.norm(moon_state(m['name'],tb)[:3]) for m in targets]
    rp=min(.99*ra,options['target_orbit_radius_km'] if options['tour_objective']=='radius_match' else max(target_radii,default=orbit['periapsis_km']))
    if rp<=orbit['periapsis_km']*1.001:return []
    wanted=math.sqrt(mu*(2/ra-2/(rp+ra)))-float(before[3:]@tangent)
    cap=min(options['correction_cap_mps'],options['max_total_correction_mps'])/1000
    if options.get('planner_mode')=='automatic':
        cap=min(cap,options.get('orbit_shaping_cap_mps',50.)/1000,.05*options['max_total_correction_mps']/1000)
    maxdv=min(cap,wanted)
    if maxdv<1e-5:return []
    candidates=[]
    for fraction in (.25,.5,1.):
        _cancel(cancel);dv=maxdv*fraction*tangent;after=np.r_[before[:3],before[3:]+dv]
        try:
            check_state(after,parent,options,'Periapsis-raise burn')
            post=coast_arc(tb,end,after,mu)
            prefix=[coast_arc(date,tb,y,mu)] if dt else []
            arcs=prefix+[post]
            if not all(_safe_parent(arc,parent) for arc in arcs):continue
            audit=close_approaches(arcs,audit_moons,moon_state,options['min_moon_altitude_km'],cancel)
            if any(row['altitude_km']<options['min_moon_altitude_km']-.001 for row in audit):continue
        except (ValueError,RuntimeError,OverflowError):continue
        magnitude=float(np.linalg.norm(dv)*1000)
        burn=dict(kind='periapsis_raise',body=parent,julian_date_tdb=tb,date=calendar(tb),
            position_km=before[:3].tolist(),delta_v_kms=dv.tolist(),delta_v_mps=(dv*1000).tolist(),
            magnitude_mps=magnitude,magnitude_kms=magnitude/1000,
            incoming_state_km_kms=before.tolist(),outgoing_state_km_kms=after.tolist())
        candidates.append(dict(date=tb,state=after,prefix=prefix,burn=burn,correction_mps=magnitude))
    return candidates
