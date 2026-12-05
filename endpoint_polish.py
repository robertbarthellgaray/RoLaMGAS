"""Small continuous-control corrections, checked by an adaptive replay.

Use a six-parameter, smooth correction to an existing control history. A local
RK4/adaptive defect update avoids chasing mesh error with a large fuel optimizer.
No impulse or relaxed acceptance tolerance is introduced.
"""
from dataclasses import replace
import numpy as np
from scipy.optimize import least_squares
from ephemeris import AU,DAY,MU_SUN
from low_thrust import initial_state,_propagate,integrate_adaptive
from electric_backend import BackendJacobian


def polish(start,target,edges,commands,vehicle,step_days=.125,backend='gpu',workers=1,position_tolerance=10.,velocity_tolerance=1.,progress=lambda **data:None):
    edges=np.asarray(edges,dtype=float);base=np.asarray(commands,dtype=float).copy();start=np.asarray(start,dtype=float);target=np.asarray(target,dtype=float)
    active=np.linalg.norm(base,axis=1)>1e-10
    if np.count_nonzero(active)<2:return dict(controls=base,accepted=False,corrections=[])
    times=(edges[:-1]+edges[1:])/2;mid=times[active];basis=np.column_stack([np.ones(len(times)),(times-mid.mean())/max(1.,np.ptp(mid))])
    mu=MU_SUN*DAY**2/AU**3;p=vehicle.vector();y0=initial_state(start,vehicle);records=[];best=(float('inf'),base.copy())
    def physical(y):return np.r_[y[:3]*AU,y[3:6]*AU/DAY]
    def replay(u):
        ts,h=integrate_adaptive(start,edges,u,vehicle);pos=float(np.linalg.norm(h[-1,:3]-target[:3]));vel=float(np.linalg.norm(h[-1,3:6]-target[3:])*1000)
        valid=bool(h[:,6].min()>=vehicle.minimum_mass_kg-1e-5 and np.min(np.linalg.norm(h[:,:3],axis=1))/AU>=vehicle.minimum_solar_radius_au-1e-8 and np.max(np.linalg.norm(u,axis=1))<=1+1e-8)
        return h,pos,vel,valid
    for iteration in range(3):
        history,pos,vel,valid=replay(base);progress(stage='adaptive endpoint polish',iteration=iteration,position_error_km=pos,velocity_error_mps=vel)
        records.append(dict(position_error_km=pos,velocity_error_mps=vel,hardware_valid=valid))
        score=max(pos/position_tolerance,vel/velocity_tolerance)
        if valid and score<best[0]:best=(score,base.copy())
        if valid and pos<=position_tolerance and vel<=velocity_tolerance:return dict(controls=base,accepted=True,corrections=records)
        fast,_,_=_propagate(y0,edges,base,p,step_days,mu)
        # Bias only the numerical optimizer's target. Physical acceptance always
        # uses the original target and independent adaptive equations of motion.
        numerical_target=target-(history[-1,:6]-physical(fast))
        current=base.copy()
        def unpack(z):
            u=current.copy();u[active]+=(basis@np.asarray(z).reshape((2,3)))[active]
            u/=np.maximum(1.,np.linalg.norm(u,axis=1))[:,None];return u
        def result(y,rmin):
            value=physical(y)
            return np.r_[(value[:3]-numerical_target[:3])/1000,(value[3:]-numerical_target[3:])/.001,
                1000*max(0.,vehicle.minimum_mass_kg/vehicle.initial_mass_kg-y[6]),100*max(0.,vehicle.minimum_solar_radius_au-rmin)]
        def residual(z):
            y,r,_=_propagate(y0,edges,unpack(z),p,step_days,mu);return result(y,r)
        def batch(points,gpu):
            jobs=[[dict(state=start,edges_days=edges,controls=unpack(z),age_days=vehicle.array_age_days)] for z in points]
            ends,radii=gpu.propagate(jobs,p,step_days,mu)
            return np.array([result(y[0],r[0]) for y,r in zip(ends,radii)])
        with BackendJacobian(residual,(-.03,.03),workers,2e-5,backend,batch,lambda **data:progress(**data)) as derivative:
            fit=least_squares(residual,np.zeros(6),bounds=(-.03,.03),jac=derivative,x_scale='jac',max_nfev=16,ftol=1e-12,xtol=1e-12,gtol=1e-10)
            records[-1]['backend']=dict(derivative.info)
        base=unpack(fit.x)
    history,pos,vel,valid=replay(base);score=max(pos/position_tolerance,vel/velocity_tolerance)
    if valid and score<best[0]:best=(score,base.copy())
    return dict(controls=best[1],accepted=best[0]<=1,corrections=records)
