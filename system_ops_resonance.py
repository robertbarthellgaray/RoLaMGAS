"""Resonant return seeds and explicit tour objectives, using geometric moon states."""
import math
from fractions import Fraction
import numpy as np
from scipy.optimize import brentq,minimize_scalar
from ephemeris import DAY,BODIES


def moon_period(parent,moon_state,name,date):
    y=np.asarray(moon_state(name,date));mu=BODIES[parent][1]
    inv=2/np.linalg.norm(y[:3])-float(y[3:]@y[3:])/mu
    if inv<=0:raise ValueError('Moon orbit is not bound to the parent')
    return 2*math.pi/math.sqrt(mu*inv**3)/DAY


def resonance(orbit,period):
    ratio=orbit.get('period_days')
    if ratio is None:return None
    fraction=Fraction(float(ratio/period)).limit_denominator(8)
    # q moon revolutions in p spacecraft orbits: Ts/Tm=q/p.
    q,p=fraction.numerator,fraction.denominator
    return dict(spacecraft_orbits=p,moon_orbits=q,period_ratio=ratio/period,
        fractional_period_error=abs(ratio/period-float(fraction)),return_days=q*period,
        label=f'nearest {q}:{p} period ratio (spacecraft:moon)',note='Period-ratio diagnostic only; a repeat encounter still requires geometric phase matching and a finite-patch solve.')


def return_dates(parent,moon,date,end,moon_state,last_encounter):
    if not last_encounter or last_encounter['body']!=moon['name']:return []
    period=moon_period(parent,moon_state,moon['name'],date)
    epoch=last_encounter['julian_date_tdb'];limit=min(40,int((end-epoch)/period))
    result=[]
    for q in range(1,limit+1):
        t=epoch+q*period
        if date+.1<t<end-.2:
            result.extend(v for v in (t,t-.05,t+.05) if date+.1<v<end-.2)
    return result


def resonant_angles(parent,u,date,moon,moon_state,options,pole):
    from system_ops import hyperbola,orbit_elements
    center=np.asarray(moon_state(moon['name'],date));mu=BODIES[parent][1];soi=float(np.linalg.norm(center[:3])*(moon['gm']/mu)**.4)
    rp=moon['radius_km']+options['min_moon_altitude_km'];tp=moon_period(parent,moon_state,moon['name'],date)
    if rp>=.6*soi:return []
    def ratio(angle):
        patch=hyperbola(u,float(angle),rp,soi,moon['gm'],pole);exit=date+patch['dt']/DAY
        y=np.asarray(moon_state(moon['name'],exit))+patch['exit']
        return orbit_elements(y,mu)['period_days']/tp
    grid=np.linspace(0,2*math.pi,17);values=[]
    for a in grid:
        try:values.append(ratio(a))
        except (ValueError,TypeError,RuntimeError):values.append(float('nan'))
    targets=sorted({q/p for p in range(1,5) for q in range(1,25)})
    angles=[]
    for i,(a,b) in enumerate(zip(grid[:-1],grid[1:])):
        x,y=values[i:i+2]
        if not math.isfinite(x+y):continue
        for target in targets:
            if min(x,y)<=target<=max(x,y):
                try:
                    root=brentq(lambda angle:ratio(angle)-target,a,b,xtol=1e-7,maxiter=25)
                    if all(abs(root-v)>.01 for v in angles):angles.append(root)
                except (ValueError,RuntimeError):pass
    return angles[:12]


def inclination_angles(parent,u,date,moon,moon_state,options,pole):
    """Seed B-plane orientations toward the reference plane; finite shooting still verifies every trial."""
    from system_ops import hyperbola,orbit_elements
    center=np.asarray(moon_state(moon['name'],date));mu=BODIES[parent][1]
    soi=float(np.linalg.norm(center[:3])*(moon['gm']/mu)**.4)
    rp=moon['radius_km']+options['min_moon_altitude_km']
    if rp>=.6*soi:return []
    def value(angle):
        try:
            patch=hyperbola(u,float(angle)%(2*math.pi),rp,soi,moon['gm'],pole)
            y=np.asarray(moon_state(moon['name'],date+patch['dt']/DAY))+patch['exit']
            orbit=orbit_elements(y,mu,pole)
            return orbit['inclination_deg'] if orbit['apoapsis_km'] is not None else 1e5
        except (ValueError,TypeError,RuntimeError,OverflowError):return 1e5
    step=2*math.pi/16;grid=[(value(i*step),i*step) for i in range(16)]
    angles=[]
    for _,a in sorted(grid)[:2]:
        result=minimize_scalar(value,bounds=(a-step,a+step),method='bounded',options=dict(xatol=1e-5,maxiter=35))
        angle=float(result.x)%(2*math.pi)
        if result.fun<1e5 and all(abs(math.atan2(math.sin(angle-b),math.cos(angle-b)))>.01 for b in angles):angles.append(angle)
    return angles


def periapsis_angles(parent,u,date,moon,moon_state,options,pole):
    """Seed orientations reducing parent periapsis; all require a finite solve."""
    from system_ops import hyperbola,orbit_elements
    center=np.asarray(moon_state(moon['name'],date));mu=BODIES[parent][1]
    soi=float(np.linalg.norm(center[:3])*(moon['gm']/mu)**.4)
    rp=moon['radius_km']+options['min_moon_altitude_km']
    if rp>=.6*soi:return []
    def value(angle):
        try:
            patch=hyperbola(u,float(angle)%(2*math.pi),rp,soi,moon['gm'],pole)
            y=np.asarray(moon_state(moon['name'],date+patch['dt']/DAY))+patch['exit']
            orbit=orbit_elements(y,mu)
            return orbit['periapsis_km'] if orbit['apoapsis_km'] is not None else 1e12
        except (ValueError,TypeError,RuntimeError,OverflowError):return 1e12
    step=2*math.pi/16;angles=[]
    for _,a in sorted((value(i*step),i*step) for i in range(16))[:2]:
        result=minimize_scalar(value,bounds=(a-step,a+step),method='bounded',options=dict(xatol=1e-5,maxiter=35))
        angle=float(result.x)%(2*math.pi)
        if result.fun<1e12 and all(abs(math.atan2(math.sin(angle-b),math.cos(angle-b)))>.01 for b in angles):angles.append(angle)
    return angles


def useful(before,after,objective,observation=False):
    if after['apoapsis_km'] is None:return False
    if objective=='inclination':return after['inclination_deg']<before['inclination_deg']-1e-5
    if objective=='lower_periapsis':return after['periapsis_km']<before['periapsis_km']*(1-1e-6)
    if observation or objective=='encounters':return True
    if objective=='shrink_apoapsis':return after['apoapsis_km']<before['apoapsis_km']*(1-1e-6)
    # A periapsis-raising assist can be useful even when apoapsis hardly changes.
    return (after['eccentricity']<before['eccentricity']-1e-6 or
        after['apoapsis_km']<before['apoapsis_km']*(1-1e-6) or
        after['periapsis_km']>before['periapsis_km']*(1+1e-4))


def score(trial,date,end,options,period):
    before=trial['encounter']['before_orbit'];after=trial['encounter']['after_orbit']
    duration=max(0.,trial['encounter']['julian_date_tdb']-date);horizon=max(1.,end-date)
    time=duration/horizon;burn=trial['correction_mps']/max(1.,options['correction_cap_mps'])
    shrink=after['apoapsis_km']/before['apoapsis_km'];spread=math.log(after['apoapsis_km']/after['periapsis_km'])/max(.01,math.log(before['apoapsis_km']/before['periapsis_km']))
    r=resonance(after,period);trial['encounter']['resonance']=r
    repeat=(min(1.,r['return_days']/horizon)+min(1.,r['fractional_period_error']*10)) if r else 2.
    objective=options.get('tour_objective','balanced')
    if objective=='inclination':return after['inclination_deg']/10.+.12*time+.03*burn+.06*repeat
    if objective=='lower_periapsis':return after['periapsis_km']/before['periapsis_km']+.06*time+.03*burn
    if objective=='encounters':return 2.*time+.2*burn+.25*repeat+.05*shrink
    if objective=='circularize':return spread+.25*shrink+.3*time+.05*burn+.1*repeat
    if objective=='shrink_apoapsis':return shrink+.001*after['inclination_deg']+.00002*trial['correction_mps']
    return .55*shrink+.45*spread+.7*time+.08*burn+.15*repeat+.001*after['inclination_deg']
