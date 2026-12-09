"""Small, encounter-local Celestia osculating orbits from geometric JPL states."""
from pathlib import Path
import math,re
import numpy as np
from ephemeris import AU,DAY,MU_SUN,atomic_json

TAU=2*math.pi


def eccentric_anomaly(mean,e):
    # Match Celestia's low-eccentricity five fixed-point iterations exactly.
    value=mean
    if e<.2:
        for _ in range(5):value=mean+e*math.sin(value)
    else:
        for _ in range(15):value-=(value-e*math.sin(value)-mean)/(1-e*math.cos(value))
    return value


def from_state(state,epoch,mu):
    y=np.asarray(state,dtype=float)
    if y.shape!=(6,) or not np.isfinite(y).all() or not math.isfinite(mu) or mu<=0:raise ValueError('Require a finite bound state and positive central GM')
    r,v=y[:3],y[3:];radius=np.linalg.norm(r);h=np.cross(r,v);hn=np.linalg.norm(h)
    if radius<=0 or hn<=1e-12:raise ValueError('Radial states do not define a Keplerian orbit')
    a=1/(2/radius-float(v@v)/mu);ev=np.cross(v,h)/mu-r/radius;e=float(np.linalg.norm(ev))
    if a<=0 or e>=1:raise ValueError('This analytic body patch requires a bound elliptical orbit')
    axis=h/hn;inc=math.atan2(math.hypot(axis[0],axis[1]),axis[2]);node=math.atan2(axis[0],-axis[1]) if math.sin(inc)>1e-13 else 0.
    asc=np.array([math.cos(node),math.sin(node),0.]);cross=np.cross(axis,asc)
    arg=math.atan2(ev@cross,ev@asc) if e>1e-13 else 0.
    p=asc*math.cos(arg)+cross*math.sin(arg);q=np.cross(axis,p)
    eccentric=math.atan2(float(r@q)/(a*math.sqrt(1-e*e)),float(r@p)/a+e)
    mean=eccentric-e*math.sin(eccentric);mathematical_mean=mean
    # Celestia uses a fixed iteration count rather than a converged root for
    # e<0.2. Correct its tiny phase bias so its *rendered* state matches at epoch.
    if e<.2:
        for _ in range(4):
            x=mean;derivative=1.
            for _ in range(5):derivative=1+e*math.cos(x)*derivative;x=mean+e*math.sin(x)
            mean-=(x-eccentric)/derivative
    return dict(Epoch=float(epoch),SemiMajorAxis=float(a/AU),Period=float(TAU*math.sqrt(a**3/mu)/DAY/365.25),Eccentricity=e,
        Inclination=math.degrees(inc),AscendingNode=math.degrees(node)%360,ArgOfPericenter=math.degrees(arg)%360,MeanAnomaly=math.degrees(mean)%360,
        central_gm_km3_s2=mu,celestia_phase_compensation_deg=math.degrees(mean-mathematical_mean))


def state_at(elements,epoch):
    a=elements['SemiMajorAxis']*AU;e=elements['Eccentricity'];n=TAU/(elements['Period']*365.25*DAY)
    m=math.radians(elements['MeanAnomaly'])+(epoch-elements['Epoch'])*DAY*n;E=eccentric_anomaly(m,e)
    inc,node,arg=[math.radians(elements[k]) for k in ('Inclination','AscendingNode','ArgOfPericenter')]
    asc=np.array([math.cos(node),math.sin(node),0.]);cross=np.array([-math.sin(node)*math.cos(inc),math.cos(node)*math.cos(inc),math.sin(inc)])
    p=asc*math.cos(arg)+cross*math.sin(arg);q=-asc*math.sin(arg)+cross*math.cos(arg)
    cos,sin=math.cos(E),math.sin(E);b=a*math.sqrt(1-e*e);rate=n/(1-e*cos)
    return np.r_[a*(cos-e)*p+b*sin*q,rate*(-a*sin*p+b*cos*q)]


FIELDS=('Epoch','SemiMajorAxis','Period','Eccentricity','Inclination','AscendingNode','ArgOfPericenter','MeanAnomaly')


def orbit_text(elements):
    return ' EllipticalOrbit {\n'+'\n'.join(f'  {k} {elements[k]:.17g}' for k in FIELDS)+'\n }'


def parse_orbit(text):
    return {key:float(re.search(r'\b'+key+r'\s+([-+.0-9eE]+)',text)[1]) for key in FIELDS}


def create_patch(root,body,props,epochs,jpl_state,mu,sources,half_days=3.,*,center='Sol',one_period=False):
    """Restore the original Celestia orbit between short independent windows."""
    epochs=sorted(set(map(float,epochs)))
    if not epochs:raise ValueError('Keplerian patch needs an encounter epoch')
    old='\n'.join(props.values());spin='\n'.join(v for k,v in props.items() if k not in ('OrbitFrame','EllipticalOrbit','CustomOrbit'))
    windows=[];text=[];previous_end=-math.inf
    for i,t in enumerate(epochs):
        original=np.asarray(jpl_state(t));elements=from_state(original,t,mu)
        period_days=elements['Period']*365.25;half=period_days/2 if one_period else half_days
        start=max(t-half,(epochs[i-1]+t)/2 if i else -math.inf);end=min(t+half,(t+epochs[i+1])/2 if i+1<len(epochs) else math.inf)
        # Celestia uses AU/years for solar children, km/days for planetary children.
        written=dict(elements)
        if center!='Sol':written['SemiMajorAxis']*=AU;written['Period']*=365.25
        ellipse=orbit_text(written);serialized=parse_orbit(ellipse)
        if center!='Sol':serialized['SemiMajorAxis']/=AU;serialized['Period']/=365.25
        rendered=state_at(serialized,t);dp=float(np.linalg.norm(rendered[:3]-original[:3]));dv=float(np.linalg.norm(rendered[3:]-original[3:])*1000)
        if dp>.001 or dv>.001:raise ValueError(f'{body} Keplerian state conversion failed the 1 m / 1 mm/s epoch check')
        checks=np.linspace(start,end,25);drift=np.array([state_at(serialized,x)-jpl_state(x) for x in checks])
        windows.append(dict(epoch_jd_tdb=t,start_jd_tdb=start,end_jd_tdb=end,elements=elements,celestia_elements=written,state_km_kms=original.tolist(),
            orbital_period_days=period_days,requested_window_days=2*half,overlap_clipped=(end-start)<2*half-1e-8,
            epoch_position_residual_km=dp,epoch_velocity_residual_mps=dv,maximum_checked_drift_km=float(np.linalg.norm(drift[:,:3],axis=1).max()),
            maximum_checked_velocity_drift_mps=float(np.linalg.norm(drift[:,3:],axis=1).max()*1000)))
        # Adjacent fitted windows need no zero-duration stock-orbit phase.
        if start>previous_end+1e-10:text.append(f' {{ Ending {start:.12f}\n{old}\n }}')
        text.append(f' {{ Ending {end:.12f}\n OrbitFrame {{ EclipticJ2000 {{ Center "{center}" }} }}\n{ellipse}\n{spin}\n }}')
        previous_end=end
    text.append(' {\n'+old+'\n }');file='jpl_'+body.casefold()+'_patch.ssc'
    units='AU, Julian years' if center=='Sol' else 'km, days'
    (Path(root)/file).write_text(f'# Encounter-local osculating orbit; JPL state exact at epoch. {units}, degrees.\nModify "{body}" "{center}"\n{{\n Timeline [\n'+'\n'.join(text)+'\n ]\n}\n',encoding='utf-8')
    return dict(body=body,center=center,model='encounter_osculating_keplerian',files=[file],windows=windows,start_jd_tdb=windows[0]['start_jd_tdb'],end_jd_tdb=windows[-1]['end_jd_tdb'],
        one_orbital_period_per_encounter=one_period,
        rows=0,maximum_active_rows=0,ephemeris_sources={body:sources},original_properties=props,
        note='Original Celestia orbit outside each window. JPL position and velocity matched at each encounter epoch; two-body drift increases away from epoch. Celestia low-e fixed-iteration phase bias corrected.')


def patch_state(patch,root,epoch):
    """Evaluate the actual written orbit, rather than trusting report vectors."""
    root=Path(root)
    if patch.get('model')=='encounter_osculating_keplerian':
        window=next((w for w in patch['windows'] if w['start_jd_tdb']<=epoch<=w['end_jd_tdb']),None)
        if window is None:raise ValueError('Epoch outside the local Keplerian patch windows')
        text=(root/patch['files'][0]).read_text(encoding='utf-8')
        for block in re.findall(r'\bEllipticalOrbit\s*\{[^{}]*\}',text):
            try:elements=parse_orbit(block)
            except (AttributeError,TypeError):continue
            if elements['Epoch']==window['epoch_jd_tdb']:
                if patch.get('center','Sol')!='Sol':elements['SemiMajorAxis']/=AU;elements['Period']/=365.25
                return state_at(elements,epoch)
        raise ValueError('The written SSC has no matching encounter orbit')
    from scipy.interpolate import CubicHermiteSpline
    parts=patch.get('playback_chunks')
    if parts:
        part=next(p for p in parts if p['start_jd_tdb']<=epoch<=p['end_jd_tdb']);source=part['source']
    else:source=next(f for f in patch['files'] if f.endswith('.xyzv'))
    data=np.loadtxt(root/source,ndmin=2);seconds=(data[:,0]-epoch)*DAY
    if not seconds[0]<=0<=seconds[-1]:raise ValueError('Epoch outside the written patch')
    curve=CubicHermiteSpline(seconds,data[:,1:4],data[:,4:],extrapolate=False)
    return np.r_[curve(0),curve(0,1)]
