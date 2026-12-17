"""Systematic ballistic prefix search used by the desktop deep retry.

GPU grids find brackets. CPU Lambert roots, turn screens and the full mission
model decide acceptance. The search walks launch windows independently and
retains successful controls without storing grid arrays.
"""
import itertools
import hashlib
import json
import math
import time
from pathlib import Path

import numpy as np
from scipy.optimize import brentq

from dynamics import BODIES,lambert,flyby,Model
from ephemeris import DAY,JD0,atomic_json,calendar
from guided_search import INVALID,branch_key,matches,_controls,_window,_diverse

WINDOW_DAYS = 730.5


def launch_windows(lo,hi):
    if lo==hi:
        yield lo,hi
        return
    while lo<hi-1e-9:
        end=min(hi,lo+WINDOW_DAYS)
        if hi-end<1.:end=hi
        yield lo,end
        lo=end


def initial_pairs(model,window,spacing=12.,samples=73):
    """Dates obey explicit event windows and leave time for remaining legs."""
    a,b=window
    launch=np.unique(np.r_[np.arange(a,b,spacing),b])
    for t in launch:
        lo,hi=_window(model,[t])
        if hi<lo or lo<=0:continue
        for d in np.linspace(lo,hi,1 if lo==hi else samples):
            yield float(t),float(t+d)


def _states(ep,body,dates):
    dates=np.asarray(dates,float)
    if hasattr(ep,'splines'):
        spline=ep.splines[body]
        t=(dates-JD0)*DAY
        if np.any((t<spline.x[0]-.001)|(t>spline.x[-1]+.001)):
            raise ValueError('Deep search requested dates outside prepared JPL coverage')
        t=np.clip(t,spline.x[0],spline.x[-1])
        return np.c_[spline(t),spline(t,1)]
    return np.array([ep.state(body,t) for t in dates])


def bracket_grid(model,pairs,grid,branches,gpu,cancel):
    """Return signed speed errors, validity and diagnostic backend."""
    n=len(pairs)
    bounds=np.array([_window(model,list(p)) for p in pairs])
    start,end=bounds.T
    durations=start[:,None]+(end-start)[:,None]*grid
    times=np.empty((n,len(grid),3))
    times[:,:,0]=pairs[:,0,None]
    times[:,:,1]=pairs[:,1,None]
    times[:,:,2]=pairs[:,1,None]+durations
    dates=times.reshape(-1,3)
    valid_dates=np.repeat(end>=start,len(grid)) & (dates[:,2]>dates[:,1])
    safe=dates[valid_dates]
    error=np.full(len(dates),np.nan)
    if not len(safe):return durations,error.reshape(n,-1),np.zeros((n,len(grid)),bool),'CPU'
    bodies=model.bodies[:3]
    states=np.stack([_states(model.ep,body,safe[:,i]) for i,body in enumerate(bodies)],axis=1)
    found=np.zeros(len(safe),bool)
    diff=np.full(len(safe),np.nan)
    if gpu is not None:
        family=np.array([[b[0],int(b[1]),int(b[2]) if len(b)>2 else 1] for b in branches],np.int32)
        vel,_,_,status=gpu.solve(states,safe,family,np.zeros((len(safe),2,4)),model.c3_minimum,model.c3_maximum)
        local1=vel[:,0,3:]-states[:,1,3:]
        local2=vel[:,1,:3]-states[:,1,3:]
        diff=np.linalg.norm(local1,axis=1)-np.linalg.norm(local2,axis=1)
        found=status==0
        # Every accepted root is solved again on CPU below. Check a small
        # selection here as well to catch an unusable device or kernel.
        for index in np.flatnonzero(found)[::max(1,int(found.sum()/6))][:6]:
            if cancel():raise InterruptedError('Deep search stopped during GPU validation')
            a,b=lambert(states[index,0,:3],states[index,1,:3],safe[index,1]-safe[index,0],branches[0])
            d,e=lambert(states[index,1,:3],states[index,2,:3],safe[index,2]-safe[index,1],branches[1])
            expected=np.linalg.norm(b-states[index,1,3:])-np.linalg.norm(d-states[index,1,3:])
            if abs(expected-diff[index])>2e-6:raise RuntimeError('Deep GPU prefix disagrees with CPU')
    else:
        for i,(s,t) in enumerate(zip(states,safe)):
            if i%64==0 and cancel():raise InterruptedError('Deep search stopped during CPU screening')
            try:
                v,w=lambert(s[0,:3],s[1,:3],t[1]-t[0],branches[0])
                energy=float((v-s[0,3:])@(v-s[0,3:]))
                if not model.c3_in_bounds(energy):continue
                a,b=lambert(s[1,:3],s[2,:3],t[2]-t[1],branches[1])
                diff[i]=np.linalg.norm(w-s[1,3:])-np.linalg.norm(a-s[1,3:])
                found[i]=True
            except INVALID:continue
    error[valid_dates]=diff
    valid=np.zeros(len(dates),bool);valid[valid_dates]=found
    return durations,error.reshape(n,-1),valid.reshape(n,-1),'GPU' if gpu is not None else 'CPU'


def prefixes(model,window,cancel,progress,stats):
    """Solve first flyby roots without discarding whole launch seasons."""
    gpu=None
    if model.config.get('chemical_backend')!='cpu':
        try:
            from chemical_gpu import ChemicalGPU
            gpu=ChemicalGPU()
            progress('GPU prefix screening on '+gpu.name)
        except (RuntimeError,OSError,ValueError) as exc:
            progress('CPU prefix screening · '+str(exc)[:130])
    # Bound memory and cancellation latency in both execution paths.
    batch_size=256 if gpu is not None else 8
    grid=np.linspace(0,1,97 if gpu is not None else 65)
    pairs=np.array(list(initial_pairs(model,window)))
    if not len(pairs):return
    families=list(itertools.product(*model.route['branch_options'][:2]))
    seen=set()
    roots_found=0
    for fi,branches in enumerate(families):
        for start in range(0,len(pairs),batch_size):
            if cancel():raise InterruptedError('Deep search stopped during prefix scan')
            rows=pairs[start:start+batch_size]
            try:
                durations,errors,valid,backend=bracket_grid(model,rows,grid,branches,gpu,cancel)
            except (RuntimeError,OSError,ValueError) as exc:
                if gpu is None:raise
                gpu=None
                progress('Switching prefix screening to CPU · '+str(exc)[:120])
                durations,errors,valid,backend=bracket_grid(model,rows,grid,branches,None,cancel)
            stats['screened']+=len(rows)*len(grid)
            crossing=valid[:,:-1]&valid[:,1:]&(errors[:,:-1]*errors[:,1:]<0)
            exact=valid&(np.abs(errors)<1e-8)
            indices=[(int(i),int(j),False) for i,j in np.argwhere(crossing)]
            indices += [(int(i),int(j),True) for i,j in np.argwhere(exact)]
            progress(f'{backend} · Lambert family {fi+1}/{len(families)} · {min(start+len(rows),len(pairs))}/{len(pairs)} departure pairs · {stats["screened"]:,} trials')
            for i,j,is_exact in indices:
                if cancel():raise InterruptedError('Deep search stopped during flyby root solve')
                launch,encounter=map(float,rows[i])
                try:
                    a=model.ep.state(model.bodies[0],launch)
                    b=model.ep.state(model.bodies[1],encounter)
                    v,w=lambert(a[:3],b[:3],encounter-launch,branches[0])
                    energy=float((v-a[3:])@(v-a[3:]))
                    if not model.c3_in_bounds(energy):continue
                    incoming=w-b[3:]
                    def transfer(days):
                        other=model.ep.state(model.bodies[2],encounter+days)
                        v,z=lambert(b[:3],other[:3],days,branches[1])
                        return v-b[3:],z-other[3:]
                    def error(days):return np.linalg.norm(transfer(days)[0])-np.linalg.norm(incoming)
                    if is_exact:
                        d=float(durations[i,j])
                    else:
                        d=brentq(error,float(durations[i,j]),float(durations[i,j+1]),xtol=1e-10)
                    if abs(error(d))>1e-7:continue
                    key=(round(launch,6),round(encounter,6),round(d,5),tuple(map(branch_key,branches)))
                    if key in seen:continue
                    seen.add(key)
                    local,far=transfer(d)
                    body=model.bodies[1]
                    if body not in BODIES:continue
                    floor=model.config['minimum_altitude_km'].get(body,BODIES[body][3])
                    check=flyby(body,incoming,local,floor,model.config['vinf_tolerance_mps'])
                    if not check['passes_turn_screen']:continue
                    roots_found+=1
                    stats['matched_prefixes']+=1
                    yield energy/100,[launch,encounter,encounter+d],list(branches),far
                except INVALID:continue
            # Results remain spread over the entire window. This cap applies
            # to each batch, so a busy early season cannot exclude later ones.
    stats['prefix_roots']=roots_found


def _audit(model,q):
    """Independent propagation of the coasts before a new route is accepted."""
    from scipy.integrate import solve_ivp
    from ephemeris import MU_SUN
    max_position=0.;max_velocity=0.
    for segment_index,s in enumerate(q['segments']):
        y=np.r_[s['r'],s['v']]
        dt=(s['end_jd']-s['start_jd'])*DAY
        def rhs(t,z):return np.r_[z[3:],-MU_SUN*z[:3]/np.linalg.norm(z[:3])**3]
        fit=solve_ivp(rhs,(0,dt),y,method='DOP853',rtol=2e-12,atol=np.r_[np.full(3,1e-7),np.full(3,1e-12)])
        if not fit.success:raise ValueError(fit.message)
        from dynamics import kepler
        r,v=kepler(np.asarray(s['r']),np.asarray(s['v']),dt)
        target=r
        for body,t in zip(q['bodies'],q['dates_jd_tdb']):
            if abs(t-s['end_jd'])<1e-7:target=model.ep.state(body,t)[:3]
        if segment_index+1<len(q['segments']):
            nxt=q['segments'][segment_index+1]
            if abs(nxt['start_jd']-s['end_jd'])<1e-7:target=np.asarray(nxt['r'])
        max_position=max(max_position,float(np.linalg.norm(fit.y[:3,-1]-target)))
        max_velocity=max(max_velocity,float(np.linalg.norm(fit.y[3:,-1]-v))*1000)
    return dict(passed=bool(max_position<1 and max_velocity<.1),
                max_position_error_km=max_position,max_velocity_error_mps=max_velocity,nbody_validated=False)


def candidates(model,supplied,cancel,progress,emit=lambda q:None,control=None):
    """Keep hard mission limits. Systematically grow coast-only seeds."""
    from guided_search import solar_candidates
    c=model.config
    control=control or {}
    windows=list(launch_windows(*c['launch_jd']))
    accepted=[];near=[];seen=set();stats=dict(screened=0,matched_prefixes=0,verified=0,windows=0)
    output=Path(control['output']) if control.get('output') else None
    sources=[Path(p) for p in control.get('sources',[])]
    path=(output/'deep_checkpoints'/model.route['id']) if output else None
    signature=hashlib.sha256(json.dumps([c,model.route],sort_keys=True).encode()).hexdigest()
    completed=set()
    def offer(dates,branches,source='Systematic flyby roots',x=None):
        key=(tuple(round(t,6) for t in dates),tuple(map(branch_key,branches)))
        if key in seen:return
        try:
            if len(branches)!=model.n-1 or any(branch_key(b) not in map(branch_key,opts) for b,opts in zip(branches,model.route['branch_options'])):return
            values=_controls(model,dates,branches) if x is None else np.asarray(x,float)
            if values.shape!=(model.dimension,) or not np.isfinite(values).all() or np.any((values<0)|(values>1)):return
            q=model.evaluate(values,branches)
            if not model.accepted(q):return
            audit=_audit(model,q)
            if not audit['passed']:return
            seen.add(key)
            q.update(status='passes_configured_patched_conic_screen',discovered_unix=time.time(),
                     initialization_reference=source,deep_search_audit=audit,screening_residual_norm=float(np.linalg.norm(model.residual(q['x'],branches))))
            accepted.append(q);stats['verified']+=1
            emit(q)
        except INVALID:return
    # Restore physical controls using today's limits and planet states.
    for root in ([output] if output else [])+sources:
        if root is None:continue
        for file in sorted((root/'deep_checkpoints'/model.route['id']).glob('*.json')):
            try:
                saved=json.loads(file.read_text(encoding='utf8'))
                for row in saved['seeds']:
                    q=model.evaluate(row['x'],row['branches'])
                    offer(q['dates_jd_tdb'],row['branches'],'Rechecked deep-search checkpoint',q['x'])
                if saved.get('signature')==signature and saved.get('complete') is True:
                    completed.add(tuple(saved['window']))
                    if path:
                        path.mkdir(parents=True,exist_ok=True)
                        if file.parent!=path:atomic_json(path/file.name,saved)
            except (OSError,KeyError,TypeError,*INVALID):continue
    if model.n<3:
        good,near=solar_candidates(model,supplied,cancel,progress)
        for q in good:offer(q['dates_jd_tdb'],q['branches'],q.get('initialization_reference','Direct transfer'),q['x'])
        return accepted,near,stats
    for wi,window in enumerate(windows):
        if cancel():raise InterruptedError('Deep search stopped')
        if tuple(window) in completed:
            stats['windows']+=1
            progress(f'Reused completed launch window {wi+1}/{len(windows)} with current limit checks')
            continue
        progress(f'Launch window {wi+1}/{len(windows)} · {calendar(window[0])[:10]} to {calendar(window[1])[:10]}')
        began=len(accepted)
        promising=[]
        # Use a constrained submodel so every root obeys this launch window.
        config=dict(c,launch_jd=list(window))
        sub=Model(model.route,config,model.ep)
        for origin in prefixes(sub,window,cancel,progress,stats):
            frontier=[origin]
            for i in range(3,model.n):
                next_rows=[]
                for score,dates,branches,velocity in frontier:
                    body,target=model.bodies[i-1:i+1]
                    bounds=_window(sub,dates)
                    for branch in model.route['branch_options'][i-1]:
                        for d,far,margin in matches(model.ep.state,body,dates[-1],velocity,target,branch,bounds,c,cancel):
                            if margin>=0:
                                next_rows.append((score,[*dates,dates[-1]+d],[*branches,branch],far))
                        # A tangent root or a slightly excessive turn can sit
                        # between grid samples. Carry the best unmatched
                        # complete route into a joint date fit.
                        if i==model.n-1 and bounds[1]>=bounds[0]:
                            best=None
                            for d in np.linspace(*bounds,17 if bounds[1]>bounds[0] else 1):
                                try:
                                    trial_dates=[*dates,dates[-1]+float(d)]
                                    family=[*branches,branch]
                                    x=_controls(model,trial_dates,family)
                                    residual=model.residual(x,family)
                                    value=float(residual@residual)
                                    if best is None or value<best[0]:best=(value,trial_dates,family,x)
                                except INVALID:continue
                            if best is not None:promising.append(best)
                            if len(promising)>512:promising=sorted(promising,key=lambda row:row[0])[:256]
                frontier=_diverse(next_rows,96)
                if not frontier:break
            for _,dates,branches,_ in frontier:offer(dates,branches)
        trials=_diverse(promising,min(48,max(24,c['refinements_per_sequence'])))
        from cost_refinement import feasibility_refine
        from scipy.optimize import least_squares
        for fi,(_,dates,branches,x) in enumerate(trials):
            if cancel():raise InterruptedError('Deep search stopped during joint refinement')
            progress(f'Window {wi+1}/{len(windows)} · Refitting missed flyby joins {fi+1}/{len(trials)}')
            try:
                # Limit launch movement to the window being worked on.
                local_x=_controls(sub,dates,branches)
                fit=feasibility_refine(sub,local_x,branches,maxiter=min(300,c['max_nfev']))
                if fit is None:continue
                z=np.asarray(fit['x'])
                def speed_errors(values):
                    q=sub.evaluate(values,branches)
                    return [f['vinf_in_kms']-f['vinf_out_kms'] for f in q['flybys']]
                if not sub.dsm_legs and fit['max_vinf_mismatch_mps']<1 and all(f['passes_turn_screen'] for f in fit['flybys']):
                    exact=least_squares(speed_errors,z,bounds=(np.zeros(sub.dimension),np.ones(sub.dimension)),
                        max_nfev=40,diff_step=1e-7,gtol=1e-13,ftol=1e-13,xtol=1e-13)
                    fit=sub.evaluate(exact.x,branches)
                mapped=_controls(model,fit['dates_jd_tdb'],branches)
                if model.dsm_legs:mapped[model.n:]=fit['x'][model.n:]
                offer(fit['dates_jd_tdb'],branches,'Refitted systematic flyby roots',mapped)
            except INVALID:continue
        stats['windows']+=1
        if path:
            path.mkdir(parents=True,exist_ok=True)
            rows=[dict(x=q['x'].tolist() if hasattr(q['x'],'tolist') else q['x'],branches=q['branches'])
                  for q in accepted if window[0]<=q['dates_jd_tdb'][0]<=window[1]]
            atomic_json(path/f'{wi:04d}.json',dict(window=list(window),seeds=rows,stats=stats,signature=signature,complete=True))
        progress(f'Window {wi+1}/{len(windows)} complete · {len(accepted)} verified routes')
    # Existing DSM layouts receive coast-only starts and then their usual
    # constrained fitter. Saved near misses retain their original burn controls.
    if model.dsm_legs or not accepted:
        good,near=solar_candidates(model,supplied,cancel,progress)
        for q in good:offer(q['dates_jd_tdb'],q['branches'],q.get('initialization_reference','Joint fit'),q['x'])
    return accepted,near,stats
