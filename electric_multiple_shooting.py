"""Sparse simultaneous finite-thrust shooting with shared physical flyby nodes."""
from dataclasses import replace
from pathlib import Path
import json,math,time
import numpy as np
from numba import njit
from scipy.optimize import least_squares
from scipy.sparse import lil_matrix
from ephemeris import AU,DAY,MU_SUN,BODIES,atomic_json
from dynamics import kepler
from low_thrust import ElectricVehicle,initial_state,_propagate,integrate_adaptive
from electric_propulsion import node_from_peri,unit,MODEL,plot_result,planet_patch_dates,electric_parameters,power_description,capture_estimate

@njit(cache=True)
def batch_propagate(starts,t0,t1,controls,p,step,mu):
    ends=np.empty_like(starts);minimum=np.empty(len(starts))
    for i in range(len(starts)):
        y=np.empty(8);y[:7]=starts[i];y[7]=0.
        state,r,_=_propagate(y,np.array([t0[i],t1[i]]),controls[i:i+1],p,step,mu)
        ends[i]=state[:7];minimum[i]=r
    return ends,minimum

def tangent_axes(a):
    q=np.cross(a,[0.,0.,1.])
    if np.linalg.norm(q)<1e-6:q=np.cross(a,[0.,1.,0.])
    q=unit(q);return q,np.cross(a,q)

def encode_nodes(nodes,ep):
    values=[];lower=[];upper=[];slices=[]
    for i,n in enumerate(nodes):
        body=n['body'];mu=electric_parameters(body)[1];radius=electric_parameters(body)[2];rp=radius+n['altitude_km'];speed=n['vinf_kms'];out=i==0
        a=unit(n['outgoing_vinf_kms'] if out else n['incoming_vinf_kms']);q,w=tangent_axes(a);alpha=math.asin(1/(1+rp*speed*speed/mu)) if mu else 0.;p=unit(n['peri_r_km'])
        side=(p+(math.sin(alpha)*a if out else -math.sin(alpha)*a))/math.cos(alpha);phi=math.atan2(side@w,side@q)
        lon=math.atan2(a[1],a[0]);lat=math.asin(a[2]);offset=len(values)
        if i==0:
            vals=[lon,lat,phi];lo=[lon-math.pi,-1.4,phi-math.pi];hi=[lon+math.pi,1.4,phi+math.pi]
        elif i==len(nodes)-1:
            vals=[speed,lon,lat,phi];lo=[.0001,lon-math.pi,-1.4,phi-math.pi];hi=[30,lon+math.pi,1.4,phi+math.pi]
        else:
            vals=[speed,lon,lat,math.log(n['altitude_km']),phi];floor=100. if body=='Mercury' else 200.
            lo=[.3,lon-math.pi,-1.4,math.log(floor),phi-math.pi];hi=[25,lon+math.pi,1.4,math.log(max(floor+1,.3*n['soi_radius_km']-radius)),phi+math.pi]
        values.extend(vals);lower.extend(lo);upper.extend(hi);slices.append(slice(offset,len(values)))
    return np.array(values),np.array(lower),np.array(upper),slices

def decode_nodes(z,reference,slices,ep):
    result=[]
    for i,n in enumerate(reference):
        values=z[slices[i]];body=n['body'];mu=electric_parameters(body)[1];radius=electric_parameters(body)[2]
        if i==0:lon,lat,phi=values;speed=n['vinf_kms'];rp=radius+n['altitude_km']
        elif i==len(reference)-1:speed,lon,lat,phi=values;rp=radius+n['altitude_km']
        else:speed,lon,lat,alt,phi=values;rp=radius+math.exp(alt)
        a=np.array([math.cos(lat)*math.cos(lon),math.cos(lat)*math.sin(lon),math.sin(lat)]);q,w=tangent_axes(a);side=math.cos(phi)*q+math.sin(phi)*w
        alpha=math.asin(1/(1+rp*speed*speed/mu)) if mu else 0.;p=(-1 if i==0 else 1)*math.sin(alpha)*a+math.cos(alpha)*side
        t=math.cos(alpha)*a+(1 if i==0 else -1)*math.sin(alpha)*side
        result.append(node_from_peri(body,n['periapsis_jd_tdb'],rp*p,math.sqrt(speed*speed+2*mu/rp)*t,ep,n['kind']))
    return result

def solve_joint(plan,options,output,ep,progress=lambda **k:None,finalize=True):
    if options.get('thrust_windows_fraction') is not None:raise ValueError('Explicit thrust/coast windows require fixed shooting or a launch-window search; joint shooting does not support this constraint yet')
    output=Path(output);output.mkdir(parents=True,exist_ok=True);reference=plan['nodes'];vehicle=ElectricVehicle(**options['vehicle']);launch=reference[0]['periapsis_jd_tdb'];p=vehicle.vector();p[11]=0.
    for file in ['trajectory.csv','trajectory.xyzv']:(output/file).unlink(missing_ok=True)
    z,lo,hi,node_slices=encode_nodes(reference,ep);node_count=len(z);phase=[];active=[];phase_slices=[];total=0
    for i,(a,b) in enumerate(zip(reference,reference[1:])):
        duration=b['entry_jd_tdb']-a['exit_jd_tdb'];coast=min(options['coast_days'],duration*.1);last=b['entry_jd_tdb']-coast
        if options['cutoff_jd_tdb'] is not None:last=min(last,options['cutoff_jd_tdb'])
        length=max(0,last-a['exit_jd_tdb']-coast);n=max(4,int(math.ceil(length/options['segment_days']))) if length>0 else 0
        count=n+2 if n else 1;phase.append(dict(n=n,coast=coast,index=i));phase_slices.append(slice(total,total+count));total+=count
        active.extend([False]+[True]*n+[False] if n else [False])
    active=np.array(active);control_indices=np.flatnonzero(active);control_lookup={j:i for i,j in enumerate(control_indices)}
    state_start=node_count;control_start=state_start+7*total;nvars=control_start+3*len(control_indices)
    scales=np.array([1e-3]*3+[1e-4]*3+[.01])
    def edges_for(nodes):
        starts=[];ends=[]
        for row,s in zip(phase,phase_slices):
            i=row['index'];a=nodes[i]['exit_jd_tdb'];b=nodes[i+1]['entry_jd_tdb'];coast=row['coast'];n=row['n']
            last=b-coast
            if options['cutoff_jd_tdb'] is not None:last=min(last,options['cutoff_jd_tdb'])
            if n:
                knots=np.r_[a,np.linspace(a+coast,last,n+1),b]
            else:knots=np.array([a,b])
            if np.min(np.diff(knots))<=0:raise ValueError('Invalid joint shooting phase durations')
            starts.extend(knots[:-1]-launch);ends.extend(knots[1:]-launch)
        return np.array(starts),np.array(ends)
    nodes=decode_nodes(z,reference,node_slices,ep);t0,t1=edges_for(nodes);states=[]
    segments=plan.get('impulsive_seed',{}).get('segments',[])
    reference_spline=None
    if plan.get('reference_samples'):
        from scipy.interpolate import CubicHermiteSpline
        rows=sorted(plan['reference_samples'],key=lambda s:s['jd_tdb']);tt=np.array([s['jd_tdb'] for s in rows]);yy=np.array([s['state_km_kms'] for s in rows])
        reference_spline=CubicHermiteSpline(tt-launch,yy[:,:3]/AU,yy[:,3:]*DAY/AU,extrapolate=False)
    for j,t in enumerate(t1+launch):
        if reference_spline is not None and reference_spline.x[0]<=t-launch<=reference_spline.x[-1]:
            state=np.r_[reference_spline(t-launch),reference_spline(t-launch,1),1.]
        elif segments:
            s=next((s for s in reversed(segments) if s['start_jd']<=t),segments[0]);rr,vv=kepler(np.array(s['r']),np.array(s['v']),(t-s['start_jd'])*DAY);state=np.r_[rr/AU,vv*DAY/AU,1.]
        else:
            i=next(k for k,s in enumerate(phase_slices) if s.start<=j<s.stop);a=nodes[i];rr,vv=kepler(np.array(a['exit_state_km_kms'][:3]),np.array(a['exit_state_km_kms'][3:]),(t-a['exit_jd_tdb'])*DAY);state=np.r_[rr/AU,vv*DAY/AU,1.]
        state[6]=1-.08*(t-launch)/(reference[-1]['periapsis_jd_tdb']-launch);states.append(state)
    x=np.r_[z,np.array(states).reshape(-1),np.zeros(3*len(control_indices))]
    if reference_spline is not None:
        # Infer a bounded average thrust only to initialize the optimizer. This
        # is not a claim that finite-differenced JPL states are pure SEP telemetry.
        for j in control_indices:
            if not reference_spline.x[0]<=t0[j]<=reference_spline.x[-1]:continue
            start=np.r_[reference_spline(t0[j]),reference_spline(t0[j],1),states[j][6]]
            target=np.array(states[j]);initial=np.r_[start,0.];edge=np.array([t0[j],t1[j]])
            base,_,_=_propagate(initial,edge,np.zeros((1,3)),p,options['step_days'],MU_SUN*DAY**2/AU**3)
            matrix=[]
            for k in range(3):
                cmd=np.zeros((1,3));cmd[0,k]=.03;plus,_,_=_propagate(initial,edge,cmd,p,options['step_days'],MU_SUN*DAY**2/AU**3)
                matrix.append((plus[:6]-base[:6])/scales[:6]/.03)
            command=np.linalg.lstsq(np.array(matrix).T,(target[:6]-base[:6])/scales[:6],rcond=1e-9)[0]
            command/=max(1,np.linalg.norm(command)/.85)
            command/=math.sqrt(max(1e-6,1-float(command@command)))
            x[control_start+3*control_lookup[j]:control_start+3*control_lookup[j]+3]=command
    lower=np.r_[lo,np.tile([-100]*3+[-2]*3+[vehicle.minimum_mass_kg/vehicle.initial_mass_kg],total),np.full(3*len(control_indices),-8.)]
    upper=np.r_[hi,np.tile([100]*3+[2]*3+[1.],total),np.full(3*len(control_indices),8.)]
    x=np.clip(x,lower+1e-9,upper-1e-9)
    warm=plan.get('joint_initial_variables') or options.get('joint_initial_variables')
    if warm is not None and np.asarray(warm).shape==x.shape and np.isfinite(warm).all():x=np.clip(warm,lower+1e-9,upper-1e-9)
    nres=7*total+6*len(phase)+total+1
    sparsity=lil_matrix((nres,nvars),dtype=int)
    for i,s in enumerate(phase_slices):
        nodal=list(range(node_slices[i].start,node_slices[i].stop))+list(range(node_slices[i+1].start,node_slices[i+1].stop))
        for j in range(s.start,s.stop):
            columns=nodal+list(range(state_start+7*j,state_start+7*j+7))
            if j>s.start:columns+=list(range(state_start+7*(j-1),state_start+7*j))
            elif i:columns.append(state_start+7*(phase_slices[i-1].stop-1)+6)
            if j in control_lookup:columns+=list(range(control_start+3*control_lookup[j],control_start+3*control_lookup[j]+3))
            sparsity[7*j:7*j+7,columns]=1;sparsity[7*total+6*len(phase)+j,columns]=1
        sparsity[7*total+6*i:7*total+6*i+6,list(range(state_start+7*(s.stop-1),state_start+7*(s.stop-1)+6))+nodal]=1
    sparsity[-1,state_start+7*(total-1)+6]=1
    evaluations=0;last_notice=0.;best=[float('inf'),x.copy()]
    def unpack(values):
        nodes=decode_nodes(values[:node_count],reference,node_slices,ep);times0,times1=edges_for(nodes);ends=values[state_start:control_start].reshape((-1,7));starts=np.empty_like(ends);controls=np.zeros((total,3))
        command=values[control_start:].reshape((-1,3));controls[control_indices]=command/np.sqrt(1+np.sum(command*command,axis=1))[:,None]
        for i,s in enumerate(phase_slices):
            starts[s.start]=initial_state(nodes[i]['exit_state_km_kms'],vehicle)[:7];starts[s.start,6]=1. if i==0 else ends[phase_slices[i-1].stop-1,6]
            starts[s.start+1:s.stop]=ends[s.start:s.stop-1]
        return nodes,times0,times1,starts,ends,controls
    def residual(values):
        nonlocal evaluations,last_notice
        evaluations+=1;nodes,a,b,starts,ends,u=unpack(values)
        predicted,radii=batch_propagate(starts,a,b,u,p,options['step_days'],MU_SUN*DAY**2/AU**3)
        continuity=((predicted-ends)/scales).reshape(-1);target=[]
        for i,s in enumerate(phase_slices):target.extend((ends[s.stop-1,:6]-initial_state(nodes[i+1]['entry_state_km_kms'],vehicle)[:6])/scales[:6])
        result=np.r_[continuity,target,100*np.maximum(0,vehicle.minimum_solar_radius_au-radii),.00001*(1-ends[-1,6])]
        norm=np.linalg.norm(result)
        if norm<best[0]:best[:]=[norm,values.copy()]
        if time.monotonic()-last_notice>3:
            progress(message=f'Joint shooting: {evaluations} evaluations; scaled continuity {norm:.5g}',evaluations=evaluations,scaled_endpoint_error=float(norm));last_notice=time.monotonic()
            atomic_json(output/'joint_checkpoint.json',dict(variables=best[1].tolist(),scaled_defect=float(best[0]),evaluations=evaluations,note='Optimizer checkpoint only; not a validated integrated trajectory.'))
        return result
    progress(message=f'Jointly solving {len(phase)} cruise legs, {total} shooting intervals, and shared flyby geometry')
    fit=least_squares(residual,x,bounds=(lower,upper),jac_sparsity=sparsity.tocsr(),method='trf',tr_solver='lsmr',x_scale='jac',max_nfev=options['maxiter'],ftol=1e-10,xtol=1e-11,gtol=1e-10,diff_step=2e-6,
       tr_options=dict(atol=1e-8,btol=1e-8,maxiter=500))
    chosen=fit.x if np.linalg.norm(residual(fit.x))<=best[0]*(1+1e-8) else best[1]
    nodes,a,b,starts,ends,u=unpack(chosen);atomic_json(output/'joint_solution.json',dict(optimizer_message=fit.message,optimizer_success=bool(fit.success),evaluations=evaluations,scaled_defect=float(np.linalg.norm(residual(chosen))),variables=chosen.tolist()))
    from electric_propulsion import solve_plan
    # Independent adaptive forward replay decides feasibility. Never export the
    # free shooting states as if they were a dynamically continuous trajectory.
    replay=[];mass=vehicle.initial_mass_kg;histories=[];schedules=[]
    for i,s in enumerate(phase_slices):
        current=replace(vehicle,initial_mass_kg=mass,array_age_days=a[s.start]);edges=np.r_[a[s.start:s.stop],b[s.stop-1]]-a[s.start]
        ts,history=integrate_adaptive(nodes[i]['exit_state_km_kms'],edges,u[s],current)
        target=np.array(nodes[i+1]['entry_state_km_kms']);pos=float(np.linalg.norm(history[-1,:3]-target[:3]));vel=float(np.linalg.norm(history[-1,3:6]-target[3:])*1000)
        solar=float(np.min(np.linalg.norm(history[:,:3],axis=1))/AU);valid=pos<=options['position_tolerance_km'] and vel<=options['velocity_tolerance_mps'] and np.min(history[:,6])>=vehicle.minimum_mass_kg-1e-6 and solar>=vehicle.minimum_solar_radius_au-1e-8
        report=dict(index=i,from_body=nodes[i]['body'],to_body=nodes[i+1]['body'],feasible=bool(valid),position_error_km=pos,velocity_error_mps=vel,propellant_kg=mass-float(history[-1,6]),integrated_thrust_delta_v_kms=float(history[-1,7]),final_mass_kg=float(history[-1,6]),minimum_solar_radius_au=solar,maximum_command_norm=float(np.max(np.linalg.norm(u[s],axis=1))))
        replay.append(report);mass=float(history[-1,6]);dates=ts+launch+a[s.start];histories.append((dates,history));atomic_json(output/f'leg_{i+1:02d}_report.json',report)
        atomic_json(output/f'leg_{i+1:02d}_controls.json',dict(edges_days=edges.tolist(),controls=u[s].tolist()))
        for left,right,command in zip(edges,edges[1:],u[s]):schedules.append(dict(leg=i+1,start_jd_tdb=nodes[i]['exit_jd_tdb']+left,end_jd_tdb=nodes[i]['exit_jd_tdb']+right,capacity_fraction=float(np.linalg.norm(command)),ux=command[0],uy=command[1],uz=command[2]))
        np.savetxt(output/f'leg_{i+1:02d}_diagnostic.csv',np.column_stack([dates,history]),delimiter=',',comments='',header='jd_tdb,x_km,y_km,z_km,vx_kms,vy_kms,vz_kms,mass_kg,integrated_thrust_dv_kms')
    complete=all(r['feasible'] for r in replay);result=dict(model=MODEL,name=plan['name'],sequence=plan['sequence'],feasible=complete,status='connected_within_reduced_model' if complete else 'not_connected',automatic_sharing_allowed=False,
      solver='Sparse simultaneous multiple shooting; adaptive forward replay',initial_mass_kg=vehicle.initial_mass_kg,final_mass_kg=mass,propellant_kg=vehicle.initial_mass_kg-mass,integrated_thrust_delta_v_kms=sum(r['integrated_thrust_delta_v_kms'] for r in replay),legs=replay,
      launch_c3_km2_s2=nodes[0]['vinf_kms']**2,arrival_vinf_kms=nodes[-1]['vinf_kms'],flybys=nodes[1:-1],hidden_patch_burn_kms=0.,limitations=['Simplified constant-Isp power model','No thermal/attitude, staging, chemical capture, n-body or all-body collision audit'])
    result.update(power_model=power_description(vehicle),capture_estimate=capture_estimate(nodes[-1]))
    atomic_json(output/'electric_report.json',result);atomic_json(output/'plan.json',dict(plan,nodes=nodes));atomic_json(output/'options.json',options);plot_result(output,histories,plan,replay)
    import csv
    with (output/'thrust_schedule.csv').open('w',newline='',encoding='utf-8') as f:
        writer=csv.DictWriter(f,fieldnames=list(schedules[0]));writer.writeheader();writer.writerows(schedules)
    from electric_reporting import write_electric_report
    write_electric_report(output,dict(plan,nodes=nodes),options,result,histories,schedules)
    if complete:
        # Use the common export writer only after the independently replayed arcs
        # pass, without launching a second optimizer.
        export_connected(output,nodes,histories,ep,vehicle.initial_mass_kg)
    if finalize:atomic_json(output/'status.json',dict(state='finished',message='All electric legs connected within model.' if complete else 'Joint study finished; independent replay did not close every leg. Diagnostics saved; no joined XYZV created.',feasible=complete))
    return result

def export_connected(output,nodes,histories,ep,initial_mass):
    from integrate_export import hyperbolic_state
    import csv
    rows=[];offset=0.
    for i,(dates,history) in enumerate(histories):
        n=nodes[i];start=n['periapsis_jd_tdb'] if i==0 else n['entry_jd_tdb'];end=n['exit_jd_tdb']
        for t in planet_patch_dates(n,start,end):
            state=ep.state(n['body'],t)+hyperbolic_state(BODIES[n['body']][1],np.array(n['peri_r_km']),np.array(n['peri_v_kms']),(t-n['periapsis_jd_tdb'])*DAY)
            rows.append(np.r_[t,state,history[0,6],offset])
        h=history.copy();h[:,7]+=offset;rows.extend(np.column_stack([dates,h]));offset=h[-1,7]
    n=nodes[-1]
    for t in planet_patch_dates(n,n['entry_jd_tdb'],n['periapsis_jd_tdb'])[1:]:
        state=ep.state(n['body'],t)+hyperbolic_state(BODIES[n['body']][1],np.array(n['peri_r_km']),np.array(n['peri_v_kms']),(t-n['periapsis_jd_tdb'])*DAY)
        rows.append(np.r_[t,state,h[-1,6],offset])
    rows=np.array(rows);rows=rows[np.argsort(rows[:,0],kind='stable')];rows=rows[np.r_[True,np.diff(rows[:,0])>1e-10]]
    np.savetxt(output/'trajectory.csv',rows,delimiter=',',comments='',header='jd_tdb,x_km,y_km,z_km,vx_kms,vy_kms,vz_kms,mass_kg,integrated_thrust_dv_kms')
    np.savetxt(output/'trajectory.xyzv',rows[:,:7],fmt=['%.12f']+['%.9f']*6,header='Experimental low thrust; Sun/ECLIPJ2000 km km/s JD TDB; inspect electric_report.json')
