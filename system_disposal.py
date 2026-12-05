"""Explicit terminal periapsis-lowering burn; stop at atmospheric entry interface.

Vacuum parent-centered two-body targeting only. This does not predict drag,
heating, breakup or survival. Saved pre-disposal tour samples remain immutable.
"""
from pathlib import Path
import json,math
import numpy as np
from scipy.optimize import brentq
from scipy.integrate import solve_ivp
from ephemeris import BODIES,DAY,calendar,jd


def normalize(values,parent):
    if not isinstance(values,dict):raise ValueError('Disposal options must be an object')
    radius=BODIES[parent][2]
    peri=float(values.get('periapsis_altitude_km',0.))
    entry=float(values.get('entry_altitude_km',1000.))
    cap=float(values.get('burn_cap_mps',500.))
    if not all(math.isfinite(v) for v in (peri,entry,cap)):raise ValueError('Disposal settings must be finite')
    if not -min(radius*.5,5000.)<=peri<=0:raise ValueError('Disposal periapsis must reach the reference radius (altitude zero or below)')
    if not 100<=entry<=10000 or entry<=peri:raise ValueError('Entry interface must be 100–10,000 km above the reference radius')
    if not 0<cap<=5000:raise ValueError('Disposal burn cap must be above zero and at most 5,000 m/s')
    contact=values.get('contact_date_tdb')
    if contact in (None,''):date=None;contact=None
    else:
        if not isinstance(contact,str):raise ValueError('Contact date must be a TDB date/time string')
        try:date=jd(contact.replace(' TDB','').strip())
        except (ValueError,TypeError):raise ValueError('Enter a valid contact date/time in TDB') from None
        if not math.isfinite(date):raise ValueError('Contact date must be finite')
    return dict(periapsis_altitude_km=peri,entry_altitude_km=entry,burn_cap_mps=cap,contact_date_tdb=contact,contact_jd_tdb=date)


def plan(parent,start,initial,values,max_days,cancel=lambda:False):
    from system_ops import orbit_elements,coast_arc
    values=normalize(values,parent)
    if values.get('contact_jd_tdb') is not None:
        from disposal_date import plan as dated_plan
        return dated_plan(parent,start,initial,values,max_days,cancel)
    mu=BODIES[parent][1];radius=BODIES[parent][2]
    initial=np.asarray(initial,float);orbit=orbit_elements(initial,mu)
    if orbit['apoapsis_km'] is None:raise ValueError('Disposal requires a bound saved system orbit')
    rp=radius+values['periapsis_altitude_km'];interface=radius+values['entry_altitude_km']
    if np.linalg.norm(initial[:3])<=interface:raise ValueError('The saved spacecraft is already at or below the entry interface')
    a=orbit['semimajor_axis_km'];e=orbit['eccentricity'];n=math.sqrt(mu/a**3)
    if e<1e-8:wait=0.
    else:
        E=math.atan2(float(initial[:3]@initial[3:])/(e*math.sqrt(mu*a)),(1-np.linalg.norm(initial[:3])/a)/e)
        M=(E-e*math.sin(E))%(2*math.pi);wait=((math.pi-M)%(2*math.pi))/n
        if min(wait,orbit['period_days']*DAY-wait)<.01:wait=0.
    burn_date=start+wait/DAY
    if burn_date>start+max_days:raise ValueError('The next apoapsis is outside the tour duration; increase the duration for disposal')
    coast=coast_arc(start,burn_date,initial,mu);before=coast['state'](burn_date)
    ra=float(np.linalg.norm(before[:3]));radial=before[:3]/ra
    tangent=before[3:]-radial*float(before[3:]@radial);tangent/=np.linalg.norm(tangent)
    speed=math.sqrt(mu*(2/ra-2/(ra+rp)))
    after=np.r_[before[:3],speed*tangent];delta=after[3:]-before[3:]
    cost=float(np.linalg.norm(delta)*1000)
    if cost>values['burn_cap_mps']+1e-6:raise ValueError(f'Disposal needs {cost:.3f} m/s at the next apoapsis, above the {values["burn_cap_mps"]:g} m/s cap. Lower periapsis with moon assists first or raise the cap.')
    target=coast_arc(burn_date,burn_date+max_days,after,mu)
    half=math.pi*math.sqrt(((ra+rp)/2)**3/mu)/DAY
    dt=brentq(lambda days:np.linalg.norm(target['state'](burn_date+days)[:3])-interface,0.,half,xtol=1e-11)
    end=burn_date+dt
    if end>start+max_days:raise ValueError('Atmospheric entry is outside the tour duration; increase it for disposal')
    target['end']=end;target['kind']='disposal';terminal=target['state'](end)
    if cancel():raise InterruptedError('Disposal targeting stopped')
    replay=solve_ivp(lambda t,y:np.r_[y[3:],-mu*y[:3]/np.linalg.norm(y[:3])**3],(0.,dt*DAY),after,method='DOP853',rtol=2e-12,atol=1e-9)
    replay_error=float(np.linalg.norm(replay.y[:3,-1]-terminal[:3]))
    if not replay.success or replay_error>.1:raise ValueError('Independent disposal propagation failed the 100 m position check')
    burn=dict(kind='planet_disposal',body=parent,date=calendar(burn_date),julian_date_tdb=burn_date,
        position_km=before[:3].tolist(),delta_v_kms=delta.tolist(),magnitude_mps=cost,
        incoming_state_km_kms=before.tolist(),outgoing_state_km_kms=after.tolist())
    disposal=dict(intentional_atmospheric_entry=True,completed=True,entry_jd_tdb=end,entry_date_tdb=calendar(end),
        **values,target_periapsis_radius_km=rp,actual_periapsis_radius_km=orbit_elements(after,mu)['periapsis_km'],
        burn_jd_tdb=burn_date,burn_mps=cost,entry_state_km_kms=terminal.tolist(),
        entry_radial_speed_kms=float(terminal[:3]@terminal[3:]/np.linalg.norm(terminal[:3])),
        independent_replay_position_error_km=replay_error,
        model_note='Intentional terminal trajectory intersects the reference radius. Integration ends at a configurable vacuum entry interface; drag, heating and destruction are not modeled.')
    return dict(arcs=([coast] if wait>.001 else [])+[target],burns=[burn],encounters=[],attempts=[],
        correction_mps=cost,counters={},disposal=disposal,attempt_log_coverage='complete_finite_attempts')


def audit(parent,arcs,disposal):
    """Permit only the final, inbound atmospheric-entry arc, never a moon impact."""
    from system_ops import orbit_elements
    if not disposal or disposal.get('intentional_atmospheric_entry') is not True:return False
    arc=arcs[-1];radius=BODIES[parent][2];end=float(arc['end']);y=arc['state'](end)
    interface=radius+float(disposal.get('stop_altitude_km',disposal['entry_altitude_km']));rp=orbit_elements(y,BODIES[parent][1])['periapsis_km']
    dates=np.linspace(arc['start'],end,129)
    heights=np.array([np.linalg.norm(arc['state'](float(t))[:3]) for t in dates])
    first_contact=True
    if disposal.get('contact_jd_tdb') is not None:
        from disposal_date import first_inbound_seconds
        try:first_contact=abs(first_inbound_seconds(arc['state'](arc['start']),interface,BODIES[parent][1])-(end-arc['start'])*DAY)<.1
        except ValueError:first_contact=False
        first_contact=first_contact and abs(end-disposal['contact_jd_tdb'])*DAY<.002
    return bool(first_contact and arc['kind']=='disposal' and abs(end-disposal['entry_jd_tdb'])*DAY<.002 and
        abs(np.linalg.norm(y[:3])-interface)<.1 and y[:3]@y[3:]<0 and rp<=radius+.01 and
        abs(rp-disposal['target_periapsis_radius_km'])<.1 and np.min(heights)>=interface-.1 and
        (disposal.get('contact_jd_tdb') is not None or np.all(np.diff(heights)<=.1)))


def run(request,output,progress,cancel):
    from system_ops import normalize_options,usable_moons,set_reference,_PARENT_AUDIT
    from system_ops_continuation import read_parent,digest,write_extended
    from system_ops_ephemerides import load
    q=json.loads(Path(request['candidate_file']).read_text(encoding='utf-8'))
    folder=Path(request['continuation_folder']);old,rows,hashes=read_parent(folder,q['id'],request.get('continuation_hashes'))
    if old.get('disposal',{}).get('completed'):raise ValueError('This branch already ends at atmospheric entry; select the earlier tour')
    if old.get('source_candidate_sha256') and old['source_candidate_sha256']!=digest(request['candidate_file']):raise ValueError('The source candidate changed')
    parent=old['parent'];_PARENT_AUDIT[0]=parent;options=normalize_options(dict(old['options'],**request.get('options',{})),parent)
    settings=normalize(request['disposal_options'],parent)
    retimed_coast=None
    if settings.get('contact_jd_tdb') is not None:
        # Preserve every flyby; replace only the unforced final coast.
        count=len(old.get('encounters',[]))
        from system_ops_truncate import truncate
        kept_end=old['encounters'][-1]['exit_jd_tdb'] if count else old['start_jd_tdb']+.01/DAY
        if kept_end>=settings['contact_jd_tdb']-.01:raise ValueError('The last saved flyby is too late for that contact time; keep through an earlier flyby first')
        if kept_end<old['end_jd_tdb']-.002/DAY:
            prefix=Path(output)/'disposal_prefix'
            progress('Retaining every saved moon flyby and retargeting only the final coast...',phase='disposal_prefix')
            truncate(folder,prefix,count,q['id'],hashes)
            retimed_coast=dict(original_job=folder.name,original_hashes=hashes,original_end_jd_tdb=old['end_jd_tdb'],retained_flybys=count)
            folder=prefix;old,rows,hashes=read_parent(folder,q['id'])
    start=float(rows[-1,0]);initial=rows[-1,1:].copy()
    if settings.get('contact_jd_tdb') is not None:
        horizon=settings['contact_jd_tdb']-start
        if not .01<horizon<=3652.5:raise ValueError('Contact date must follow this saved tour end by 0.01 days to 10 years; keep through an earlier flyby if needed')
        options['duration_days']=horizon
        from disposal_date import plan as dated_plan
        tour=dated_plan(parent,start,initial,settings,horizon,cancel,progress)
        if retimed_coast:tour['disposal']['retimed_final_coast']=retimed_coast
    else:
        progress('Targeting a periapsis-lowering burn at the next apoapsis...',phase='disposal_targeting')
        tour=plan(parent,start,initial,settings,options['duration_days'],cancel)
    options['duration_days']=tour['arcs'][-1]['end']-start;options['correction_budget_scope']='additional_leg'
    options['max_total_correction_mps']=tour['correction_mps'];options['tour_objective']='lower_periapsis'
    for key in ('capture_periapsis_altitude_km','capture_apoapsis_km','capture_burn_cap_mps','prefer_low_inclination'):
        options[key]=old['options'][key]
    ids={str(e.get('moon_id')) for e in old.get('encounters',[])}
    moons=[m for m in usable_moons(parent) if m.get('group')=='main' or m['id'] in ids or m['id'] in options['moon_ids']]
    progress('Checking the disposal coast against JPL moons...',phase='disposal_moon_audit')
    state,sources=load(request['cache'],parent,moons,start,tour['arcs'][-1]['end'],progress,cancel,(old.get('source') or {}).get('ephemeris_sources'))
    set_reference(parent,old['start_jd_tdb'],options,state)
    source=dict(old.get('source') or {},ephemeris_sources=sources)
    report=write_extended(output,folder,old,rows,hashes,parent,start,initial,tour,moons,state,options,source,True,cancel)
    if not report['numerical_validation_passed'] or not report['passes_moon_altitude_floor']:raise ValueError('Disposal did not pass continuity or moon clearance checks')
    return report
