"""Audit a stopped on-disk tour into a separate, resumable saved branch.

Reconstruct parent coasts and finite moon conics from saved six-states, then
compare them with the saved samples. An incomplete report alone never grants
export/continuation eligibility. The original job remains untouched.
"""
import copy
import hashlib
import json
from pathlib import Path
import shutil
import time
import numpy as np
from ephemeris import BODIES,DAY,atomic_json,calendar


def recover(folder,output,cache,progress=lambda *a,**k:None,cancel=lambda:False):
    from system_ops import coast_arc,orbit_elements,close_approaches,_safe_parent,_PARENT_AUDIT,usable_moons
    from system_ops_limits import audit as audit_limits
    from system_ops_ephemerides import load
    from moon_flyby_bridge import propagate
    folder=Path(folder).resolve();output=Path(output).resolve()
    if output==folder or output.exists():raise ValueError('Recover into a new, separate job folder')
    old=json.loads((folder/'report.json').read_text(encoding='utf-8'))
    status=json.loads((folder/'status.json').read_text(encoding='utf-8'))
    if status.get('state') not in ('stopped','failed'):raise ValueError('Stop the original worker before recovering its files')
    if old.get('complete') or not old.get('numerical_validation_passed'):raise ValueError('Recovery needs an incomplete connected saved tour')
    expected=old.get('source_candidate_sha256')
    if expected and hashlib.sha256((folder/'source_candidate.json').read_bytes()).hexdigest()!=expected:
        raise ValueError('The source candidate changed after the partial tour was saved')
    preview=json.loads((folder/'preview.json').read_text(encoding='utf-8'))
    rows=np.loadtxt(folder/'trajectory.csv',delimiter=',',skiprows=1,ndmin=2)
    if rows.shape[1]!=7 or len(rows)<2 or not np.isfinite(rows).all() or np.any(np.diff(rows[:,0])<=0):raise ValueError('Invalid saved trajectory samples')
    events=old.get('encounters',[])
    cut=max((e.get('exit_jd_tdb',e['julian_date_tdb']) for e in events),default=old['end_jd_tdb'])
    if not rows[0,0]<cut<=rows[-1,0]+1e-9:raise ValueError('Saved encounter end is outside the trajectory')
    parent=old['parent'];mu=BODIES[parent][1];options=copy.deepcopy(old['options'])
    names=set((old.get('source') or {}).get('moons_checked',[]))|{e['body'] for e in events}
    moons=[m for m in usable_moons(parent) if m['name'] in names]
    if names-{m['name'] for m in moons}:raise ValueError('Missing gravity/radius model for a saved moon')
    progress('Reading the exact JPL sources used by the stopped tour...',phase='recovery_ephemerides')
    moon_state,sources=load(cache,parent,moons,old['start_jd_tdb'],cut,progress,cancel,(old.get('source') or {}).get('ephemeris_sources')) if moons else (None,{})
    arcs=[];errors=[]
    for path in preview['paths']:
        a=path['start_jd_tdb'];b=min(cut,path['end_jd_tdb'])
        if a>=cut or b<=a:continue
        inside=np.flatnonzero((rows[:,0]>=a)&(rows[:,0]<=b))
        if not len(inside):raise ValueError('No saved six-state inside a preview arc')
        if path['kind']=='coast':
            # Prefer a sample strictly after the boundary impulse bracket.
            index=next((i for i in inside if rows[i,0]>a+.02/DAY),inside[0])
            y=propagate(rows[index,1:],(a-rows[index,0])*DAY,mu)
            arc=coast_arc(a,b,y,mu)
        elif path['kind']=='moon':
            name=path['body'];moon=next(m for m in moons if m['name']==name)
            event=next(e for e in events if e['body']==name and a<=e['julian_date_tdb']<=b)
            epoch=event['julian_date_tdb'];local=np.asarray(event['state_km_kms'])-moon_state(name,epoch)
            def state(t,name=name,epoch=epoch,local=local,gm=moon['gm']):
                return moon_state(name,t)+propagate(local,(t-epoch)*DAY,gm)
            arc=dict(start=a,end=b,state=state,kind='moon',body=name,gm=moon['gm'],center=name,peri=epoch,peri_radius=np.linalg.norm(local[:3]))
        else:raise ValueError('Unsupported saved arc kind: '+str(path['kind']))
        for i in inside[np.unique(np.linspace(0,len(inside)-1,min(9,len(inside)),dtype=int))]:
            error=arc['state'](rows[i,0])-rows[i,1:]
            errors.append((float(np.linalg.norm(error[:3])),float(np.linalg.norm(error[3:])*1000)))
        arcs.append(arc)
    if not arcs or max(e[0] for e in errors)>.1 or max(e[1] for e in errors)>.001:
        raise ValueError('Reconstructed conics do not reproduce the stopped trajectory six-states')
    progress('Checking all retained flybys and planet/moon clearances...',phase='retained_tour_audit')
    _PARENT_AUDIT[0]=parent
    clearances=close_approaches(arcs,moons,moon_state,options['min_moon_altitude_km'],cancel)
    if any(e['altitude_km']<options['min_moon_altitude_km']-.001 for e in clearances) or not all(_safe_parent(a,parent) for a in arcs):
        raise ValueError('Recovered trajectory failed planet/moon clearance checks')
    # Extension limits apply only to the new leg, not retroactively to history.
    beginning=old.get('leg_limits',{}).get('start_jd_tdb',old['start_jd_tdb'])
    limits=audit_limits([a for a in arcs if a['end']>=beginning and a['start']>=beginning-1e-9],parent,options)
    if not limits['passed']:raise ValueError('Recovered trajectory exceeds the saved hard orbit limits')
    output.mkdir(parents=True)
    for name in ('source_candidate.json','source_config.json','attempts.json','burns.csv','encounters.csv'):
        if (folder/name).is_file():shutil.copy2(folder/name,output/name)
    kept=rows[rows[:,0]<cut-1e-11]
    kept=np.vstack([kept,np.r_[cut,arcs[-1]['state'](cut)]])
    for name,delimiter in [('trajectory.csv',','),('trajectory.xyzv',' ')]:
        with (output/name).open('w',encoding='utf-8') as stream:
            stream.write('julian_date_tdb,x_km,y_km,z_km,vx_kms,vy_kms,vz_kms\n' if delimiter==',' else '# '+old['frame']+'\n')
            for row in kept:stream.write(delimiter.join([f'{row[0]:.12f}']+[f'{v:.10f}' for v in row[1:]])+'\n')
    report=copy.deepcopy(old);final=orbit_elements(kept[-1,1:],mu,np.asarray(old['inclination_reference']['pole_vector']))
    report.update(complete=True,end_jd_tdb=cut,total_duration_days=cut-old['start_jd_tdb'],final_orbit=final,
        final_inclination_deg=final['inclination_deg'],final_apoapsis_km=final['apoapsis_km'],moon_clearances=clearances,
        no_moon_impacts=True,passes_moon_altitude_floor=True,passes_planet_floor=True,numerical_validation_passed=True,
        recovery=dict(parent_job=folder.name,original_unchanged=True,conic_sample_position_error_km=max(e[0] for e in errors),conic_sample_velocity_error_mps=max(e[1] for e in errors),unused_final_coast_removed=True),
        message=f'Recovered {len(events)} saved flybys through {calendar(cut)}; continuity and clearance checks passed. Original stopped study preserved.')
    report['leg_limits']=dict(limits,start_jd_tdb=beginning,end_jd_tdb=cut)
    paths=[]
    for path,arc in zip([p for p in preview['paths'] if p['start_jd_tdb']<cut],arcs):
        p=copy.deepcopy(path);mask=np.flatnonzero((kept[:,0]>=arc['start'])&(kept[:,0]<=arc['end']));indices=mask[np.unique(np.linspace(0,len(mask)-1,min(1500,len(mask)),dtype=int))]
        p.update(end_jd_tdb=arc['end'],points=kept[indices,1:4].tolist(),dates_jd_tdb=kept[indices,0].tolist());paths.append(p)
    preview.update(paths=paths,end_jd_tdb=cut,complete=True)
    atomic_json(output/'preview.json',preview);atomic_json(output/'report.json',report)
    atomic_json(output/'request.json',dict(operation='recover_stopped_tour',parent_job=folder.name,source_candidate_id=(old.get('source') or {}).get('candidate_id')))
    atomic_json(output/'status.json',dict(state='finished',phase='complete',message=report['message'],started_unix=time.time(),updated_unix=time.time(),elapsed_seconds=0))
    return report
