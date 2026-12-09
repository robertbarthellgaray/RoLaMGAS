"""Finite-thrust solar/nuclear electric cruise with independent adaptive replay.

Optimize inertial thrust vectors between fixed *position and velocity* boundaries.
Explicit power, thrust, mass, solar-clearance and coast-window constraints apply.
No junction impulse is invented to close residuals. Constant Isp/efficiency and
segment-average duty cycle are simplified engineering models, not flight maps.
"""
from dataclasses import dataclass,asdict
from functools import lru_cache
from electric_backend import BackendJacobian
import threading
import math
import time
import numpy as np
from numba import njit
from dynamics import kepler
from scipy.integrate import solve_ivp
from scipy.optimize import minimize,least_squares
from ephemeris import AU,DAY,MU_SUN

G0=9.80665

@dataclass(frozen=True)
class ElectricVehicle:
    initial_mass_kg:float=4000.
    minimum_mass_kg:float=3500.
    thrust_limit_n:float=.25
    isp_s:float=4000.
    efficiency:float=.62
    array_power_1au_w:float=10000.
    bus_power_w:float=500.
    array_power_cap_w:float=11000.
    minimum_ep_power_w:float=500.
    duty_cycle:float=.9
    array_degradation_per_year:float=0.
    minimum_solar_radius_au:float=.3
    array_age_days:float=0.
    power_taper_w:float=0.
    # Electrical output at the power bus, not reactor thermal power. Zero keeps
    # legacy solar-only spacecraft unchanged. Solar degradation does not apply.
    constant_power_w:float=0.
    reactor_start_days:float=-1.e9
    reactor_stop_days:float=1.e9

    def __post_init__(self):
        if not all(math.isfinite(v) for v in asdict(self).values()):raise ValueError('Vehicle values must be finite')
        if not 0<self.minimum_mass_kg<=self.initial_mass_kg:raise ValueError('Require positive minimum mass <= initial mass')
        if min(self.isp_s,self.array_power_cap_w,self.minimum_solar_radius_au)<=0:raise ValueError('Isp, power cap and solar clearance must be positive')
        if min(self.thrust_limit_n,self.array_power_1au_w,self.bus_power_w,self.minimum_ep_power_w,self.constant_power_w)<0:raise ValueError('Power and thrust must be nonnegative')
        if self.array_age_days<0:raise ValueError('Array age must be nonnegative')
        if self.power_taper_w<0:raise ValueError('Power taper must be nonnegative')
        if self.reactor_stop_days<=self.reactor_start_days:raise ValueError('Reactor shutdown must follow startup')
        if not 0<self.efficiency<=1 or not 0<=self.duty_cycle<=1 or not 0<=self.array_degradation_per_year<1:raise ValueError('Invalid efficiency, duty or degradation')
    def vector(self):
        return np.array([self.thrust_limit_n,self.isp_s,self.efficiency,self.array_power_1au_w,
            self.bus_power_w,self.array_power_cap_w,self.minimum_ep_power_w,self.duty_cycle,
            self.initial_mass_kg,self.minimum_mass_kg,self.array_degradation_per_year,self.array_age_days,self.power_taper_w,self.constant_power_w,self.reactor_start_days,self.reactor_stop_days])

@njit(cache=True)
def thrust_capacity(radius_au,elapsed_days,p):
    solar=p[3]*(1-p[10])**((p[11]+max(0.,elapsed_days))/365.25)/(radius_au*radius_au)
    age=p[11]+max(0.,elapsed_days)
    ramp_up=min(1.,max(0.,age-p[14]));ramp_down=min(1.,max(0.,p[15]-age))
    reactor=p[13]*(ramp_up*ramp_up*(3-2*ramp_up))*(ramp_down*ramp_down*(3-2*ramp_down))
    available=max(0.,min(solar+reactor,p[5])-p[4])
    if available<p[6]:return 0.
    fraction=1.
    if p[12]>0:
        x=min(1.,max(0.,(available-p[6])/p[12]));fraction=x*x*(3-2*x)
    return fraction*p[7]*min(p[0],2*p[2]*available/(G0*p[1]))

@njit(cache=True)
def _rhs(t,y,u,p,mu):
    r=math.sqrt(y[0]**2+y[1]**2+y[2]**2)
    force=thrust_capacity(r,t,p);un=math.sqrt(u@u);mass=max(y[6]*p[8],p[9])
    f=np.empty(8)
    for i in range(3):
        f[i]=y[i+3]
        f[i+3]=-mu*y[i]/r**3+force*u[i]/mass*DAY**2/(1000*AU)
    f[6]=-force*un/(G0*p[1])*DAY/p[8]
    f[7]=force*un/mass*DAY/1000
    return f

@njit(cache=True)
def _coast(y,days,mu):
    physical_mu=mu*AU**3/DAY**2;r0=y[:3]*AU;v0=y[3:6]*AU/DAY
    r1,v1=kepler(r0,v0,days*DAY,physical_mu);out=y.copy();out[:3]=r1/AU;out[3:6]=v1*DAY/AU
    r0n=np.linalg.norm(r0);r1n=np.linalg.norm(r1);minimum=min(r0n,r1n)
    h=np.cross(r0,v0);ecc=np.linalg.norm(np.cross(v0,h)/physical_mu-r0/r0n)
    energy=v0@v0/2-physical_mu/r0n;crosses=False
    if energy<0 and ecc>1e-10:
        a=-physical_mu/(2*energy);mean_motion=math.sqrt(physical_mu/a**3)
        anomaly=math.atan2((r0@v0)/(ecc*math.sqrt(physical_mu*a)),(1-r0n/a)/ecc)
        mean=(anomaly-ecc*math.sin(anomaly))%(2*math.pi)
        until_peri=((2*math.pi-mean)%(2*math.pi))/mean_motion
        crosses=days*DAY>=until_peri-1e-6
    elif energy>=0:crosses=(r0@v0)<=0 and (r1@v1)>=0
    if crosses:minimum=min(minimum,(h@h)/(physical_mu*(1+ecc)))
    return out,minimum/AU


@njit(cache=True,nogil=True)
def _propagate(y0,edges,controls,p,step_days,mu,fast_coasts=True):
    y=y0.copy();minimum_radius=np.linalg.norm(y[:3]);nodes=np.empty((len(edges),8));nodes[0]=y
    for j in range(len(controls)):
        duration=edges[j+1]-edges[j]
        if fast_coasts:
            no_command=controls[j]@controls[j]<1e-28
            future_reactor=p[13]>0 and p[11]+edges[j]<p[14]+1 and p[11]+edges[j+1]>p[14]
            no_power=not future_reactor and thrust_capacity(np.linalg.norm(y[:3]),edges[j],p)==0 and y[:3]@y[3:6]>0
            if no_command or no_power:
                coast,rmin=_coast(y,duration,mu)
                # Outbound motion cannot regain solar power before aphelion.
                # Reject a wrap-around ellipse: positive radial speed alone
                # would be insufficient after an entire revolution.
                energy=y[3:6]@y[3:6]/2-mu/np.linalg.norm(y[:3])
                period=math.inf if energy>=0 else 2*math.pi*math.sqrt((-mu/(2*energy))**3/mu)
                if no_command or (coast[:3]@coast[3:6]>0 and duration<period/2):
                    y=coast;minimum_radius=min(minimum_radius,rmin);nodes[j+1]=y
                    continue
        n=max(1,int(math.ceil((edges[j+1]-edges[j])/step_days)));h=(edges[j+1]-edges[j])/n
        for k in range(n):
            t=edges[j]+k*h;u=controls[j]
            a=_rhs(t,y,u,p,mu);b=_rhs(t+h/2,y+h*a/2,u,p,mu)
            c=_rhs(t+h/2,y+h*b/2,u,p,mu);d=_rhs(t+h,y+h*c,u,p,mu)
            y=y+h*(a+2*b+2*c+d)/6
            minimum_radius=min(minimum_radius,np.linalg.norm(y[:3]))
        nodes[j+1]=y
    return y,minimum_radius,nodes

def grid(duration_days,windows=None,segment_days=20.):
    """Split exactly at every requested thrust/coast transition."""
    if not math.isfinite(duration_days) or not math.isfinite(segment_days) or duration_days<=0 or segment_days<=0:raise ValueError('Require positive finite durations')
    windows=[[0.,duration_days]] if windows is None else sorted([list(map(float,w)) for w in windows])
    for i,(a,b) in enumerate(windows):
        if not math.isfinite(a+b) or not 0<=a<b<=duration_days or (i and a<windows[i-1][1]):raise ValueError('Thrust windows must be finite, disjoint and inside the leg')
    knots=sorted({0.,float(duration_days),*(v for w in windows for v in w)})
    edges=[0.];active=[]
    for a,b in zip(knots,knots[1:]):
        enabled=any(x<=(a+b)/2<y for x,y in windows)
        n=max(1,int(math.ceil((b-a)/segment_days))) if enabled else 1
        for j in range(n):edges.append(a+(j+1)*(b-a)/n);active.append(enabled)
    return np.array(edges),np.array(active,dtype=bool)

def initial_state(state,vehicle):
    a=np.asarray(state,dtype=float)
    if a.shape!=(6,) or not np.isfinite(a).all() or np.linalg.norm(a[:3])<=0:raise ValueError('Require finite km / km/s boundary state')
    return np.r_[a[:3]/AU,a[3:]*DAY/AU,1.,0.]

def integrate_adaptive(state,edges,controls,vehicle,mu_sun=MU_SUN):
    """Independent DOP853 replay, splitting at every control discontinuity."""
    y=initial_state(state,vehicle);p=vehicle.vector();mu=mu_sun*DAY**2/AU**3;times=[0.];history=[y.copy()]
    for a,b,u in zip(edges,edges[1:],controls):
        fit=solve_ivp(lambda t,s:_rhs(t,s,u,p,mu),(a,b),y,method='DOP853',rtol=2e-12,
                      atol=np.array([1e-13]*3+[1e-14]*3+[1e-13,1e-11]),max_step=min(1.,b-a),dense_output=True)
        if not fit.success:raise RuntimeError(fit.message)
        sample=np.linspace(a,b,max(3,int(math.ceil((b-a)/.5))+1))[1:]
        times.extend(sample);history.extend(fit.sol(sample).T);y=fit.y[:,-1]
    states=np.asarray(history);states[:,:3]*=AU;states[:,3:6]*=AU/DAY;states[:,6]*=vehicle.initial_mass_kg
    return np.asarray(times),states

def solve_arc(start_state,target_state,duration_days,vehicle,windows=None,segment_days=20.,
              step_days=.25,maxiter=200,position_tolerance_km=10.,velocity_tolerance_mps=1.,progress=None,initial_controls=None,cpu_workers=1,compute_backend='cpu'):
    """Constrained single shooting; a local solve is never proof of infeasibility."""
    if not math.isfinite(step_days) or step_days<=0 or maxiter<1:raise ValueError('Require positive finite step and iteration limit')
    if not all(math.isfinite(v) and v>0 for v in [position_tolerance_km,velocity_tolerance_mps]):raise ValueError('Endpoint tolerances must be positive and finite')
    start_state=np.asarray(start_state,dtype=float);target_state=np.asarray(target_state,dtype=float)
    edges,active=grid(duration_days,windows,segment_days);indices=np.flatnonzero(active)
    prevalidated=False;warm_controls=None
    if isinstance(initial_controls,dict):
        old_edges=np.asarray(initial_controls['edges_days'],dtype=float);old_controls=np.asarray(initial_controls['controls'],dtype=float)
        allowed=[[0.,duration_days]] if windows is None else windows
        shape_ok=old_edges.ndim==1 and old_controls.shape==(len(old_edges)-1,3) and len(old_edges)>1
        if shape_ok and np.isfinite(old_edges).all() and np.isfinite(old_controls).all() and abs(old_edges[0])<1e-8 and abs(old_edges[-1]-duration_days)<1e-7 and np.min(np.diff(old_edges))>0:
            legal=all(np.linalg.norm(u)<=1+1e-8 and (np.linalg.norm(u)<1e-12 or any(a>=x-1e-8 and b<=y+1e-8 for x,y in allowed)) for a,b,u in zip(old_edges,old_edges[1:],old_controls))
            if legal:
                _,replay=integrate_adaptive(start_state,old_edges,old_controls,vehicle)
                prevalidated=bool(np.linalg.norm(replay[-1,:3]-target_state[:3])<=position_tolerance_km and np.linalg.norm(replay[-1,3:6]-target_state[3:])*1000<=velocity_tolerance_mps
                    and np.min(replay[:,6])>=vehicle.minimum_mass_kg-1e-5 and np.min(np.linalg.norm(replay[:,:3],axis=1))/AU>=vehicle.minimum_solar_radius_au-1e-8)
                if prevalidated:
                    edges=old_edges;active=np.array([any(a>=x-1e-8 and b<=y+1e-8 for x,y in allowed) for a,b in zip(edges,edges[1:])]);indices=np.flatnonzero(active);warm_controls=old_controls
                else:
                    # Preserve optimized thrust-switch times. Remapping a good
                    # history onto a new uniform mesh can change its trajectory
                    # before the optimizer has even begun. Add finer intervals
                    # and new window boundaries without moving existing ones.
                    knots=sorted({0.,float(duration_days),*(float(t) for t in old_edges if 0<t<duration_days),*(float(t) for w in allowed for t in w)})
                    refined=[0.];enabled=[]
                    for a,b in zip(knots,knots[1:]):
                        on=any(x<=(a+b)/2<y for x,y in allowed);count=max(1,int(math.ceil((b-a)/segment_days))) if on else 1
                        for j in range(count):refined.append(a+(j+1)*(b-a)/count);enabled.append(on)
                    edges=np.array(refined);active=np.array(enabled,dtype=bool);indices=np.flatnonzero(active)
    if not prevalidated and 0<len(indices)<2:raise ValueError('Six endpoint constraints require at least two active control segments; reduce segment_days')
    y0=initial_state(start_state,vehicle);target=initial_state(target_state,vehicle);p=vehicle.vector();mu=MU_SUN*DAY**2/AU**3
    def unpack(z):
        controls=np.zeros((len(active),3));controls[indices]=np.asarray(z).reshape((-1,3));return controls
    def endpoint(y):return np.r_[(y[:3]-target[:3])/.01,(y[3:6]-target[3:6])/.001]
    @lru_cache(maxsize=256)
    def run(z):return _propagate(y0,edges,unpack(z),p,step_days,mu)
    def result(z):return run(tuple(map(float,z)))
    def cost(z):return 100*(1-result(z)[0][6])
    def eq(z):return endpoint(result(z)[0])
    def limits(z):
        y,minimum,_=result(z)
        return np.r_[1-np.sum(np.asarray(z).reshape((-1,3))**2,axis=1),
            y[6]-vehicle.minimum_mass_kg/vehicle.initial_mass_kg,minimum-vehicle.minimum_solar_radius_au]
    backend_reports=[]
    def gpu_runs(points,gpu,transform=lambda z:z):
        commands=[transform(v) for v in points]
        jobs=[[dict(state=start_state,edges_days=edges,controls=unpack(z),age_days=vehicle.array_age_days)] for z in commands]
        ends,radii=gpu.propagate(jobs,p,step_days,mu)
        return commands,ends[:,0],radii[:,0]
    def backend_notice(**data):
        if progress:progress(dict(iteration=0,stage='backend check',**{k:v for k,v in data.items() if k!='stage'}))
    n=3*len(indices);z=np.zeros(n);before=eq(z);best=None;iterations=0
    if prevalidated:
        z=warm_controls[indices].reshape(-1);optimizer=dict(success=True,message='Existing finite-thrust history independently revalidated',iterations=0,evaluations=1)
    elif n:
        # Linearized endpoint sensitivity supplies a deterministic, vector-aware initial guess.
        if initial_controls is None:
            sensitivity=np.empty((6,n));epsilon=.01
            for i in range(n):
                plus=z.copy();minus=z.copy();plus[i]=epsilon;minus[i]=-epsilon
                sensitivity[:,i]=(eq(plus)-eq(minus))/(2*epsilon)
            z=np.linalg.lstsq(sensitivity,-before,rcond=1e-10)[0]
        elif isinstance(initial_controls,dict):
            old_edges=np.array(initial_controls['edges_days']);old_controls=np.array(initial_controls['controls']);mid=(edges[indices]+edges[indices+1])/2
            old_indices=np.clip(np.searchsorted(old_edges,mid,side='right')-1,0,len(old_controls)-1);z=old_controls[old_indices].reshape(-1).copy()
        else:z=np.asarray(initial_controls,dtype=float).reshape(-1).copy()
        if z.shape!=(n,) or not np.isfinite(z).all():raise ValueError('Initial controls must match the active segment count')
        blocks=z.reshape((-1,3));blocks/=np.maximum(1.,np.linalg.norm(blocks,axis=1)/(.99 if initial_controls is not None else .8))[:,None]
        # First find an admissible connection. Beginning with fuel minimization
        # alone can drive an infeasible, long-period seed away from its orbit.
        # This bounded control parameterization can never exceed hardware thrust.
        initial=z.reshape((-1,3));w=initial/np.sqrt(np.maximum(1e-6,1-np.sum(initial*initial,axis=1)))[:,None]
        feasibility_evaluations=0;last_notice=0.;feasibility_lock=threading.RLock()
        def from_w(values):
            commands=np.asarray(values).reshape((-1,3));return (commands/np.sqrt(1+np.sum(commands*commands,axis=1))[:,None]).reshape(-1)
        def feasibility(values):
            nonlocal feasibility_evaluations,last_notice
            commands=from_w(values);end,rmin,_=result(commands)
            with feasibility_lock:feasibility_evaluations+=1
            residual=np.r_[eq(commands),1000*max(0.,vehicle.minimum_mass_kg/vehicle.initial_mass_kg-end[6]),100*max(0.,vehicle.minimum_solar_radius_au-rmin)]
            with feasibility_lock:
                if progress and time.monotonic()-last_notice>2:
                    progress(dict(iteration=feasibility_evaluations,stage='feasibility evaluations',scaled_endpoint_error=float(np.linalg.norm(residual)),propellant_kg=float(vehicle.initial_mass_kg*(1-end[6]))));last_notice=time.monotonic()
            return residual
        def feasibility_batch(points,gpu):
            commands,ends,radii=gpu_runs(points,gpu,from_w)
            return np.array([np.r_[endpoint(end),1000*max(0.,vehicle.minimum_mass_kg/vehicle.initial_mass_kg-end[6]),100*max(0.,vehicle.minimum_solar_radius_au-rmin)] for end,rmin in zip(ends,radii)])
        with BackendJacobian(feasibility,(-20,20),cpu_workers,2e-6,compute_backend,feasibility_batch,backend_notice) as derivative:
            feasibility_fit=least_squares(feasibility,np.clip(w.reshape(-1),-20,20),jac=derivative if derivative.workers>1 or compute_backend!='cpu' else '2-point',bounds=(-20,20),max_nfev=min(maxiter,100),ftol=1e-11,xtol=1e-11,gtol=1e-11,diff_step=2e-6)
        backend_reports.append(dict(derivative.info))
        connection=from_w(feasibility_fit.x)
        if np.linalg.norm(eq(connection))<np.linalg.norm(eq(z)) and np.min(limits(connection))>=-1e-7:z=connection
        if np.min(limits(z))>=-1e-8:best=(float(np.linalg.norm(eq(z))),z.copy())
        best_feasible=(float(cost(z)),z.copy()) if best is not None and best[0]<1e-6 else None
        def callback(values):
            nonlocal best,best_feasible,iterations
            iterations+=1;res=np.linalg.norm(eq(values));valid=np.min(limits(values))>=-1e-8
            if valid and (best is None or res<best[0]):best=(res,values.copy())
            if valid and res<1e-6 and (best_feasible is None or cost(values)<best_feasible[0]):best_feasible=(float(cost(values)),values.copy())
            if progress and iterations%10==0:progress(dict(iteration=iterations,scaled_endpoint_error=float(res),propellant_kg=float(cost(values)*vehicle.initial_mass_kg/100)))
        def all_quantities(values):return np.r_[cost(values),eq(values),limits(values)]
        def quantities_batch(points,gpu):
            commands,ends,radii=gpu_runs(points,gpu)
            return np.array([np.r_[100*(1-end[6]),endpoint(end),1-np.sum(np.asarray(z).reshape((-1,3))**2,axis=1),end[6]-vehicle.minimum_mass_kg/vehicle.initial_mass_kg,rmin-vehicle.minimum_solar_radius_au] for z,end,rmin in zip(commands,ends,radii)])
        with BackendJacobian(all_quantities,(-1,1),cpu_workers,2e-6,compute_backend,quantities_batch,backend_notice) as derivative:
            @lru_cache(maxsize=1)
            def all_derivatives(key):return derivative(np.asarray(key))
            objective_jac=lambda values:all_derivatives(tuple(values))[0]
            equality_jac=lambda values:all_derivatives(tuple(values))[1:7]
            inequality_jac=lambda values:all_derivatives(tuple(values))[7:]
            parallel=derivative.workers>1 or compute_backend!='cpu'
            fit=minimize(cost,z,jac=objective_jac if parallel else None,method='SLSQP',bounds=[(-1.,1.)]*n,
                constraints=[dict(type='eq',fun=eq,**({'jac':equality_jac} if parallel else {})),dict(type='ineq',fun=limits,**({'jac':inequality_jac} if parallel else {}))],callback=callback,
                options=dict(maxiter=maxiter,ftol=1e-10,eps=2e-6))
        backend_reports.append(dict(derivative.info))
        z=fit.x;callback(z)
        if best_feasible is not None and (np.min(limits(z))< -1e-7 or np.linalg.norm(eq(z))>1e-6 or cost(z)>best_feasible[0]):z=best_feasible[1]
        elif best is not None and (np.min(limits(z))< -1e-7 or np.linalg.norm(eq(z))>max(1e-7,best[0]*10)):z=best[1]
        optimizer=dict(success=bool(fit.success),message=str(fit.message),iterations=int(fit.nit),evaluations=run.cache_info().misses,feasibility_evaluations=feasibility_evaluations)
    else:optimizer=dict(success=False,message='No permitted thrust intervals',iterations=0,evaluations=1)
    # A failed optimizer may return an over-throttle iterate. Replay a legal
    # throttle command instead; never present excess thrust as available hardware.
    blocks=z.reshape((-1,3));peak=np.linalg.norm(blocks,axis=1)
    projected=bool(np.any(peak>1.))
    if projected:blocks/=np.maximum(1.,peak)[:,None]
    controls=unpack(z);fast,min_radius,_=result(z)
    times,states=integrate_adaptive(start_state,edges,controls,vehicle);last=states[-1]
    position_error=float(np.linalg.norm(last[:3]-target_state[:3]));velocity_error=float(np.linalg.norm(last[3:6]-target_state[3:6])*1000)
    hardware_valid=bool(np.max(np.linalg.norm(controls,axis=1),initial=0.)<=1+1e-7
        and np.min(states[:,6])>=vehicle.minimum_mass_kg-1e-5 and np.min(np.linalg.norm(states[:,:3],axis=1))/AU>=vehicle.minimum_solar_radius_au-1e-8)
    feasible=hardware_valid and position_error<=position_tolerance_km and velocity_error<=velocity_tolerance_mps
    adaptive_corrections=[]
    if not feasible and hardware_valid and len(indices)>=2 and position_error<1000 and velocity_error<10:
        from endpoint_polish import polish
        correction=polish(start_state,target_state,edges,controls,vehicle,step_days,compute_backend,cpu_workers,
            position_tolerance_km,velocity_tolerance_mps,
            lambda **data:progress(dict(data,iteration=data.get('iteration',0),propellant_kg=float(vehicle.initial_mass_kg-last[6]))) if progress else lambda **data:None)
        adaptive_corrections=correction['corrections']
        if correction['accepted']:
            controls=correction['controls'];z=controls[indices].reshape(-1)
            fast,min_radius,_=_propagate(y0,edges,controls,p,step_days,mu)
            times,states=integrate_adaptive(start_state,edges,controls,vehicle);last=states[-1]
            position_error=float(np.linalg.norm(last[:3]-target_state[:3]));velocity_error=float(np.linalg.norm(last[3:6]-target_state[3:6])*1000)
            hardware_valid=bool(np.max(np.linalg.norm(controls,axis=1),initial=0.)<=1+1e-7 and np.min(states[:,6])>=vehicle.minimum_mass_kg-1e-5 and np.min(np.linalg.norm(states[:,:3],axis=1))/AU>=vehicle.minimum_solar_radius_au-1e-8)
            feasible=hardware_valid and position_error<=position_tolerance_km and velocity_error<=velocity_tolerance_mps
    report=dict(model='Experimental Sun-only finite thrust between fixed finite-SOI states; not a full mission validation',
        status='endpoint_match_within_model' if feasible else 'no_endpoint_match_found',feasible=bool(feasible),
        optimizer=optimizer,adaptive_endpoint_corrections=adaptive_corrections,over_throttle_iterate_projected=projected,vehicle=asdict(vehicle),duration_days=float(duration_days),
        solver_settings=dict(compute_backend=compute_backend,backend_checks=backend_reports,cpu_workers=cpu_workers,exact_unpowered_coasts=True,segment_days=segment_days,rk4_step_days=step_days,maximum_iterations=maxiter),
        position_error_km=position_error,velocity_error_mps=velocity_error,position_tolerance_km=position_tolerance_km,
        velocity_tolerance_mps=velocity_tolerance_mps,propellant_kg=float(vehicle.initial_mass_kg-last[6]),
        integrated_thrust_delta_v_kms=float(last[7]),final_mass_kg=float(last[6]),
        allowed_thrust_days=float(sum(b-a for a,b,on in zip(edges,edges[1:],active) if on)),
        equivalent_full_capacity_days=float(sum((b-a)*np.linalg.norm(u) for a,b,u in zip(edges,edges[1:],controls))),
        maximum_command_norm=float(np.max(np.linalg.norm(controls,axis=1),initial=0.)),minimum_solar_radius_au=float(np.min(np.linalg.norm(states[:,:3],axis=1))/AU),
        independent_replay_position_difference_km=float(np.linalg.norm(fast[:3]*AU-last[:3])),
        independent_replay_velocity_difference_mps=float(np.linalg.norm(fast[3:6]*AU/DAY-last[3:6])*1000),
        zero_thrust_scaled_endpoint_error=before.tolist(),hardware_constraints_satisfied=hardware_valid,
        limitations=['Constant Isp and efficiency, not a flight throttle table','Unrestricted thrust pointing; attitude, gimbal, eclipse and thermal geometry omitted',
          'Duty cycle is averaged over a segment; minimum stable throttle, switching and start limits omitted','Fixed flyby states/dates; no global MGA reoptimization or navigation margins',
          'Solar-only cruise, two-body planetary patches; no n-body, SRP or real spacecraft telemetry fit'])
    return dict(report=report,edges=edges,controls=controls,times_days=times,states_km_kms_kg=states)
