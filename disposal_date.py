"""One explicit in-plane impulse, timed for the first reference-sphere contact.

No atmospheric forces. Earlier tour samples remain fixed; a bounded local
search varies the burn epoch and contact longitude within the osculating plane.
"""
import math
import numpy as np
from scipy.optimize import minimize
from scipy.integrate import solve_ivp
from lamberthub import izzo2015
from ephemeris import BODIES,DAY,calendar


def first_inbound_seconds(state,radius,mu):
    from system_ops import orbit_elements
    o=orbit_elements(state,mu);a=o['semimajor_axis_km'];e=o['eccentricity']
    if o['apoapsis_km'] is None or e<1e-9 or o['periapsis_km']>radius or np.linalg.norm(state[:3])<=radius:
        raise ValueError('Require a bound inbound-intersecting conic starting outside the reference sphere')
    E=math.atan2(float(state[:3]@state[3:])/(e*math.sqrt(mu*a)),(1-np.linalg.norm(state[:3])/a)/e)
    M=(E-e*math.sin(E))%(2*math.pi)
    contact=2*math.pi-math.acos(float(np.clip((1-radius/a)/e,-1,1)))
    mean=(contact-e*math.sin(contact))%(2*math.pi)
    return ((mean-M)%(2*math.pi))/math.sqrt(mu/a**3)


def plan(parent,start,initial,values,max_days,cancel=lambda:False,progress=None):
    from system_ops import orbit_elements,coast_arc
    mu=BODIES[parent][1];R=BODIES[parent][2];end=values['contact_jd_tdb'];initial=np.asarray(initial,float)
    if end<=start+.01:raise ValueError('Contact must be later than the saved tour end; keep through an earlier flyby first')
    if end>start+max_days+1e-9:raise ValueError('Contact date is outside the allowed disposal duration')
    original=orbit_elements(initial,mu)
    if original['apoapsis_km'] is None:raise ValueError('Dated disposal needs a bound saved system orbit')
    pole=np.cross(initial[:3],initial[3:]);pole/=np.linalg.norm(pole)
    x=initial[:3]/np.linalg.norm(initial[:3]);y=np.cross(pole,x);basis=np.array([x,y,pole]).T
    # A zero-revolution final arc avoids previous atmospheric passes. Search
    # the last two original periods; earlier history is an unchanged coast.
    lo=max(start,end-2*original['period_days']);hi=end-.01
    if hi<=lo:raise ValueError('Not enough time remains for a disposal burn')
    baseline=coast_arc(start,end,initial,mu);calls=0
    def calculate(z):
        nonlocal calls
        if cancel():raise InterruptedError('Dated disposal targeting stopped')
        calls+=1
        tb=lo+(hi-lo)*float(z[0]);angle=float(z[1]);before=baseline['state'](tb)
        target=R*np.array([math.cos(angle),math.sin(angle),0.])
        va,vb=izzo2015(mu,basis.T@before[:3],target,(end-tb)*DAY,M=0,prograde=True,maxiter=40)
        after=np.r_[before[:3],basis@va];terminal=np.r_[basis@target,basis@vb]
        radial=float(target@vb/R);orbit=orbit_elements(terminal,mu)
        if radial>=-.0001 or orbit['apoapsis_km'] is None:raise ValueError('Contact must be inbound on a bound conic')
        if orbit['periapsis_km']>R+values['periapsis_altitude_km']+.001:raise ValueError('Disposal periapsis is above the requested limit')
        if abs(first_inbound_seconds(after,R,mu)-(end-tb)*DAY)>.1:raise ValueError('This conic would reach the planet before the requested date')
        return dict(cost=float(np.linalg.norm(after[3:]-before[3:])*1000),burn_date=tb,before=before,after=after,terminal=terminal,orbit=orbit)
    def objective(z):
        try:return calculate(z)['cost']
        except (ValueError,RuntimeError,OverflowError,ZeroDivisionError):return 1e7
    seeds=[]
    for i,t in enumerate(np.linspace(0,1,35)):
        for angle in np.linspace(-math.pi,math.pi,49)[:-1]:
            z=np.array([t,angle]);cost=objective(z)
            if cost<1e7:seeds.append((cost,z))
        if progress and i%6==0:progress(f'Dated disposal: screening burn times {i+1}/35...',phase='disposal_date_screen',target_date_tdb=calendar(end))
    if not seeds:raise ValueError('No first-contact disposal guess fits that date and periapsis; use an earlier tour branch or another date')
    best=calculate(min(seeds,key=lambda row:row[0])[1])
    for i,(_,z) in enumerate(sorted(seeds,key=lambda row:row[0])[:12]):
        if progress:progress(f'Dated disposal: refining burn timing {i+1}/12...',phase='disposal_date_refine',best_burn_mps=best['cost'])
        fit=minimize(objective,z,method='Nelder-Mead',bounds=[(0.,1.),(-math.pi,math.pi)],options=dict(maxiter=200,xatol=1e-8,fatol=1e-5))
        try:trial=calculate(fit.x)
        except (ValueError,RuntimeError,OverflowError):continue
        if trial['cost']<best['cost']:best=trial
    cost=best['cost'];tb=best['burn_date'];before=best['before'];after=best['after'];terminal=best['terminal']
    if cost>values['burn_cap_mps']+1e-6:raise ValueError(f'Dated disposal needs {cost:.3f} m/s in this bounded search, above the {values["burn_cap_mps"]:g} m/s cap')
    final=coast_arc(tb,end,after,mu);final['kind']='disposal';actual=final['state'](end)
    endpoint=float(np.linalg.norm(actual[:3]-terminal[:3]))
    dt=(end-tb)*DAY
    replay=solve_ivp(lambda t,y:np.r_[y[3:],-mu*y[:3]/np.linalg.norm(y[:3])**3],(0.,dt),after,method='DOP853',rtol=2e-12,atol=1e-9)
    error=float(np.linalg.norm(replay.y[:3,-1]-actual[:3]))
    if not replay.success or endpoint>.1 or error>.1:raise ValueError('Dated disposal failed the independent 100 m endpoint check')
    burn=dict(kind='planet_disposal',body=parent,date=calendar(tb),julian_date_tdb=tb,position_km=before[:3].tolist(),
        delta_v_kms=(after[3:]-before[3:]).tolist(),magnitude_mps=cost,incoming_state_km_kms=before.tolist(),outgoing_state_km_kms=after.tolist())
    disposal=dict(**values,intentional_atmospheric_entry=True,completed=True,endpoint_kind='reference_sphere_contact',
        stop_altitude_km=0.,entry_jd_tdb=end,entry_date_tdb=calendar(end),burn_jd_tdb=tb,burn_mps=cost,
        target_periapsis_radius_km=best['orbit']['periapsis_km'],actual_periapsis_radius_km=best['orbit']['periapsis_km'],
        entry_state_km_kms=actual.tolist(),entry_radial_speed_kms=float(actual[:3]@actual[3:]/np.linalg.norm(actual[:3])),
        independent_replay_position_error_km=error,lambert_endpoint_position_error_km=endpoint,
        target_date_residual_seconds=float((final['end']-end)*DAY),first_contact_verified=True,search_evaluations=calls,
        model_note='First inbound contact with the spherical planet reference radius at the requested TDB epoch. Vacuum two-body propagation; atmospheric drag, heating and destruction are not modeled. The bounded burn search is not a proof of global optimality.')
    return dict(arcs=([coast_arc(start,tb,initial,mu)] if tb>start+.001/DAY else [])+[final],burns=[burn],encounters=[],attempts=[],
        correction_mps=cost,counters={},disposal=disposal,attempt_log_coverage='complete_finite_attempts')
