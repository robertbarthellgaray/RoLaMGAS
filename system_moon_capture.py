"""Offer and execute a separately confirmed circular insertion at a real flyby."""
from pathlib import Path
import copy,json,math
import numpy as np
from ephemeris import BODIES,DAY,atomic_json,calendar


def opportunity(report,moons,options):
    if report.get('moon_capture',{}).get('completed'):return None
    choices=[];priority=options.get('priority_moon_id') or options.get('focus_moon_id')
    by_id={str(m['id']):m for m in moons}
    for index,e in enumerate(report.get('encounters',[])):
        moon=by_id.get(str(e.get('moon_id')))
        if not moon or moon.get('gm',0)<=0 or e.get('kind')!='moon_assist' or (priority and str(moon['id'])!=priority):continue
        vinf=e.get('vinf_in_kms');alt=e.get('altitude_km')
        if vinf is None or alt is None or not e.get('state_km_kms'):continue
        radius=moon['radius_km']+alt;dv=(math.sqrt(vinf*vinf+2*moon['gm']/radius)-math.sqrt(moon['gm']/radius))*1000
        spent=sum(b['magnitude_mps'] for b in report.get('burns',[]) if b['julian_date_tdb']<=e['julian_date_tdb'])
        fraction=1-math.exp(-(spent+dv)/(9.80665*options['chemical_isp_seconds']))
        if dv<=options['moon_capture_max_burn_mps'] and fraction<=options['max_propellant_fraction']:
            choices.append(dict(event_index=index,moon=moon['name'],moon_id=str(moon['id']),julian_date_tdb=e['julian_date_tdb'],
                date=e['date'],altitude_km=alt,insertion_mps=dv,system_spent_before_insertion_mps=spent,
                required_propellant_fraction=fraction,required_propellant_kg=fraction*options['wet_mass_kg'],
                wet_mass_kg=options['wet_mass_kg'],isp_seconds=options['chemical_isp_seconds'],executed=False))
    return min(choices,key=lambda p:p['insertion_mps']+p['system_spent_before_insertion_mps']) if choices else None


def run(request,output,progress,cancel):
    from system_ops_continuation import read_parent
    from system_ops import normalize_options,usable_moons,write_solution,orbit_elements,_PARENT_AUDIT
    from system_ops_ephemerides import load
    from scipy.interpolate import CubicHermiteSpline
    from scipy.integrate import solve_ivp
    from dynamics import kepler
    folder=Path(request['capture_moon_folder']);old,rows,_=read_parent(folder,request['source_candidate_id'])
    selection=request['capture_moon_options'];index=selection['event_index'];parent=old['parent'];_PARENT_AUDIT[0]=parent
    opts=normalize_options(request.get('options',old['options']),parent)
    # Capture changes the local velocity, not the meaning of historical angles.
    # Browser requests need not contain the saved private reference-pole fields.
    opts['_reference_pole']=old['inclination_reference']['pole_vector']
    opts['_reference_name']=old['inclination_reference']['name']
    available=usable_moons(parent);offer=opportunity(old,available,opts)
    # Revalidate precisely the offered encounter; a superseded plan cannot be inserted.
    if offer is None or offer['event_index']!=index:raise ValueError('The selected insertion is no longer within the chosen burn/propellant caps')
    epoch=offer['julian_date_tdb'];event=copy.deepcopy(old['encounters'][index]);moon=next(m for m in available if str(m['id'])==offer['moon_id'])
    duration=max(.01,old['end_jd_tdb']-epoch);end=epoch+duration
    progress('Loading cached moon states for the confirmed insertion…',phase='moon_capture')
    moons=[m for m in available if m['group']=='main' or m['id'] in opts['moon_ids']]
    states,sources=load(request['cache'],parent,moons,old['start_jd_tdb'],end,progress,cancel,(old.get('source') or {}).get('ephemeris_sources'))
    curve=CubicHermiteSpline((rows[:,0]-epoch)*DAY,rows[:,1:4],rows[:,4:7],extrapolate=False)
    incoming=np.r_[curve(0.),curve(0.,1)];center=np.asarray(states(moon['name'],epoch));local=incoming-center
    radius=np.linalg.norm(local[:3]);tangent=local[3:]-local[:3]*float(local[:3]@local[3:])/(radius*radius)
    if np.linalg.norm(tangent)<1e-8:raise ValueError('Cannot define the moon capture plane')
    outgoing=np.r_[local[:3],math.sqrt(moon['gm']/radius)*tangent/np.linalg.norm(tangent)]
    dv=outgoing[3:]-local[3:];cost=float(np.linalg.norm(dv)*1000)
    if abs(radius-moon['radius_km']-offer['altitude_km'])>.1:raise ValueError('Saved exact moon-periapsis state does not match the proposed insertion altitude')
    spent=offer['system_spent_before_insertion_mps'];fraction=1-math.exp(-(spent+cost)/(9.80665*opts['chemical_isp_seconds']))
    if cost>opts['moon_capture_max_burn_mps']+1e-6 or fraction>opts['max_propellant_fraction']+1e-10:raise ValueError('Actual insertion exceeds the selected burn/propellant cap')
    period=2*math.pi*math.sqrt(radius**3/moon['gm'])
    def rhs(t,y):return np.r_[y[3:],-moon['gm']*y[:3]/np.linalg.norm(y[:3])**3]
    check=solve_ivp(rhs,[0,period],outgoing,method='DOP853',rtol=2e-12,atol=1e-9)
    endpoint=np.r_[*kepler(outgoing[:3],outgoing[3:],period,moon['gm'])]
    error=float(np.linalg.norm(check.y[:3,-1]-endpoint[:3]))
    if not check.success or error>.001:raise ValueError('Independent circular-insertion replay failed')
    arcs=[]
    for p in json.loads((folder/'preview.json').read_text(encoding='utf-8'))['paths']:
        start=p['start_jd_tdb'];stop=min(epoch,p['end_jd_tdb'])
        if stop<=start:continue
        def value(t,start=start):
            for burn in old['burns']:
                if abs(t-burn['julian_date_tdb'])*DAY<1e-5:
                    key='outgoing_state_km_kms' if abs(t-start)*DAY<1e-5 else 'incoming_state_km_kms'
                    if burn.get(key) is not None:return np.asarray(burn[key])
            return np.r_[curve((t-epoch)*DAY),curve((t-epoch)*DAY,1)]
        arc=dict(start=start,end=stop,state=value,kind=p['kind'],body=p.get('body',parent))
        if arc['kind']=='moon':
            e=next((e for e in old['encounters'][:index+1] if e['body']==arc['body'] and start<=e['julian_date_tdb']<=p['end_jd_tdb']),None)
            if e is None:raise ValueError('Historical moon arc lacks an exact encounter')
            m=next(m for m in moons if m['name']==e['body']);arc.update(peri=e['julian_date_tdb'],peri_radius=m['radius_km']+e['altitude_km'])
        arcs.append(arc)
    def captured(t):return np.asarray(states(moon['name'],t))+np.r_[*kepler(outgoing[:3],outgoing[3:],(t-epoch)*DAY,moon['gm'])]
    arcs.append(dict(start=epoch,end=end,state=captured,kind='moon',body=moon['name'],peri=epoch,peri_radius=radius))
    burns=copy.deepcopy([b for b in old['burns'] if b['kind']!='planet_capture' and b['julian_date_tdb']<epoch])
    burns.append(dict(kind='moon_capture',body=moon['name'],date=calendar(epoch),julian_date_tdb=epoch,position_km=incoming[:3].tolist(),
        delta_v_kms=dv.tolist(),delta_v_mps=(dv*1000).tolist(),magnitude_mps=cost,magnitude_kms=cost/1000,
        incoming_state_km_kms=incoming.tolist(),outgoing_state_km_kms=captured(epoch).tolist()))
    capture=next(b for b in old['burns'] if b['kind']=='planet_capture')
    event.update(exit_jd_tdb=epoch,after_orbit=orbit_elements(captured(epoch),BODIES[parent][1],np.asarray(opts['_reference_pole'])))
    tour=dict(arcs=arcs,burns=burns,encounters=copy.deepcopy(old['encounters'][:index])+[event],attempts=[],counters={},correction_mps=sum(b['magnitude_mps'] for b in burns))
    source=dict(old.get('source') or {},ephemeris_sources=sources)
    report=write_solution(output,parent,old['start_jd_tdb'],rows[0,1:],capture,tour,moons,states,opts,source,True,cancel)
    report.update(moon_capture=dict(completed=True,moon=moon['name'],moon_id=moon['id'],date=calendar(epoch),julian_date_tdb=epoch,
        altitude_km=radius-moon['radius_km'],magnitude_mps=cost,period_hours=period/3600,independent_endpoint_error_km=error,parent_job=folder.name),
        message='Confirmed circular insertion at '+moon['name']+'. Later planned flybys were removed; original tour preserved.')
    report['moon_capture_opportunity']=None;atomic_json(Path(output)/'report.json',report)
    return report
