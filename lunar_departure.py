"""Finite Earth parking orbit -> moving Moon -> Earth escape -> solar cruise.

This stage is not a Sun-centered Lambert encounter with a moon at its center.
Earth-only coasts join one unpowered Moon hyperbola at the lunar Laplace SOI;
Sun-only cruise begins at Earth's SOI. All boundary velocities must match.
Launch C3 and post-Moon Earth escape C3 are separate physical quantities.
"""
import math
import numpy as np
from scipy.optimize import least_squares
from dynamics import lambert,kepler
from ephemeris import BODIES,MU_SUN,DAY,calendar
from moon_flyby_bridge import propagate,crossing_time,unit
from system_ops import hyperbola,orbit_elements

EARTH_MU=BODIES['Earth'][1]
EARTH_RADIUS=BODIES['Earth'][2]
MOON_MU=4902.800118
MOON_RADIUS=1737.4


def perigee_time(state,mu=EARTH_MU):
    """Time since the most recent perigee on an outward elliptic/hyperbolic arc."""
    y=np.asarray(state,float);r=np.linalg.norm(y[:3]);rv=float(y[:3]@y[3:])
    if rv<=0:raise ValueError('The parking-to-Moon coast must be outward')
    h=np.cross(y[:3],y[3:]);c3=float(y[3:]@y[3:]-2*mu/r)
    e=math.sqrt(max(0.,1+c3*float(h@h)/mu**2))
    rp=float(h@h)/(mu*(1+e))
    if e<1e-8:raise ValueError('A circular orbit has no outward perigee coast')
    if abs(c3)<1e-8:
        # Barker equation at the parabolic limit.
        d=math.sqrt(max(0.,r/rp-1))
        elapsed=math.sqrt(2*rp**3/mu)*(d+d**3/3)
    elif c3>0:
        a=mu/c3;sinh=rv/(e*math.sqrt(mu*a));H=math.asinh(sinh)
        elapsed=math.sqrt(a**3/mu)*(e*sinh-H)
    else:
        a=-mu/c3;sin=rv/(e*math.sqrt(mu*a));cos=(1-r/a)/e
        E=math.atan2(sin,cos)
        elapsed=math.sqrt(a**3/mu)*(E-e*sin)
    if not math.isfinite(elapsed) or elapsed<=0:raise ValueError('No outward parking departure')
    return rp,elapsed,c3


def lunar_patch(epoch,incoming,angle,altitude,earth,moon,*,allow_earth_return=False):
    """One finite moving-Moon flyby, with a real Earth-centered launch state."""
    if altitude<50:raise ValueError('This study requires at least 50 km lunar altitude')
    center=np.asarray(moon(epoch));sphere=np.linalg.norm(center[:3])*(MOON_MU/EARTH_MU)**.4
    pole=unit(np.cross(center[:3],center[3:]))
    patch=hyperbola(incoming,angle,MOON_RADIUS+altitude,sphere,MOON_MU,pole)
    entry=epoch-patch['dt']/DAY;exit=epoch+patch['dt']/DAY
    inbound=np.asarray(moon(entry))+patch['entry'];outbound=np.asarray(moon(exit))+patch['exit']
    radius,flight,launch_c3=perigee_time(inbound)
    launch=entry-flight/DAY;initial=propagate(inbound,-flight,EARTH_MU)
    if not allow_earth_return and outbound[:3]@outbound[3:]<=0:
        raise ValueError('This branch returns toward Earth; use an explicit Moon–Earth-return study')
    outer=np.linalg.norm(earth(exit)[:3])*(EARTH_MU/MU_SUN)**.4
    travel=crossing_time(outbound,outer,EARTH_MU,1)
    earth_orbit=orbit_elements(outbound,EARTH_MU)
    if outbound[:3]@outbound[3:]<0 and earth_orbit['periapsis_km']<EARTH_RADIUS+200:
        raise ValueError('Post-Moon coast enters the Earth clearance floor')
    escape_date=exit+travel/DAY;escape=propagate(outbound,travel,EARTH_MU)
    return dict(epoch=epoch,entry_date=entry,exit_date=exit,launch_date=launch,launch_state=initial,
        parking_radius_km=radius,launch_c3_km2_s2=launch_c3,
        escape_c3_km2_s2=float(outbound[3:]@outbound[3:]-2*EARTH_MU/np.linalg.norm(outbound[:3])),
        escape_date=escape_date,escape_state=escape+earth(escape_date),
        entry_parent_state=inbound,exit_parent_state=outbound,moon=patch,
        moon_altitude_km=altitude,earth_soi_km=outer,moon_soi_km=sphere)


class DepartureProblem:
    """Jointly retime lunar departure and any subsequent planetary assists.

    Downstream assists use the app's usual unpowered asymptotic screen; they
    are not silently promoted to finite-radius Celestia flyby exports.
    """
    def __init__(self,reference,solar,moon,parking_altitude=200.,moon_altitude=100.,window=25.,retime_days=None,cancel=lambda:False,constraints=None,dsm_legs=None):
        self.reference=reference;self.solar=solar;self.moon=moon
        self.primary_dimension=len(reference['bodies'])+4;self.dsm_legs=list(dsm_legs or [])
        self.bodies=reference['bodies'];self.branches=reference['branches']
        self.dates=np.asarray(reference['dates_jd_tdb'][1:],float)
        self.epoch=float(reference['dates_jd_tdb'][0])+4.
        self.parking=EARTH_RADIUS+parking_altitude;self.altitude=moon_altitude
        self.window=window;self.retime=np.asarray(retime_days if retime_days is not None else [1e-6]*len(self.dates),float)
        self.calls=0;self.best=None
        self.cancel=cancel
        self.constraints=constraints or {}

    def trial(self,x):
        epoch=self.epoch+x[0];theta,phi,speed,beta=x[1:5]
        u=math.exp(speed)*np.array([math.cos(phi)*math.cos(theta),math.cos(phi)*math.sin(theta),math.sin(phi)])
        p=lunar_patch(epoch,u,beta,self.altitude,lambda t:self.solar('Earth',t),self.moon)
        dates=self.dates+np.asarray(x[5:self.primary_dimension]);departure=p['escape_date'];state=p['escape_state']
        arcs=[];gaps=[];turns=[];events=[];dsms=[]
        from lunar_dsm import leg,controls
        if dates[0]<=departure+10:raise ValueError('Solar cruise starts after its first destination')
        for i,(body,t) in enumerate(zip(self.bodies[1:],dates)):
            target=np.asarray(self.solar(body,float(t)))
            arc,burn=leg(departure,state,float(t),target,self.branches[i],body,i,controls(self,x,i))
            va=arc['v'];vb=arc['arrival_velocity'];arcs.append(arc)
            if burn:dsms.append(burn)
            if i==0:boundary=va-state[3:]
            else:
                incoming=arcs[i-1]['arrival_velocity']-state[3:];outgoing=va-state[3:]
                a=np.linalg.norm(incoming);b=np.linalg.norm(outgoing)
                angle=math.acos(float(np.clip(incoming@outgoing/(a*b),-1,1)))
                previous=self.bodies[i];mu=BODIES[previous][1];floor=BODIES[previous][2]+self.constraints.get('minimum_altitude_km',{}).get(previous,200.)
                allowed=2*math.asin(1/(1+floor*max(a,b)**2/mu))
                gaps.append(float(a-b));turns.append(max(0.,angle-allowed))
                events.append(dict(body=previous,jd=float(self.dates[i-1]+x[4+i]),speed_gap_mps=abs(float(a-b))*1000,
                    turn_deg=math.degrees(angle),maximum_turn_deg=math.degrees(allowed)))
            state=target;departure=float(t)
        final=self.solar(self.bodies[-1],float(dates[-1]))
        return dict(earth_moon_max_gap_hours=self.constraints.get('lunar_earth_max_gap_hours',48.),patch=p,arcs=arcs,dsms=dsms,dsm_legs=self.dsm_legs,boundary_gap_kms=boundary,flyby_gaps_kms=np.asarray(gaps),turn_violations=np.asarray(turns),
            events=events,arrival_vinf_kms=float(np.linalg.norm(arcs[-1]['arrival_velocity']-final[3:])),dates=dates)

    def bound_residual(self,q):
        c=self.constraints;p=q['patch'];launch=p['launch_date'];arrival=q['dates'][-1];energy=p['launch_c3_km2_s2']
        lo,hi=c.get('launch_jd',[-math.inf,math.inf]);a,b=c.get('arrival_window_jd') or [-math.inf,math.inf]
        return np.array([max(0.,lo-launch)/2,max(0.,launch-hi)/2,
            max(0.,c.get('effective_min_c3',-math.inf)-energy)/.1,max(0.,energy-c.get('max_c3',math.inf))/.1,
            max(0.,(arrival-launch)/365.25-c.get('max_years',math.inf)),
            max(0.,q['arrival_vinf_kms']-c.get('max_arrival_vinf_kms',math.inf)),max(0.,a-arrival)/2,max(0.,arrival-b)/2,max(0.,(p['epoch']-p['launch_date'])*24-self.constraints.get('lunar_earth_max_gap_hours',48.))/6])

    def residual(self,x,optimize=True):
        if self.cancel():raise InterruptedError('Lunar departure study stopped')
        self.calls+=1
        from lunar_event_windows import residual as date_residual,residual_size
        size=13+2*max(0,len(self.bodies)-2)+(2 if self.dsm_legs else 0)+(1 if optimize else 0)+residual_size(self)
        try:
            q=self.trial(x);p=q['patch']
            value=np.r_[q['boundary_gap_kms']/.1,(p['parking_radius_km']-self.parking)/1000.,q['flyby_gaps_kms']/.01,q['turn_violations']/.01,self.bound_residual(q)]
            from lunar_dsm import budget
            value=np.r_[value,budget(self,q),date_residual(self,q)]
            if optimize:value=np.r_[value,(p['launch_c3_km2_s2']+3)/2000.+sum(b['magnitude_kms'] for b in q['dsms'])/100.]
            if self.best is None or np.linalg.norm(value[:4])<self.best[0]:self.best=(float(np.linalg.norm(value[:4])),np.asarray(x).copy())
            return value
        except (ValueError,RuntimeError,OverflowError,ZeroDivisionError,AssertionError):return np.full(size,1e5)

    def initial(self,offset=0.,angle=0.):
        epoch=self.epoch+offset;y=np.asarray(self.moon(epoch));radial=unit(y[:3]);tangent=unit(y[3:]-radial*(y[3:]@radial))
        c3=float(self.reference['launch_c3_km2_s2']);r=np.linalg.norm(y[:3]);h=self.parking*math.sqrt(c3+2*EARTH_MU/self.parking)
        local=math.sqrt(max(.01,c3+2*EARTH_MU/r-(h/r)**2))*radial+(h/r)*tangent
        u=local-y[3:];speed=np.linalg.norm(u)
        from lunar_dsm import initial
        return np.r_[offset,math.atan2(u[1],u[0]),math.asin(u[2]/speed),math.log(speed),angle,np.zeros(len(self.dates)),initial(self)]

    def solve(self,initial,max_nfev=160):
        lower=np.r_[-self.window,-4*math.pi,-1.55,math.log(.15),-4*math.pi,-self.retime]
        upper=np.r_[self.window,4*math.pi,1.55,math.log(20.),4*math.pi,self.retime]
        from lunar_dsm import bounds,budget
        lo,hi=bounds(self);lower=np.r_[lower,lo];upper=np.r_[upper,hi]
        from lunar_event_windows import fit,satisfied
        controls=fit(self,initial,lower,upper,max_nfev)
        q=self.trial(controls);p=q['patch'];gap=float(np.linalg.norm(q['boundary_gap_kms'])*1000)
        q.update(controls=controls,maximum_velocity_gap_mps=max(gap,max(abs(q['flyby_gaps_kms']),default=0.)*1000),
            parking_radius_error_km=abs(p['parking_radius_km']-self.parking),evaluations=self.calls)
        q['feasible']=bool(q['maximum_velocity_gap_mps']<.1 and q['parking_radius_error_km']<.1 and max(q['turn_violations'],default=0.)<1e-7
            and 0<(p['epoch']-p['launch_date'])*24<=self.constraints.get('lunar_earth_max_gap_hours',48.)+1e-7 and abs(p['launch_date']-(self.epoch-4))<=self.window+10. and not np.any(budget(self,q)>1e-6) and satisfied(self,q))
        return q


def audit_departure(result,earth,moon,solar):
    """Independent DOP853 replay of every finite lunar-stage arc and solar leg.

    Downstream planet flybys retain the asymptotic screen; this audit does not
    turn their center-targeted Lambert arcs into finite flyby exports.
    """
    from scipy.integrate import solve_ivp
    p=result['patch'];checks=[]
    def check(label,initial,duration,mu,expected):
        initial=np.asarray(initial,float);expected=np.asarray(expected,float)
        def rhs(t,y):return np.r_[y[3:],-mu*y[:3]/np.linalg.norm(y[:3])**3]
        fit=solve_ivp(rhs,(0.,duration),initial,method='DOP853',rtol=2e-12,
            atol=np.r_[np.full(3,1e-7),np.full(3,1e-12)])
        if not fit.success:raise ValueError(fit.message)
        checks.append(dict(arc=label,position_error_km=float(np.linalg.norm(fit.y[:3,-1]-expected[:3])),
            velocity_error_mps=float(np.linalg.norm(fit.y[3:,-1]-expected[3:])*1000)))
    check('Earth parking to Moon SOI',p['launch_state'],(p['entry_date']-p['launch_date'])*DAY,EARTH_MU,p['entry_parent_state'])
    check('Moon inbound',p['moon']['entry'],p['moon']['dt'],MOON_MU,p['moon']['peri_state'])
    check('Moon outbound',p['moon']['peri_state'],p['moon']['dt'],MOON_MU,p['moon']['exit'])
    check('Moon SOI to Earth SOI',p['exit_parent_state'],(p['escape_date']-p['exit_date'])*DAY,
        EARTH_MU,np.asarray(p['escape_state'])-earth(p['escape_date']))
    # Solar arcs independently check the Kepler propagation, not a second Lambert call.
    from lunar_dsm import cruise_arcs
    for i,arc in enumerate(cruise_arcs(result)):
        y=np.r_[arc['r'],arc['v']];dt=(arc['end_jd']-arc['start_jd'])*DAY
        check('Solar leg '+str(i+1),y,dt,MU_SUN,np.r_[arc.get('end_position_km',solar(arc['body'],arc['end_jd'])[:3]),arc['arrival_velocity']])
    join=max(np.linalg.norm(np.asarray(p['entry_parent_state'])-moon(p['entry_date'])-p['moon']['entry']),
             np.linalg.norm(np.asarray(p['exit_parent_state'])-moon(p['exit_date'])-p['moon']['exit']))
    peri=np.asarray(p['moon']['peri_state']);altitude=float(np.linalg.norm(peri[:3])-MOON_RADIUS)
    # Ensure a genuine local minimum, rather than merely a radius crossing.
    tangent=abs(float(peri[:3]@peri[3:]))/(np.linalg.norm(peri[:3])*np.linalg.norm(peri[3:]))
    okay=bool(result['feasible'] and 0<(p['epoch']-p['launch_date'])*24<=min(48.,result.get('earth_moon_max_gap_hours',48.))+1e-7 and join<1e-6 and altitude>=50.-1e-6 and tangent<1e-10
        and max(c['position_error_km'] for c in checks)<1.
        and max(c['velocity_error_mps'] for c in checks)<.1)
    return dict(passed=okay,arcs=checks,frame_join_state_error=join,moon_periapsis_altitude_km=altitude,
        moon_periapsis_tangency_error=tangent,nbody_validated=False,
        downstream_planets='Asymptotic unpowered screens; finite-radius downstream flybys are not exported by this study.')


def direct_departure_comparison(result,solar,parking_radius,branch):
    """Finite Earth departure with identical launch/first-arrival dates and radius.

    No lunar force is included. The parking plane is free in both comparisons.
    """
    p=result['patch'];launch=p['launch_date'];arrival=result['arcs'][0]['end_jd'];body=result['arcs'][0]['body']
    initial=np.asarray(p['launch_state']);rhat=unit(initial[:3]);theta=math.atan2(rhat[1],rhat[0]);phi=math.asin(rhat[2])
    east=np.array([-math.sin(theta),math.cos(theta),0.]);north=np.cross(rhat,east)
    heading=math.atan2(initial[3:]@north,initial[3:]@east)
    radius=np.linalg.norm(solar('Earth',launch)[:3])*(EARTH_MU/MU_SUN)**.4
    def trial(z):
        a,b,h,c3=z;r=np.array([math.cos(b)*math.cos(a),math.cos(b)*math.sin(a),math.sin(b)])
        e=np.array([-math.sin(a),math.cos(a),0.]);n=np.cross(r,e)
        y=np.r_[parking_radius*r,math.sqrt(c3+2*EARTH_MU/parking_radius)*(e*math.cos(h)+n*math.sin(h))]
        dt=crossing_time(y,radius,EARTH_MU,1);date=launch+dt/DAY
        state=propagate(y,dt,EARTH_MU)+solar('Earth',date)
        va,_=lambert(state[:3],solar(body,arrival)[:3],arrival-date,branch)
        return va-state[3:],y,date
    def residual(z,energy=True):
        try:
            gap,_,_=trial(z);return np.r_[gap/.01,z[3]/10000.] if energy else gap/.01
        except (ValueError,RuntimeError,OverflowError):return np.full(4 if energy else 3,1e5)
    low=[-4*math.pi,-1.56,-4*math.pi,1e-5];high=[4*math.pi,1.56,4*math.pi,250.]
    z=np.array([theta,phi,heading,max(.1,p['escape_c3_km2_s2'])])
    fit=least_squares(residual,z,bounds=(low,high),diff_step=1e-6,max_nfev=250,x_scale='jac')
    fit=least_squares(lambda z:residual(z,False),fit.x,bounds=(low,high),diff_step=2e-7,max_nfev=150,x_scale='jac',gtol=1e-11,xtol=1e-11,ftol=1e-11)
    gap,initial,date=trial(fit.x);error=float(np.linalg.norm(gap)*1000)
    def injection(c3):return math.sqrt(c3+2*EARTH_MU/parking_radius)-math.sqrt(EARTH_MU/parking_radius)
    return dict(converged=bool(error<.1),boundary_velocity_gap_mps=error,launch_date=launch,arrival_date=arrival,
        direct_launch_c3_km2_s2=float(fit.x[3]),lunar_launch_c3_km2_s2=p['launch_c3_km2_s2'],
        direct_injection_kms=injection(fit.x[3]),lunar_injection_kms=injection(p['launch_c3_km2_s2']),
        injection_saving_mps=(injection(fit.x[3])-injection(p['launch_c3_km2_s2']))*1000,
        comparison='Same dates and parking altitude; free parking plane; finite Earth escape; first destination only.')


def departure_samples(result,earth,moon):
    """Heliocentric states through first destination; exact Moon periapsis included.

    This is a study CSV: it ends at the first planet's center and must not be
    represented as a finite-radius arrival or a Celestia-ready complete route.
    """
    p=result['patch'];pieces=[]
    def arc(a,b,y,mu,center,spacing):
        ts=np.unique(np.r_[a,np.arange(a,b,spacing),b])
        ys=np.array([propagate(y,(t-a)*DAY,mu)+center(t) for t in ts])
        pieces.append(np.c_[ts,ys])
    arc(p['launch_date'],p['entry_date'],p['launch_state'],EARTH_MU,earth,.02)
    center=lambda t:earth(t)+moon(t)
    for a,b,y in [(p['entry_date'],p['epoch'],p['moon']['entry']),
                  (p['epoch'],p['exit_date'],p['moon']['peri_state'])]:
        arc(a,b,y,MOON_MU,center,max(10/DAY,(b-a)/100))
    arc(p['exit_date'],p['escape_date'],p['exit_parent_state'],EARTH_MU,earth,.02)
    first=result['arcs'][0]
    for piece in first.get('pieces',[first]):
        arc(piece['start_jd'],piece['end_jd'],np.r_[piece['r'],piece['v']],MU_SUN,lambda t:np.zeros(6),1.)
    rows=np.vstack(pieces);rows=rows[np.r_[True,np.diff(rows[:,0])>1e-10]]
    if not np.isfinite(rows).all():raise ValueError('Nonfinite lunar study samples')
    return rows
