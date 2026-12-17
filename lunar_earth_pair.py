"""A finite lunar-Earth return: solar cruise -> Moon -> Earth -> solar cruise.

The Moon and following Earth periapsis belong to one geocentric encounter.
An Earth-to-Earth solar revolution is never inserted between them.
"""
import math
import numpy as np
from scipy.optimize import least_squares
from ephemeris import BODIES,DAY,MU_SUN
from dynamics import lambert
from lunar_departure import EARTH_MU,EARTH_RADIUS,MOON_MU,MOON_RADIUS,perigee_time
from moon_flyby_bridge import BridgeSystem,encounter_patch,propagate,unit

SYSTEM=BridgeSystem(EARTH_MU,EARTH_RADIUS,MOON_MU,MOON_RADIUS)


def paired_patch(epoch,angles,vinf,altitude,earth,moon,earth_first=False):
    p=encounter_patch(epoch,angles,vinf,altitude,earth,moon,SYSTEM)
    # On the outbound branch the Earth periapsis is on the pre-Moon conic.
    # Both lunar boundaries must be moving away from Earth (toward it for MoE).
    direction=1 if earth_first else -1
    for side in ('inbound','outbound'):
        state=p[side]['parent_local_state']
        if direction*(state[:3]@state[3:])<=0:
            raise ValueError('Moon crossing is on the wrong side of Earth closest approach')
    inside=p['inbound' if earth_first else 'outbound'];y=inside['parent_local_state']
    radius,dt,_=perigee_time(np.r_[y[:3],direction*y[3:]])
    date=inside['moon_boundary_date']-direction*dt/DAY
    if not min(epoch,inside['date'])<date<max(epoch,inside['date']):
        raise ValueError('Earth periapsis is outside the coupled encounter')
    p.update(earth_periapsis_jd_tdb=date,earth_periapsis_state=propagate(y,-direction*dt,EARTH_MU),
        earth_altitude_km=radius-EARTH_RADIUS,pair_gap_hours=abs(date-epoch)*24,earth_first=earth_first)
    return p


class PairProblem:
    def __init__(self,reference,solar,moon,altitude=100.,constraints=None,cancel=lambda:False,dsm_legs=None,earth_first=False):
        if reference['bodies'][:2]!=['Earth','Earth']:raise ValueError('A MoE pair needs a returning Earth reference')
        self.reference=reference;self.solar=solar;self.moon=moon;self.altitude=altitude
        self.primary_dimension=len(reference['bodies'])+4;self.dsm_legs=list(dsm_legs or [])
        self.constraints=constraints or {};self.cancel=cancel;self.calls=0
        self.earth_first=earth_first
        self.epoch=reference['dates_jd_tdb'][1]+(1. if earth_first else -1.)
        self.dates=np.asarray(reference['dates_jd_tdb'][2:],float)
        self.retime=np.array([min(100.,18+25*i) for i in range(len(self.dates))])

    def trial(self,x):
        p=paired_patch(self.epoch+x[0],x[1:4],math.exp(x[4]),self.altitude,lambda t:self.solar('Earth',t),self.moon,self.earth_first)
        launch=self.reference['dates_jd_tdb'][0]+x[5]
        if launch>=p['inbound']['date']-60:raise ValueError('A lunar-Earth return requires an initial solar cruise')
        origin=self.solar('Earth',launch);incoming=p['inbound'];outgoing=p['outbound']
        from lunar_dsm import leg,controls
        initial_arc,burn=leg(launch,origin,incoming['date'],incoming['heliocentric_state'],self.reference['branches'][0],'Earth SOI entry',0,controls(self,x,0))
        va=initial_arc['v'];vb=initial_arc['arrival_velocity'];dsms=[] if burn is None else [burn]
        launch_vinf=va-origin[3:];c3=float(launch_vinf@launch_vinf)
        arcs=[initial_arc]
        boundaries=[vb-incoming['heliocentric_state'][3:]];gaps=[];turns=[]
        state=outgoing['heliocentric_state'];start=outgoing['date'];dates=self.dates+x[6:self.primary_dimension]
        for i,(body,date) in enumerate(zip(self.reference['bodies'][2:],dates)):
            target=self.solar(body,date)
            arc,burn=leg(start,state,float(date),target,self.reference['branches'][i+1],body,i+1,controls(self,x,i+1))
            v=arc['v'];w=arc['arrival_velocity']
            if burn:dsms.append(burn)
            if i==0:boundaries.append(v-state[3:])
            else:
                previous=self.reference['bodies'][i+1];u=arcs[-1]['arrival_velocity']-state[3:];z=v-state[3:]
                a=np.linalg.norm(u);b=np.linalg.norm(z);angle=math.acos(float(np.clip(u@z/(a*b),-1,1)))
                mu=BODIES[previous][1];floor=BODIES[previous][2]+self.constraints.get('minimum_altitude_km',{}).get(previous,200.)
                limit=2*math.asin(1/(1+floor*max(a,b)**2/mu));gaps.append(a-b);turns.append(max(0.,angle-limit))
            arcs.append(arc)
            state=target;start=float(date)
        return dict(model_kind='lunar_earth_pair',patch=p,dsms=dsms,dsm_legs=self.dsm_legs,launch_date=launch,launch_c3_km2_s2=c3,
            launch_vinf_vector_kms=launch_vinf,arcs=arcs,boundary_gaps_kms=np.r_[*boundaries],flyby_gaps_kms=np.array(gaps),
            turn_violations=np.array(turns),dates=dates,arrival_vinf_kms=float(np.linalg.norm(arcs[-1]['arrival_velocity']-state[3:])))

    def residual(self,x,optimize=True):
        if self.cancel():raise InterruptedError('Lunar-Earth return search stopped')
        from lunar_event_windows import residual as date_residual,residual_size
        self.calls+=1;count=len(self.reference['bodies']);size=2*count+10+(2 if self.dsm_legs else 0)+(1 if optimize else 0)+residual_size(self)
        try:
            q=self.trial(x);p=q['patch'];c=self.constraints
            lo,hi=c.get('launch_jd',[-math.inf,math.inf]);a,b=c.get('arrival_window_jd') or [-math.inf,math.inf]
            bounds=[max(0.,lo-q['launch_date'])/2,max(0.,q['launch_date']-hi)/2,
                max(0.,c.get('effective_min_c3',0)-q['launch_c3_km2_s2'])/.1,max(0.,q['launch_c3_km2_s2']-c.get('max_c3',math.inf))/.1,
                max(0.,(q['dates'][-1]-q['launch_date'])/365.25-c.get('max_years',math.inf)),
                max(0.,q['arrival_vinf_kms']-c.get('max_arrival_vinf_kms',math.inf)),max(0.,a-q['dates'][-1])/2,max(0.,q['dates'][-1]-b)/2]
            v=np.r_[q['boundary_gaps_kms']/.02,q['flyby_gaps_kms']/.01,q['turn_violations']/.01,
                max(0.,c.get('minimum_altitude_km',{}).get('Earth',200)-p['earth_altitude_km'])/1000,
                max(0.,p['pair_gap_hours']-c.get('lunar_earth_max_gap_hours',48.))/6,bounds]
            from lunar_dsm import budget
            v=np.r_[v,budget(self,q),date_residual(self,q)]
            if optimize:v=np.r_[v,q['launch_c3_km2_s2']/2000+sum(b['magnitude_kms'] for b in q['dsms'])/100.]
            return v
        except (ValueError,RuntimeError,OverflowError,ZeroDivisionError,AssertionError):return np.full(size,1e5)

    def solve(self,seed,max_nfev=200):
        low=np.r_[-25,-4*math.pi,-1.56,-4*math.pi,math.log(.1),-30,-self.retime]
        high=np.r_[25,4*math.pi,1.56,4*math.pi,math.log(30),30,self.retime]
        from lunar_dsm import bounds,budget
        lo,hi=bounds(self);low=np.r_[low,lo];high=np.r_[high,hi]
        from lunar_event_windows import fit,satisfied
        controls=fit(self,seed,low,high,max_nfev,paired=True)
        q=self.trial(controls);p=q['patch'];gap=max(np.linalg.norm(q['boundary_gaps_kms'][:3]),np.linalg.norm(q['boundary_gaps_kms'][3:]),max(abs(q['flyby_gaps_kms']),default=0.))*1000
        q.update(controls=controls,reference=self.reference,evaluations=self.calls,maximum_velocity_gap_mps=gap,
            feasible=bool(gap<.1 and p['earth_altitude_km']>=self.constraints.get('minimum_altitude_km',{}).get('Earth',200)-1e-5 and
                0<p['pair_gap_hours']<=self.constraints.get('lunar_earth_max_gap_hours',48.)+1e-7 and max(q['turn_violations'],default=0.)<1e-7 and not np.any(budget(self,q)>1e-6) and satisfied(self,q)))
        return q

    def initial(self,offset,beta):
        from system_ops import hyperbola
        from integrate_export import rotate
        ref=self.reference;t=ref['dates_jd_tdb'][1];launch=ref['dates_jd_tdb'][0]
        earth=self.solar('Earth',t);origin=self.solar('Earth',launch)
        _,v=lambert(origin[:3],earth[:3],t-launch,ref['branches'][0]);incoming=v-earth[3:]
        next_date=ref['dates_jd_tdb'][2];w,_=lambert(earth[:3],self.solar(ref['bodies'][2],next_date)[:3],next_date-t,ref['branches'][1]);outgoing=w-earth[3:]
        u=np.linalg.norm(incoming);angle=math.acos(float(np.clip(unit(incoming)@unit(outgoing),-1,1)))
        rp=EARTH_MU/u**2*(1/max(1e-6,math.sin(angle/2))-1)
        s=unit(incoming);axis=unit(np.cross(incoming,outgoing));base=unit(np.cross(s,[0.,0.,1.]));earth_beta=math.atan2(s@np.cross(base,axis),base@axis)
        epoch=self.epoch+offset;center=self.moon(epoch)
        earth_arc=hyperbola(incoming,earth_beta,max(EARTH_RADIUS+200,rp),np.linalg.norm(center[:3]),EARTH_MU,[0.,0.,1.])
        if self.earth_first:
            from lunar_resonance import return_angles
            from lunar_dsm import initial
            local=earth_arc['exit'][3:]-center[3:]
            angles=return_angles(local,beta,center,self.altitude,True)
            return np.r_[offset,angles,math.log(np.linalg.norm(local)),0.,np.zeros(len(self.dates)),initial(self)]
        local=earth_arc['entry'][3:]-center[3:]
        lunar=hyperbola(local,beta,MOON_RADIUS+self.altitude,np.linalg.norm(center[:3])*(MOON_MU/EARTH_MU)**.4,MOON_MU,np.cross(center[:3],center[3:]))
        y=lunar['peri_state'];r=unit(y[:3]);lon=math.atan2(r[1],r[0]);lat=math.asin(r[2]);east=np.array([-math.sin(lon),math.cos(lon),0.]);north=np.cross(r,east)
        from lunar_dsm import initial
        return np.r_[offset,lon,lat,math.atan2(y[3:]@north,y[3:]@east),math.log(np.linalg.norm(local)),0.,np.zeros(len(self.dates)),initial(self)]


def encounter_arcs(p,earth):
    """Chronological planet/moon two-body coasts for replay, preview and export."""
    before,after=p['inbound'],p['outbound']
    a=before['date'];b=before['moon_boundary_date'];c=after['moon_boundary_date'];d=after['date']
    peri=p['earth_periapsis_jd_tdb']
    entrance=before['heliocentric_state']-earth(a)
    escape=after['heliocentric_state']-earth(d)
    def coast(start,end,y,z,split):
        if split:
            if not start<peri<end:raise ValueError('Earth periapsis lies outside its coast')
            yield 'Earth',start,peri,y,p['earth_periapsis_state']
            yield 'Earth',peri,end,p['earth_periapsis_state'],z
        else:
            yield 'Earth',start,end,y,z
    yield from coast(a,b,entrance,before['parent_local_state'],p.get('earth_first',False))
    yield 'Moon',b,p['epoch'],before['moon_local_state'],p['peri_state']
    yield 'Moon',p['epoch'],c,p['peri_state'],after['moon_local_state']
    yield from coast(c,d,after['parent_local_state'],escape,not p.get('earth_first',False))


def audit_pair(q,solar,moon,constraints):
    from scipy.integrate import solve_ivp
    p=q['patch'];checks=[]
    def check(name,y,dt,mu,expected):
        def rhs(t,z):return np.r_[z[3:],-mu*z[:3]/np.linalg.norm(z[:3])**3]
        fit=solve_ivp(rhs,(0.,dt),np.asarray(y,float),method='DOP853',rtol=2e-12,atol=np.r_[np.full(3,1e-7),np.full(3,1e-12)])
        if not fit.success:raise ValueError(fit.message)
        checks.append(dict(arc=name,position_error_km=float(np.linalg.norm(fit.y[:3,-1]-expected[:3])),velocity_error_mps=float(np.linalg.norm(fit.y[3:,-1]-expected[3:])*1000)))
    before,after=p['inbound'],p['outbound'];earth=lambda t:solar('Earth',t)
    for i,(body,a,b,y,z) in enumerate(encounter_arcs(p,earth)):
        check(body+' coast '+str(i+1),y,(b-a)*DAY,EARTH_MU if body=='Earth' else MOON_MU,z)
    from lunar_dsm import cruise_arcs
    for i,arc in enumerate(cruise_arcs(q)):
        endpoint=np.r_[arc.get('end_position_km',before['heliocentric_state'][:3] if arc['body']=='Earth SOI entry' else solar(arc['body'],arc['end_jd'])[:3]),arc['arrival_velocity']]
        check('Solar leg '+str(i+1),np.r_[arc['r'],arc['v']],(arc['end_jd']-arc['start_jd'])*DAY,MU_SUN,endpoint)
    join=max(np.linalg.norm(a['parent_local_state']-moon(a['moon_boundary_date'])-a['moon_local_state']) for a in (before,after))
    gap=abs(p['earth_periapsis_jd_tdb']-p['epoch'])*24
    okay=q['feasible'] and 0<gap<=constraints.get('lunar_earth_max_gap_hours',48.)+1e-7 and join<1e-6 and all(a['position_error_km']<1 and a['velocity_error_mps']<.1 for a in checks)
    return dict(passed=bool(okay),model_kind='lunar_earth_pair',pair_gap_hours=gap,arcs=checks,frame_join_state_error=float(join),nbody_validated=False)


def pair_samples(q,solar,moon):
    p=q['patch'];before,after=p['inbound'],p['outbound'];earth=lambda t:solar('Earth',t);pieces=[]
    def arc(a,b,y,mu,center,spacing):
        dates=np.unique(np.r_[a,np.arange(a,b,spacing),b]);states=np.array([propagate(y,(t-a)*DAY,mu)+center(t) for t in dates]);pieces.append(np.c_[dates,states])
    for body,a,b,y,_ in encounter_arcs(p,earth):
        if body=='Moon':arc(a,b,y,MOON_MU,lambda t:earth(t)+moon(t),60/DAY)
        else:arc(a,b,y,EARTH_MU,earth,.005 if p['earth_periapsis_jd_tdb'] in (a,b) else .02)
    rows=np.vstack(pieces);return rows[np.r_[True,np.diff(rows[:,0])>1e-10]]
