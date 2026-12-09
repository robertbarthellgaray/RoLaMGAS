"""Finite Sun -> parent -> moon -> parent -> Sun flyby bridge.

The moon is a moving, gravitating body. Its periapsis is never used as a
heliocentric zero-GM turnaround. All six SOI velocity residuals are verified;
only the explicitly charged upstream cruise impulse may change velocity.
This local solver is also applicable to a lunar-Earth assist, with a suitable
incoming boundary. It does not imply that every requested geometry is feasible.
"""
from dataclasses import dataclass
import math
import numpy as np
from scipy.optimize import brentq,least_squares
from dynamics import kepler,lambert
from ephemeris import DAY,MU_SUN

@dataclass(frozen=True)
class BridgeSystem:
    parent_mu:float
    parent_radius_km:float
    moon_mu:float
    moon_radius_km:float

def unit(a):
    a=np.asarray(a,float);n=np.linalg.norm(a)
    if n<1e-12:raise ValueError('Undefined direction')
    return a/n

def propagate(y,seconds,mu):
    r,v=kepler(np.asarray(y[:3]),np.asarray(y[3:]),float(seconds),mu)
    return np.r_[r,v]

def crossing_time(y,radius,mu,direction):
    """First outer-radius crossing of an escaping conic in either time direction."""
    if radius<=np.linalg.norm(y[:3]):raise ValueError('Patch sphere must enclose the initial state')
    if y[3:]@y[3:]/2-mu/np.linalg.norm(y[:3])<=0:raise ValueError('Moon bridge requires a parent-escaping conic')
    hi=max(1.,radius/np.linalg.norm(y[3:]));fun=lambda s:np.linalg.norm(propagate(y,direction*s,mu)[:3])-radius
    for _ in range(30):
        if fun(hi)>0:return direction*brentq(fun,0.,hi,xtol=1e-6)
        hi*=2
    raise ValueError('Could not bracket SOI crossing')

def encounter_patch(epoch,angles,vinf,altitude,parent,moon_relative,system):
    longitude,latitude,heading=angles
    rhat=np.array([math.cos(latitude)*math.cos(longitude),math.cos(latitude)*math.sin(longitude),math.sin(latitude)])
    east=np.array([-math.sin(longitude),math.cos(longitude),0.]);north=np.cross(rhat,east)
    rp=system.moon_radius_km+altitude
    if altitude<0 or rp<=0 or vinf<=0:raise ValueError('Moon flyby must be above the surface with positive excess speed')
    peri=np.r_[rp*rhat,math.sqrt(vinf**2+2*system.moon_mu/rp)*(east*math.cos(heading)+north*math.sin(heading))]
    reference=moon_relative(epoch);moon_soi=np.linalg.norm(reference[:3])*(system.moon_mu/system.parent_mu)**.4
    if moon_soi<=rp*1.01:raise ValueError('Chosen moon periapsis lies outside its patch sphere')
    dt=crossing_time(peri,moon_soi,system.moon_mu,1)
    pieces=[];boundaries=[]
    parent_soi=np.linalg.norm(parent(epoch)[:3])*(system.parent_mu/MU_SUN)**.4
    for sign in (-1,1):
        moon_date=epoch+sign*dt/DAY;moon_state=propagate(peri,sign*dt,system.moon_mu)
        local=moon_relative(moon_date)+moon_state
        flight=crossing_time(local,parent_soi,system.parent_mu,sign)
        outer_date=moon_date+flight/DAY;outer_local=propagate(local,flight,system.parent_mu)
        if np.linalg.norm(np.cross(local[:3],local[3:]))<1e-8:raise ValueError('Radial collision conic')
        h=np.cross(local[:3],local[3:]);ecc=np.linalg.norm(np.cross(local[3:],h)/system.parent_mu-unit(local[:3]));perijove=float(h@h/(system.parent_mu*(1+ecc)))
        # For the selected half-arc, count a parent periapsis only if crossed.
        if sign*(local[:3]@local[3:])<0 and perijove<=system.parent_radius_km:raise ValueError('Parent collision during moon bridge')
        boundaries.append(dict(date=outer_date,heliocentric_state=parent(outer_date)+outer_local,moon_boundary_date=moon_date,parent_local_state=local,moon_local_state=moon_state,parent_periapsis_radius_km=perijove))
    return dict(epoch=epoch,peri_state=peri,moon_soi_radius_km=moon_soi,parent_soi_radius_km=parent_soi,inbound=boundaries[0],outbound=boundaries[1])

def bridge_trial(z,segment,encounter,arrival,altitude,parent,moon_relative,target,system):
    epoch=encounter+z[0];destination=arrival+z[5];patch=encounter_patch(epoch,z[1:4],z[4],altitude,parent,moon_relative,system)
    incoming,outgoing=patch['inbound'],patch['outbound']
    burn=segment['start_jd']+z[6]*(encounter-segment['start_jd'])
    if not segment['start_jd']<burn<incoming['date'] or destination<=outgoing['date']:raise ValueError('Moon bridge events are not chronological')
    state=propagate(np.r_[segment['r'],segment['v']],(burn-segment['start_jd'])*DAY,MU_SUN)
    va,vb=lambert(state[:3],incoming['heliocentric_state'][:3],incoming['date']-burn,(0,True))
    vc,vd=lambert(outgoing['heliocentric_state'][:3],target(destination)[:3],destination-outgoing['date'],(0,True))
    gaps=np.r_[vb-incoming['heliocentric_state'][3:],vc-outgoing['heliocentric_state'][3:]]
    return dict(patch=patch,burn_date=burn,burn_state=state,burn_vector_kms=va-state[3:],correction_kms=float(np.linalg.norm(va-state[3:])),boundary_velocity_residual_kms=gaps,
        incoming_solar_velocity=va,outgoing_solar_velocity=vc,next_arrival=destination,next_arrival_velocity=vd,next_arrival_vinf_kms=float(np.linalg.norm(vd-target(destination)[3:])))

def solve_bridge(segment,encounter,arrival,altitude,parent,moon_relative,target,system,guess,*,encounter_window_days=1.,arrival_window_days=30.,correction_limit_kms=.7,max_nfev=350,progress=lambda **kw:None,cancel=lambda:False):
    if not 0<correction_limit_kms or encounter_window_days<0 or arrival_window_days<0:raise ValueError('Invalid moon bridge bounds')
    lower=np.array([-max(1e-8,encounter_window_days),-4*math.pi,-math.pi/2+1e-7,-4*math.pi,.1,-max(1e-8,arrival_window_days),.02])
    upper=np.array([max(1e-8,encounter_window_days),4*math.pi,math.pi/2-1e-7,4*math.pi,80.,max(1e-8,arrival_window_days),.8])
    count=0
    def residual(z):
        nonlocal count
        if cancel():raise InterruptedError('Moon bridge cancelled')
        count+=1
        try:
            q=bridge_trial(z,segment,encounter,arrival,altitude,parent,moon_relative,target,system)
            if count%100==0:progress(evaluations=count,correction_mps=q['correction_kms']*1000,maximum_gap_mps=float(max(np.linalg.norm(q['boundary_velocity_residual_kms'][:3]),np.linalg.norm(q['boundary_velocity_residual_kms'][3:]))*1000))
            return np.r_[q['boundary_velocity_residual_kms']/.001,max(0.,q['correction_kms']-correction_limit_kms)*100,q['correction_kms']*.01]
        except (ValueError,RuntimeError,AssertionError,OverflowError,ZeroDivisionError):return np.full(8,1e6)
    fit=least_squares(residual,np.clip(guess,lower+1e-9,upper-1e-9),bounds=(lower,upper),diff_step=2e-6,max_nfev=max_nfev,ftol=1e-11,xtol=1e-11,gtol=1e-11,x_scale='jac')
    result=bridge_trial(fit.x,segment,encounter,arrival,altitude,parent,moon_relative,target,system)
    gap=result['boundary_velocity_residual_kms'];result.update(controls=fit.x,feasible=bool(max(np.linalg.norm(gap[:3]),np.linalg.norm(gap[3:]))<1e-4 and result['correction_kms']<=correction_limit_kms),evaluations=count,
        force_model='Sun-only cruise; parent-only to/from moving moon SOI; moon-only inside its SOI. Continuous finite positions; one charged cruise correction. No free moon turnaround or hidden SOI impulses.')
    return result

def sample_bridge(result,source_rows,parent,moon_relative,system,step_days=2.):
    """Preserve a finite source before its DSM and sample each patched frame."""
    from scipy.interpolate import CubicHermiteSpline
    from scipy.integrate import solve_ivp
    patch=result['patch'];inbound,outbound=patch['inbound'],patch['outbound'];epoch=patch['epoch'];burn=result['burn_date']
    source_rows=np.asarray(source_rows,float)
    if source_rows.ndim!=2 or source_rows.shape[1]!=7 or not np.all(np.diff(source_rows[:,0])>0):raise ValueError('Need ordered finite-source XYZV states')
    spline=CubicHermiteSpline((source_rows[:,0]-burn)*DAY,source_rows[:,1:4],source_rows[:,4:7]);source_error=float(np.linalg.norm(spline(0.)-result['burn_state'][:3]))
    if source_error>1.:raise ValueError('Bridge does not join the finite source position')
    pieces=[];checks=[]
    def arc(start,end,local,mu,center=None,spacing=step_days):
        local=np.asarray(local,float);duration=(end-start)*DAY
        dates=np.unique(np.r_[start,np.arange(start,end,spacing),end]);values=np.array([propagate(local,(t-start)*DAY,mu) for t in dates])
        if center is not None:values+=np.array([center(t) for t in dates])
        pieces.append(np.c_[dates,values])
        def rhs(t,y):return np.r_[y[3:],-mu*y[:3]/np.linalg.norm(y[:3])**3]
        fit=solve_ivp(rhs,(0.,duration),local,method='DOP853',rtol=2e-12,atol=np.r_[np.full(3,1e-6),np.full(3,1e-12)])
        expected=propagate(local,duration,mu)
        if not fit.success:raise ValueError(fit.message)
        checks.append(float(np.linalg.norm(fit.y[:3,-1]-expected[:3])))
    # One-second impulse bracket avoids interpolating a velocity jump over days.
    before=burn-.5/DAY;pieces.append(source_rows[source_rows[:,0]<before]);pieces.append(np.array([np.r_[before,spline((before-burn)*DAY),spline((before-burn)*DAY,1)]]))
    after=burn+.5/DAY;solar=propagate(np.r_[result['burn_state'][:3],result['incoming_solar_velocity']],.5,MU_SUN)
    arc(after,inbound['date'],solar,MU_SUN)
    entry_local=inbound['heliocentric_state']-parent(inbound['date']);arc(inbound['date'],inbound['moon_boundary_date'],entry_local,system.parent_mu,parent,.1)
    moon_center=lambda t:parent(t)+moon_relative(t)
    moon_start=inbound['moon_boundary_date'];moon_end=outbound['moon_boundary_date'];spacing=max(1./DAY,(moon_end-moon_start)/48)
    arc(moon_start,epoch,inbound['moon_local_state'],system.moon_mu,moon_center,spacing)
    arc(epoch,moon_end,patch['peri_state'],system.moon_mu,moon_center,spacing)
    arc(moon_end,outbound['date'],outbound['parent_local_state'],system.parent_mu,parent,.1)
    arc(outbound['date'],result['next_arrival'],np.r_[outbound['heliocentric_state'][:3],result['outgoing_solar_velocity']],MU_SUN)
    rows=np.vstack(pieces);order=np.argsort(rows[:,0],kind='stable');rows=rows[order];rows=rows[np.r_[True,np.diff(rows[:,0])>1e-10]]
    if not np.isfinite(rows).all():raise ValueError('Nonfinite bridge samples')
    gap=np.asarray(result['boundary_velocity_residual_kms']);audit=dict(maximum_dop853_endpoint_error_km=max(checks),source_join_position_error_km=source_error,maximum_boundary_velocity_gap_mps=max(np.linalg.norm(gap[:3]),np.linalg.norm(gap[3:]))*1000,patched_conics_only=True,nbody_validated=False)
    audit['passed']=bool(result['feasible'] and max(checks)<1. and source_error<1.)
    return rows,audit
