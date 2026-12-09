"""Calendar/JD itinerary and actual averaged-thrust on/off reporting."""
from pathlib import Path
import csv,html,math
import numpy as np
from scipy.interpolate import CubicHermiteSpline
from scipy.optimize import brentq
from ephemeris import AU,DAY,calendar,atomic_json
from low_thrust import ElectricVehicle,thrust_capacity

NOTE=('All calendar dates and Julian dates are TDB. ON means nonzero duty-averaged '
      'thrust in this simplified model, not individual engine switching or flight telemetry. '
      'Commands below 1e-12 of capacity are treated as numerical zero. Power-limited '
      'shutdowns are located on the independently replayed trajectory; switching dates '
      'are model estimates, not navigation accuracy.')

def _csv(path,rows,columns):
    with Path(path).open('w',newline='',encoding='utf-8') as f:
        writer=csv.DictWriter(f,fieldnames=columns);writer.writeheader();writer.writerows(rows)

def _epoch(date):
    return dict(jd_tdb=float(date),calendar_tdb=calendar(date))

def _table(rows,fields):
    esc=lambda x:html.escape(str(x))
    return '<table><thead><tr>'+''.join('<th>'+esc(label)+'</th>' for key,label in fields)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+esc(row.get(key,''))+'</td>' for key,label in fields)+'</tr>' for row in rows)+'</tbody></table>'

def write_electric_report(output,plan,options,report,histories,schedules):
    """Write one report format for both fixed and joint shooting solvers."""
    output=Path(output);nodes=plan['nodes'];launch=nodes[0]['periapsis_jd_tdb']
    v=ElectricVehicle(**options['vehicle']);p=v.vector();p[11]=0.
    intervals=[];commands=[];events=[]
    scope='connected_model' if report['feasible'] else 'diagnostic_replay_or_planned_boundary'
    def interval(a,b,state,leg,phase,reason,**extra):
        if b-a<1e-10:return
        row=dict(leg=leg,engine_state=state,phase=phase,reason=reason,start_jd_tdb=float(a),end_jd_tdb=float(b),start_calendar_tdb=calendar(a),end_calendar_tdb=calendar(b),duration_days=float(b-a))
        if intervals and all(intervals[-1][key]==row[key] for key in ['leg','engine_state','phase','reason']) and abs(intervals[-1]['end_jd_tdb']-a)<1e-8:
            intervals[-1].update(end_jd_tdb=float(b),end_calendar_tdb=calendar(b),duration_days=float(b-intervals[-1]['start_jd_tdb']))
        else:intervals.append(row)
    for i,((dates,states),legreport) in enumerate(zip(histories,report['legs'])):
        # Very short control intervals can round to the same absolute JD.
        # Keep one replay sample for interpolation without changing dynamics.
        if np.any(np.diff(dates)<-1e-8):raise ValueError('Replay dates run backwards')
        keep=np.r_[True,np.diff(dates)>1e-10];dates=np.asarray(dates)[keep];states=np.asarray(states)[keep]
        leg=i+1;left=nodes[i];right=nodes[i+1];start=float(dates[0]);end=float(dates[-1]);local=dates-start
        # Positions and their derivatives come from independent adaptive replay.
        trajectory=CubicHermiteSpline(local,states[:,:3],states[:,3:6]*DAY)
        def power_margin(t):
            radius=float(np.linalg.norm(trajectory(t-start)))/AU
            solar=v.array_power_1au_w*(1-v.array_degradation_per_year)**(max(0,t-launch)/365.25)/(radius*radius)
            return min(solar+v.constant_power_w,v.array_power_cap_w)-v.bus_power_w-v.minimum_ep_power_w
        legreport.update(start_jd_tdb=start,end_jd_tdb=end,start_calendar_tdb=calendar(start),end_calendar_tdb=calendar(end))
        atomic_json(output/f'leg_{leg:02d}_report.json',legreport)
        events.extend([dict(event='Cruise leg start',body=left['body'],leg=leg,**_epoch(start)),dict(event='Cruise leg end',body=right['body'],leg=leg,**_epoch(end))])
        patch_start=left['periapsis_jd_tdb'] if i==0 else left['entry_jd_tdb']
        interval(patch_start,start,'OFF',leg,'Planetary patch','Unpowered '+left['body']+' patch')
        for command in (s for s in schedules if s['leg']==leg):
            a=float(command['start_jd_tdb']);b=float(command['end_jd_tdb']);norm=float(command['capacity_fraction'])
            points=np.unique(np.r_[a,dates[(dates>a)&(dates<b)],b]);margins=[power_margin(t) for t in points]
            roots=[]
            if norm>1e-12 and v.thrust_limit_n>0 and v.duty_cycle>0:
                for aa,bb,fa,fb in zip(points,points[1:],margins,margins[1:]):
                    if fa*fb<0:roots.append(float(brentq(power_margin,aa,bb,xtol=1e-8)))
            breaks=sorted({a,b,*roots})
            for aa,bb in zip(breaks,breaks[1:]):
                mid=(aa+bb)/2;radius=np.linalg.norm(trajectory(mid-start))/AU
                capacity=float(thrust_capacity(radius,mid-launch,p));on=norm>1e-12 and capacity>0
                reason='Averaged thrust applied' if on else 'Zero thrust command' if norm<=1e-12 else ('Insufficient electrical power or disabled hardware' if v.constant_power_w else 'Insufficient solar power or disabled hardware')
                interval(aa,bb,'ON' if on else 'OFF',leg,'Solar cruise',reason)
                row=dict(command);row.update(start_jd_tdb=aa,end_jd_tdb=bb,start_calendar_tdb=calendar(aa),end_calendar_tdb=calendar(bb),duration_days=bb-aa,engine_state='ON' if on else 'OFF',reason=reason,midpoint_thrust_n=capacity*norm)
                commands.append(row)
        if i==len(nodes)-2:
            interval(end,right['periapsis_jd_tdb'],'OFF',leg,'Planetary patch','Unpowered '+right['body']+' arrival patch')
    for i,node in enumerate(nodes):
        kind='Launch periapsis' if i==0 else 'Arrival periapsis' if i==len(nodes)-1 else 'Flyby periapsis'
        events.append(dict(event=kind,body=node['body'],leg=min(i+1,len(nodes)-1),altitude_km=node.get('altitude_km'),vinf_kms=node['vinf_kms'],**_epoch(node['periapsis_jd_tdb'])))
    cutoff=options.get('cutoff_jd_tdb')
    if cutoff is not None and launch<=cutoff<=nodes[-1]['periapsis_jd_tdb']:
        events.append(dict(event='Electric thrust cutoff' if v.constant_power_w else 'SEP cutoff',body='',leg='',**_epoch(cutoff)))
    last='OFF'
    for row in intervals:
        if row['engine_state']!=last:
            events.append(dict(event='Engine ON' if row['engine_state']=='ON' else 'Engine OFF',body='',leg=row['leg'],**_epoch(row['start_jd_tdb'])))
            last=row['engine_state']
    if last=='ON' and intervals:events.append(dict(event='Engine OFF at replay end',body='',leg=intervals[-1]['leg'],**_epoch(intervals[-1]['end_jd_tdb'])))
    events.sort(key=lambda q:q['jd_tdb'])
    report.update(calendar_scale='TDB',timeline_scope=scope,schedule_note=NOTE,events=events,propulsion_timeline=intervals,
        thrust_on_days=sum(r['duration_days'] for r in intervals if r['engine_state']=='ON'),
        thrust_off_days=sum(r['duration_days'] for r in intervals if r['engine_state']=='OFF'))
    atomic_json(output/'electric_report.json',report)
    atomic_json(output/'mission_events.json',events)
    _csv(output/'mission_events.csv',[dict(event=r['event'],body=r['body'],leg=r['leg'],calendar_tdb=r['calendar_tdb'],jd_tdb=r['jd_tdb'],altitude_km=r.get('altitude_km',''),vinf_kms=r.get('vinf_kms','')) for r in events],['event','body','leg','calendar_tdb','jd_tdb','altitude_km','vinf_kms'])
    _csv(output/'propulsion_timeline.csv',intervals,['leg','engine_state','phase','reason','start_calendar_tdb','start_jd_tdb','end_calendar_tdb','end_jd_tdb','duration_days'])
    columns=['leg','start_calendar_tdb','start_jd_tdb','end_calendar_tdb','end_jd_tdb','duration_days','engine_state','reason','capacity_fraction','ux','uy','uz','midpoint_thrust_n']
    _csv(output/'thrust_schedule.csv',commands,columns)
    peri=[r for r in events if 'periapsis' in r['event']]
    fields=[('event','Event'),('body','Body'),('calendar_tdb','Calendar TDB'),('jd_tdb','Julian date TDB'),('altitude_km','Altitude km'),('vinf_kms','V-infinity km/s')]
    thrustfields=[('leg','Leg'),('engine_state','Engine'),('start_calendar_tdb','Start TDB'),('start_jd_tdb','Start JD TDB'),('end_calendar_tdb','End TDB'),('end_jd_tdb','End JD TDB'),('duration_days','Days'),('reason','Reason')]
    legfields=[('from_body','From'),('to_body','To'),('start_calendar_tdb','Cruise start TDB'),('start_jd_tdb','Start JD TDB'),('end_calendar_tdb','Cruise end TDB'),('end_jd_tdb','End JD TDB'),('propellant_kg','Xenon kg'),('integrated_thrust_delta_v_kms','Thrust delta-v km/s')]
    title=html.escape(plan['name']);status='CONNECTED within the reduced model' if report['feasible'] else 'NOT CONNECTED: diagnostic replay and planned boundaries only'
    power=report.get('power_model',{});capture=report.get('capture_estimate',{})
    model_summary=html.escape(str(power.get('mode','solar')))+' electric; constant electrical output '+format(v.constant_power_w/1000,'.2f')+' kWe. '+html.escape(power.get('note',''))
    if capture.get('available'):model_summary+=' Estimated circular capture: '+format(capture['delta_v_kms']*1000,'.1f')+' m/s (separate chemical burn; not applied).'
    document='<!doctype html><html lang="en"><meta charset="utf-8"><title>'+title+'</title><style>body{font:16px system-ui;margin:2rem;color:#17202a}table{border-collapse:collapse;width:100%;font-size:13px;margin-bottom:2rem}th,td{border:1px solid #aab;padding:.5rem;text-align:left}th{background:#eef}h1{font-size:26px}@media print{body{margin:0}tr{break-inside:avoid}}</style><h1>'+title+'</h1><p>'+html.escape(status)+'</p><p>'+html.escape(NOTE)+'</p><p>'+html.escape(plan.get('source_note',''))+'</p><p>Initial mass: '+str(report['initial_mass_kg'])+' kg; xenon: '+format(report['propellant_kg'],'.3f')+' kg; C3: '+format(report['launch_c3_km2_s2'],'.3f')+' km²/s². Engine ON: '+format(report['thrust_on_days'],'.3f')+' days; OFF: '+format(report['thrust_off_days'],'.3f')+' days.</p><h2>Encounter itinerary</h2>'+_table(peri,fields)+'<h2>Cruise legs</h2>'+_table(report['legs'],legfields)+'<h2>Engine ON / OFF timeline</h2>'+_table(intervals,thrustfields)+'<h2>All events</h2>'+_table(events,fields)+'<p>Detailed command intervals and thrust directions: thrust_schedule.csv. The timeline does not change the computed trajectory. Chemical capture and higher-fidelity mission validation are excluded.</p></html>'
    (output/'electric_report.html').write_text(document,encoding='utf-8')
    return report
