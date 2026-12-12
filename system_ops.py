"""Bounded, finite-radius patched-conic moon-tour prototype.

States are planet-centered ECLIPJ2000 km/km/s; epochs are JD TDB.  A tour
starts at the *actual finite export* arrival state. All changes of velocity
are explicit impulses. Parent-only Kepler arcs join finite moon-only
hyperbolae at the moon's Laplace SOI, translated by geometric JPL vectors.
This is a preliminary mission-design model, not an n-body tour validation.
"""
import bootstrap  # noqa: F401
from pathlib import Path
import csv,json,math,os,subprocess,time
import numpy as np
from scipy.optimize import least_squares,minimize_scalar
from lamberthub import izzo2015
from dynamics import kepler
from ephemeris import BODIES,DAY,Ephemerides,atomic_json,calendar
from arrival_geometry import planet_pole,inclination_bounds,unit
from moon_targets import canonical_parent,target_options

from system_bodies import ensure_parent,supported_parents,body_pole,has_known_pole
SUPPORTED=tuple(supported_parents())
_DEFAULT_APO={'Jupiter':15000000.,'Saturn':12000000.,'Uranus':6000000.,'Neptune':7000000.}
_DEFAULT_PERI={'Jupiter':200000.,'Saturn':180000.,'Uranus':70000.,'Neptune':10000.}
_MAIN={'Jupiter':['501','502','503','504'],'Saturn':['606','605','604','603','602'],
       'Uranus':['701','702','703','704','705'],'Neptune':['801'],
       'Earth':['301'],'Mars':['401','402'],'Pluto':['901','902','903','904','905']}


def normalize_options(options,parent=None,*,planner_defaults=True):
    if not isinstance(options,dict):raise ValueError('System options must be an object')
    parent=canonical_parent(parent or options.get('parent') or 'Jupiter')
    parent=ensure_parent(parent)
    available_moons=usable_moons(parent)
    default_ids=[m['id'] for m in available_moons if m['group']=='main']
    radius=BODIES[parent][2]
    default_peri=_DEFAULT_PERI.get(parent,max(BODIES[parent][3],min(200.,radius*.2)))
    default_apo=_DEFAULT_APO.get(parent,max(10*radius,radius+default_peri+1000.))
    aliases={'periapsis_altitude_km':'capture_periapsis_altitude_km','apoapsis_radius_km':'capture_apoapsis_km',
             'max_flybys':'max_encounters','minimum_moon_altitude_km':'min_moon_altitude_km',
             'moons':'moon_ids','low_inclination':'prefer_low_inclination'}
    values={aliases.get(k,k):v for k,v in options.items()}
    mode=values.get('planner_mode','automatic' if values.get('automatic_goal','manual')!='manual' else 'manual')
    if mode not in ('automatic','manual'):raise ValueError('Invalid system planner mode')
    if mode=='automatic' and planner_defaults:
        # Automatic requests have their own settings. Never inherit an invisible
        # hard limit, focused-only moon list or correction cap from manual mode.
        goal=values.get('automatic_goal','encounters')
        if goal not in ('encounters','priority','moon_capture','radius_match'):raise ValueError('Choose an automatic mission goal')
        keys=('duration_days','wet_mass_kg','chemical_isp_seconds','max_propellant_fraction',
              'moon_capture_max_burn_mps','target_orbit_radius_km','moon_capture_altitude_km',
              'priority_moon_id',
              '_reference_pole','_reference_name','_prior_moon_counts')
        values={key:values[key] for key in keys if key in values}
        priority=values.get('priority_moon_id') if goal in ('priority','moon_capture') else None
        if goal in ('priority','moon_capture') and not priority:raise ValueError('Choose a moon for this automatic goal')
        values.update(planner_mode=mode,automatic_goal=goal,tour_objective='encounters' if goal=='priority' else goal,
            priority_moon_id=priority,moon_ids=list(dict.fromkeys(default_ids+([str(priority)] if priority else []))),
            focus_moon_id=None,reference_plane='target_moon' if priority else 'auto',reference_moon_id=priority,
            correction_cap_mps=100.,orbit_shaping_cap_mps=50.,samples_per_moon=36,beam_width=4,max_encounters=None,
            allow_periapsis_raise=True,resonant_returns=True,retarget_arrival_plane=True,
            balance_moon_visits=goal=='encounters',compute_backend='auto')
    elif mode=='manual':values['automatic_goal']='manual'
    if mode=='automatic':
        values['max_inclination_deg']=None
        values['max_encounter_inclination_change_deg']=None
    out=dict(parent=parent,planner_mode=mode,duration_days=365.,capture_periapsis_altitude_km=default_peri,
        capture_apoapsis_km=default_apo,capture_burn_cap_mps=3000.,correction_cap_mps=150.,
        max_total_correction_mps=500.,min_moon_altitude_km=1. if parent=='Mars' else (200. if parent in _DEFAULT_APO else 25.),max_encounters=None if available_moons else 0,
        samples_per_moon=24,beam_width=4,moon_ids=default_ids,prefer_low_inclination=True,reference_plane='auto',tour_objective='balanced',resonant_returns=True,compute_backend='auto',balance_moon_visits=False)
    limits={'duration_days':(1.,3652.5),'capture_periapsis_altitude_km':(BODIES[parent][3],1e7),
        'capture_apoapsis_km':(BODIES[parent][2]+BODIES[parent][3]+1.,1e8),
        'capture_burn_cap_mps':(1.,20000.),'correction_cap_mps':(0.,2000.),
        'max_total_correction_mps':(0.,10000.),'min_moon_altitude_km':(1.,100000.),
        'samples_per_moon':(6,96),'beam_width':(1,8)}
    for key,(low,high) in limits.items():
        value=float(values.get(key,out[key]))
        if not math.isfinite(value) or not low<=value<=high:raise ValueError(f'{key} must be between {low:g} and {high:g}')
        if key in ('max_encounters','samples_per_moon','beam_width'):
            if value!=int(value):raise ValueError(key+' must be an integer')
            value=int(value)
        out[key]=value
    count=values.get('max_encounters',out['max_encounters'])
    out['orbit_shaping_cap_mps']=float(values.get('orbit_shaping_cap_mps',out['correction_cap_mps']))
    if not math.isfinite(out['orbit_shaping_cap_mps']) or not 0<=out['orbit_shaping_cap_mps']<=2000:raise ValueError('Invalid orbit-shaping burn cap')
    if count is None or (isinstance(count,str) and not count.strip()):
        out['max_encounters']=None  # Continue until time, feasible assists or budget runs out.
    else:
        if isinstance(count,bool):raise ValueError('Moon encounter limit must be a nonnegative integer or blank')
        count=float(count)
        if not math.isfinite(count) or count<0 or count!=int(count):
            raise ValueError('Moon encounter limit must be a nonnegative integer or blank')
        out['max_encounters']=int(count)
    if out['capture_apoapsis_km']<=BODIES[parent][2]+out['capture_periapsis_altitude_km']:
        raise ValueError('Capture apoapsis must exceed periapsis radius')
    preferred=values.get('prefer_low_inclination',True)
    if not isinstance(preferred,bool):raise ValueError('Low-inclination preference must be boolean')
    out['prefer_low_inclination']=preferred
    out['retarget_arrival_plane']=values.get('retarget_arrival_plane',True)
    if not isinstance(out['retarget_arrival_plane'],bool):raise ValueError('Arrival B-plane retargeting must be boolean')
    selected=values.get('moon_ids',out['moon_ids'])
    if not isinstance(selected,list):raise ValueError('Select moon IDs as a list')
    available={str(m['id']):m for m in usable_moons(parent)}
    selected=list(dict.fromkeys(str(v) for v in selected))
    if any(v not in available for v in selected):raise ValueError('A selected moon lacks a supported gravity/radius model')
    focus=values.get('focus_moon_id')
    if focus not in (None,''):
        focus=str(focus)
        if focus not in available:raise ValueError('Focused moon does not belong to this system or lacks a supported radius')
        selected=[focus]
    else:focus=None
    out.update(moon_ids=selected,focus_moon_id=focus)
    priority=values.get('priority_moon_id')
    priority=str(priority) if priority not in (None,'') else None
    if priority is not None and priority not in selected:raise ValueError('Priority moon must be one of the selected encounter moons')
    out['priority_moon_id']=priority
    out['priority_moon_name']=available[priority]['name'] if priority else None
    if not selected and out['max_encounters']!=0:raise ValueError('Select at least one moon or set maximum encounters to zero')
    for key in ('prefer_outer_jovian_moons','allow_periapsis_raise'):
        out[key]=values.get(key,True)
        if not isinstance(out[key],bool):raise ValueError(key+' must be boolean')
    altitude=float(values.get('moon_capture_altitude_km',25.))
    if not math.isfinite(altitude) or not 1<=altitude<=100000:raise ValueError('Moon insertion altitude must be between 1 and 100000 km')
    out['moon_capture_altitude_km']=altitude
    out['automatic_goal']=values.get('automatic_goal','manual')
    if out['automatic_goal'] not in ('manual','encounters','priority','moon_capture','radius_match'):raise ValueError('Invalid automatic mission goal')
    for key,default,low,high in [('wet_mass_kg',5000.,1.,1e9),('chemical_isp_seconds',318.,1.,10000.),
            ('max_propellant_fraction',.5,.01,.99),('moon_capture_max_burn_mps',1000.,0.,20000.),('target_orbit_radius_km',1000000.,1.,1e9)]:
        value=float(values.get(key,default))
        if not math.isfinite(value) or not low<=value<=high:raise ValueError('Invalid '+key)
        out[key]=value
    if mode=='automatic':
        allowance=-math.log1p(-out['max_propellant_fraction'])*9.80665*out['chemical_isp_seconds']
        out['capture_burn_cap_mps']=max(1.,min(out['capture_burn_cap_mps'],allowance))
        if out['automatic_goal']=='moon_capture':
            out['min_moon_altitude_km']=min(out['min_moon_altitude_km'],out['moon_capture_altitude_km'])
    for key,allowed in [('reference_plane',('auto','regular_moons','iau_north','Triton','target_moon')),('tour_objective',('balanced','encounters','circularize','radius_match','match_moon','moon_capture','shrink_apoapsis','lower_periapsis','inclination')),('compute_backend',('auto','gpu','cpu'))]:
        out[key]=values.get(key,out[key])
        if out[key] not in allowed:raise ValueError('Invalid '+key)
    if out['tour_objective'] in ('match_moon','moon_capture') and not (priority or focus):raise ValueError('Choose a priority or focused moon to match its orbit or minimize insertion')
    if out['tour_objective']=='radius_match' and out['target_orbit_radius_km']<=BODIES[parent][2]+BODIES[parent][3]:raise ValueError('Target circular-orbit radius must be outside the planet and its minimum altitude floor')
    out['allow_moon_disposal']=values.get('allow_moon_disposal',False)
    if not isinstance(out['allow_moon_disposal'],bool):raise ValueError('Moon-assisted disposal must be boolean')
    out['resonant_returns']=values.get('resonant_returns',True)
    if not isinstance(out['resonant_returns'],bool):raise ValueError('Resonant returns must be boolean')
    if out['reference_plane']=='Triton' and parent!='Neptune':raise ValueError('Triton reference is available only at Neptune')
    reference_id=values.get('reference_moon_id') or (focus if out['reference_plane']=='target_moon' else None)
    if out['reference_plane']=='Triton':out['reference_plane']='target_moon';reference_id='801'
    out['reference_moon_id']=str(reference_id) if reference_id not in (None,'') else None
    if out['reference_moon_id'] is not None and out['reference_moon_id'] not in {str(m['id']) for m in viewable_moons(parent)}:
        raise ValueError('Reference moon does not belong to this system')
    if out['reference_plane']=='target_moon' and out['reference_moon_id'] is None:raise ValueError('Choose a reference moon for its orbital plane')
    change=values.get('max_encounter_inclination_change_deg')
    if change is None or isinstance(change,str) and not change.strip():change=None
    else:
        if isinstance(change,bool):raise ValueError('Invalid encounter inclination-change limit')
        change=float(change)
        if not math.isfinite(change) or not 0<=change<=180:raise ValueError('Encounter inclination-change limit must be between 0 and 180 degrees, or blank')
    out['max_encounter_inclination_change_deg']=change
    if values.get('_reference_pole') is not None:out['_reference_pole']=unit(values['_reference_pole']).tolist()
    if values.get('_reference_name'):out['_reference_name']=str(values['_reference_name'])
    out['correction_budget_scope']=values.get('correction_budget_scope','tour_total')
    if out['correction_budget_scope'] not in ('tour_total','additional_leg'):raise ValueError('Invalid correction budget scope')
    out['balance_moon_visits']=values.get('balance_moon_visits',False)
    if not isinstance(out['balance_moon_visits'],bool):raise ValueError('Balance moon visits must be boolean')
    prior=values.get('_prior_moon_counts',{})
    if not isinstance(prior,dict) or any(not isinstance(v,int) or isinstance(v,bool) or v<0 for v in prior.values()):raise ValueError('Invalid prior moon counts')
    out['_prior_moon_counts']={str(k):v for k,v in prior.items()}
    if not planner_defaults and values.get('_automatic_goal_scale') is not None:
        scale=float(values['_automatic_goal_scale'])
        if not math.isfinite(scale) or scale<=0:raise ValueError('Invalid automatic goal scale')
        out['_automatic_goal_scale']=scale
    from system_ops_limits import normalize as normalize_limits
    out.update(normalize_limits(values))
    if mode=='automatic':
        # Legacy automatic caps must not silently constrain a loaded tour or
        # its child searches. Plane drift is a ranking cost, not a hard gate.
        out['max_inclination_deg']=None
        out['max_encounter_inclination_change_deg']=None
        if not planner_defaults and values.get('_automatic_inclination_start_deg') is not None:
            origin=float(values['_automatic_inclination_start_deg'])
            if not math.isfinite(origin) or not 0<=origin<=180:raise ValueError('Invalid original automatic inclination')
            out['_automatic_inclination_start_deg']=origin
            speed=float(values['_automatic_plane_speed_kms']) if values.get('_automatic_plane_speed_kms') is not None else None
            if speed is not None:
                if not math.isfinite(speed) or speed<=0:raise ValueError('Invalid automatic plane speed')
                out['_automatic_plane_speed_kms']=speed
    return out


def usable_moons(parent):
    # Additional observed radii from NASA's Uranian Satellite Fact Sheet.
    radii={'Cordelia':20.,'Ophelia':21.,'Bianca':27.,'Cressida':41.,'Desdemona':35.,'Juliet':53.,'Portia':70.,'Rosalind':36.,'Belinda':45.,'Puck':81.,'Mab':12.,'Cupid':9.,'Perdita':13.,'Francisco':11.,'Caliban':36.,'Stephano':16.,'Trinculo':9.,'Sycorax':75.,'Margaret':10.,'Prospero':25.,'Setebos':24.,'Ferdinand':10.,'S2023_U1':4.}
    result=[]
    for moon in target_options(parent):
        m=dict(moon);m['gm']=float(m.get('gm') or 0);m['radius_km']=float(m.get('radius_km') or (radii.get(m['name'],0) if parent=='Uranus' else 0))
        if not m.get('targeting_available',True) or m['radius_km']<=0:continue
        major=_MAIN.get(parent,[v['id'] for v in target_options(parent) if v.get('targeting_available',True)][:4])
        m.update(group='main' if str(m['id']) in major else 'small',observation_only=m['gm']<=0)
        if parent=='Uranus' and m['name'] in radii:m['radius_source']='https://nssdc.gsfc.nasa.gov/planetary/factsheet/uraniansatfact.html'
        result.append(m)
    return result


def viewable_moons(parent):
    """A known Horizons identity suffices for display; GM/radius are optional."""
    usable={str(m['id']):m for m in usable_moons(parent)}
    return [dict(m,**dict(radius_km=float(m.get('radius_km') or 0),group='main' if str(m['id']) in _MAIN.get(parent,[]) else 'small'))
            if str(m['id']) not in usable else usable[str(m['id'])] for m in target_options(parent) if str(m['id']).isdigit()]


def prepare_reference(cache,parent,date,options,progress,cancel,previous=None):
    """Load only the original epoch when a moon defines the fixed plane."""
    pending=reference(parent,date,dict(options,_reference_pole=None))
    if pending['pole_vector'] is None:
        from system_ops_ephemerides import load
        moon=next(m for m in viewable_moons(parent) if str(m['id'])==pending['moon_id'])
        progress('Loading '+moon['name']+' reference plane at the original tour start...',phase='reference_plane')
        state,_=load(cache,parent,[moon],date,date+.1,progress,cancel,previous)
        return set_reference(parent,date,options,state)
    return set_reference(parent,date,options)


def encounter_altitudes(moon,soi,options):
    values=[options['min_moon_altitude_km']]
    if options.get('tour_objective')=='moon_capture' and str(moon['id'])==options.get('priority_moon_id'):
        altitude=options['moon_capture_altitude_km']
        if altitude>=values[0] and moon['radius_km']+altitude<.6*soi:
            values=list(dict.fromkeys([altitude]+values))
    if options.get('max_encounter_inclination_change_deg') is not None and soi>0:
        values+=sorted({round(f*soi-moon['radius_km'],6) for f in (.15,.4) if f*soi>moon['radius_km']+values[0]})
    return values


def check_encounter_inclination(before,after,parent,options):
    """Count targeting and flyby together, relative to the same fixed pole."""
    limit=options.get('max_encounter_inclination_change_deg')
    if limit is None:return None
    pole=np.asarray(options['_reference_pole'])
    a=orbit_elements(before,BODIES[parent][1],pole)['inclination_deg']
    b=orbit_elements(after,BODIES[parent][1],pole)['inclination_deg']
    change=abs(b-a)
    if change>limit+1e-7:raise ValueError(f'Encounter including targeting changes inclination by {change:.6g} degrees; maximum {limit:g} degrees')
    return change


def reference(parent,date,options,moon_state=None):
    from arrival_plane_objective import system_reference
    # Once fixed at the original epoch, comparison must not query that moon
    # again. It may be display-only and absent from encounter ephemerides.
    try:result=system_reference(parent,date,options,None if options.get('_reference_pole') is not None else moon_state)
    except ValueError:
        if has_known_pole(parent) or options.get('reference_plane')=='target_moon':raise
        result=dict(name='Ecliptic J2000 reference (equator unknown)',pole_vector=[0.,0.,1.],estimated=True,
            note='Spin pole unavailable; this reference is not the body equator. Choose a moon orbital plane when available.')
    if options.get('_reference_pole') is not None:result.update(pole_vector=options['_reference_pole'],name=options.get('_reference_name',result['name']),estimated=False)
    return result


def set_reference(parent,date,options,moon_state=None):
    result=reference(parent,date,dict(options,_reference_pole=None),moon_state)
    if result['pole_vector'] is None:raise ValueError('JPL moon state required to choose the reference plane')
    options.update(_reference_pole=result['pole_vector'],_reference_name=result['name'])
    return result


def arrival_conditions(state,parent,date,apoapsis_km=None):
    """Finite local incoming conditions and impulse thresholds, not V-infinity as delta-v."""
    y=np.asarray(state,float)
    if y.shape!=(6,) or not np.isfinite(y).all():raise ValueError('Require a finite incoming six-state')
    mu=BODIES[parent][1];r=float(np.linalg.norm(y[:3]));speed=float(np.linalg.norm(y[3:]))
    if r<=BODIES[parent][2]:raise ValueError('Arrival condition lies inside the planet')
    escape=math.sqrt(2*mu/r);energy2=speed*speed-escape*escape
    h=np.cross(y[:3],y[3:]);pole=body_pole(parent,date)
    inclination=float(np.degrees(np.arccos(np.clip(unit(h)@pole,-1,1)))) if np.linalg.norm(h)>1e-10 else None
    radial=float(y[:3]@y[3:]/r);tangent=math.sqrt(max(0.,speed*speed-radial*radial))
    result=dict(source='finite incoming state',estimated=False,date=calendar(date),julian_date_tdb=float(date),
        vinf_kms=math.sqrt(max(0.,energy2)) if energy2>=-1e-8 else None,inclination_deg=inclination,
        periapsis_radius_km=r,altitude_km=r-BODIES[parent][2],speed_kms=speed,radial_speed_kms=radial,
        escape_speed_kms=escape,escape_capture_threshold_mps=max(0.,speed-escape)*1000,
        threshold_note='Parabolic energy threshold; a bound orbit requires slightly more. Selected apoapsis and plane change cost extra.')
    if apoapsis_km is not None and apoapsis_km>r:
        selected_speed=math.sqrt(mu*(2/r-2/(r+apoapsis_km)))
        result['selected_apoapsis_minimum_capture_mps']=float(math.hypot(tangent-selected_speed,radial)*1000)
    return result


def describe(candidate,config,cache):
    q=json.loads(Path(candidate).read_text(encoding='utf-8')) if not isinstance(candidate,dict) else candidate
    parent=canonical_parent((q.get('bodies') or [''])[-1])
    try:parent=ensure_parent(parent)
    except ValueError as error:
        return dict(supported=False,ready=False,parent=parent,body=parent,moons=[],defaults={},
            reason=str(error))
    defaults=normalize_options({},parent);date=float(q['dates_jd_tdb'][-1] if q.get('dates_jd_tdb') else q['events'][-1]['julian_date_tdb'])
    arrival=dict(julian_date_tdb=date,date=calendar(date),vinf_kms=q.get('arrival_vinf_kms'),
        inclination_deg=None,estimated=True,source='Selected trajectory; finite arrival not yet exported')
    bounds=None;planet=None;uin=q.get('arrival_vinf_vector_kms')
    try:
        planet=np.asarray(q['events'][-1]['planet_state_km_kms'],float)
    except (KeyError,TypeError,IndexError):pass
    if planet is None:
        try:planet=Ephemerides(cache,[parent],date-.001,date+.001,2.).state(parent,date)
        except ValueError:pass
    if uin is None and planet is not None:
        try:
            seg=q['segments'][-1];_,v=kepler(np.array(seg['r']),np.array(seg['v']),(date-seg['start_jd'])*DAY)
            uin=v-planet[3:]
        except (ValueError,KeyError,TypeError,IndexError):pass
    if uin is not None and planet is not None:
        try:
            from integrate_export import plane_axis,rotate
            uin=np.asarray(uin,float);vinf=float(np.linalg.norm(uin));mu=BODIES[parent][1]
            bounds=inclination_bounds(uin,body_pole(parent,date));rp=BODIES[parent][2]+defaults['capture_periapsis_altitude_km']
            h=plane_axis(planet[:3],uin);alpha=math.asin(1/(1+rp*vinf*vinf/mu))
            tangent=rotate(unit(uin),h,alpha);radial=np.cross(tangent,h)
            estimate=np.r_[rp*radial,math.sqrt(vinf*vinf+2*mu/rp)*tangent]
            arrival=arrival_conditions(estimate,parent,date,defaults['capture_apoapsis_km'])
            arrival.update(estimated=True,source='Ideal incoming B-plane estimate; finite arrival will be verified')
        except (ValueError,TypeError):pass
    finite=config.get('_system_ops_finite_arrival')
    if isinstance(finite,dict) and finite.get('body')==parent:
        arrival=arrival_conditions(np.r_[finite['position_km'],finite['velocity_kms']],parent,
            float(finite['epoch_jd_tdb']),defaults['capture_apoapsis_km'])
        arrival['source']='Validated finite exported incoming state'
    from arrival_plane_objective import regular_pole
    ref=reference(parent,date,defaults)
    if uin is not None:bounds=inclination_bounds(uin,regular_pole(parent,date) if has_known_pole(parent) else body_pole(parent,date))
    if arrival.get('inclination_deg') is not None:arrival['reference_inclination_deg']=180.-arrival['inclination_deg'] if parent=='Uranus' else arrival['inclination_deg']
    return dict(inclination_reference=ref,supported=True,ready=True,parent=parent,body=parent,moons=usable_moons(parent),display_moons=viewable_moons(parent),defaults=defaults,
        arrival=arrival,inclination_bounds_deg=bounds,parent_mu_km3_s2=BODIES[parent][1],planet_radius_km=BODIES[parent][2],
        reason='A separate finite-arrival branch will be captured and searched. All insertion and targeting impulses are counted.',
        limitations='Primary/moon point masses and finite SOI patches; no J2, atmosphere or n-body validation. Binary systems (especially Pluto–Charon) and close asteroid orbits need higher-fidelity gravity. A missing spin pole uses a labeled Ecliptic J2000 reference.')


def orbit_elements(state,mu,pole=None):
    y=np.asarray(state,float);r=y[:3];v=y[3:];rr=np.linalg.norm(r);h=np.cross(r,v)
    energy=float(v@v/2-mu/rr);evec=np.cross(v,h)/mu-r/rr;e=float(np.linalg.norm(evec))
    p=float(h@h/mu);rp=p/(1+e);ra=p/(1-e) if energy<0 and e<1 else None
    a=-mu/(2*energy) if energy<0 else None
    return dict(periapsis_km=float(rp),apoapsis_km=float(ra) if ra is not None else None,
        eccentricity=e,semimajor_axis_km=float(a) if a else None,specific_energy_km2_s2=energy,
        period_days=float(2*math.pi*math.sqrt(a**3/mu)/DAY) if a else None,
        inclination_deg=float(np.degrees(np.arccos(np.clip(unit(h)@unit(pole),-1,1)))) if pole is not None else None)


def capture_state(incoming,parent,date,options):
    """Choose the lowest-inclination *explicit* insertion allowed by the cap.

    The finite arrival position is preserved. Lowering inclination changes the
    burn vector/cost; neither an equatorial arrival nor a free plane reset is
    assumed. Minimum-cost capture is always included in the choices.
    """
    mu=BODIES[parent][1];y=np.asarray(incoming,float);r,v=y[:3],y[3:];rr=np.linalg.norm(r)
    if rr<=BODIES[parent][2]:raise ValueError('Finite incoming state is below the planet surface')
    radial=unit(r);ref=reference(parent,date,options);normal=ref['pole_vector']
    if normal is None:
        if options['prefer_low_inclination']:raise ValueError('Load the chosen JPL moon reference before choosing capture inclination')
        normal=body_pole(parent,date)
    normal=np.asarray(normal,float)
    tangent=v-float(v@radial)*radial
    if np.linalg.norm(tangent)<1e-10:raise ValueError('Radial arrival needs a separate B-plane targeting stage')
    old=unit(tangent);target=np.cross(normal,radial);target=unit(target) if np.linalg.norm(target)>1e-12 else old
    # The h closest to the north pole is the prograde minimum-inclination plane.
    angle=math.atan2(float(radial@np.cross(old,target)),float(old@target))
    ra=options['capture_apoapsis_km']
    if ra<=rr:raise ValueError('Capture apoapsis must exceed the actual finite arrival radius')
    speed=math.sqrt(mu*(2/rr-2/(rr+ra)));cap=options['capture_burn_cap_mps']/1000
    def at(fraction):
        a=angle*fraction;direction=old*math.cos(a)+np.cross(radial,old)*math.sin(a)
        after=speed*direction;dv=after-v
        return np.r_[r,after],dv
    if np.linalg.norm(at(0)[1])>cap+1e-10:
        cost=np.linalg.norm(at(0)[1])*1000
        raise ValueError(f'Capture alone needs {cost:.1f} m/s, above the insertion cap. Raise the cap or select a lower-V∞ arrival.')
    fraction=0.
    if options['prefer_low_inclination']:
        lo,hi=0.,1.
        for _ in range(52):
            mid=(lo+hi)/2
            if np.linalg.norm(at(mid)[1])<=cap:lo=mid
            else:hi=mid
        fraction=lo
    state,dv=at(fraction)
    return state,dict(kind='planet_capture',body=parent,julian_date_tdb=float(date),date=calendar(date),
        position_km=r.tolist(),delta_v_kms=dv.tolist(),delta_v_mps=(dv*1000).tolist(),
        magnitude_mps=float(np.linalg.norm(dv)*1000),magnitude_kms=float(np.linalg.norm(dv)),
        includes_plane_change=bool(fraction>1e-8),plane_change_fraction=float(fraction),
        minimum_cost_capture_mps=float(np.linalg.norm(at(0)[1])*1000),
        incoming_state_km_kms=y.tolist(),outgoing_state_km_kms=state.tolist())


def coast_arc(start,end,state,mu):
    y=np.array(state,float)
    def value(date):
        r,v=kepler(y[:3],y[3:],(float(date)-start)*DAY,mu);return np.r_[r,v]
    return dict(start=float(start),end=float(end),state=value,kind='coast',gm=mu,center='parent')


def hyperbola(incoming,angle,peri_radius,soi,mu,pole):
    """Finite incoming/outgoing moon states from a single unpowered conic."""
    from integrate_export import hyperbolic_time,hyperbolic_state,rotate
    u=np.asarray(incoming,float);speed=np.linalg.norm(u)
    if speed<1e-4:raise ValueError('Moon encounter is too close to coorbital capture for a hyperbolic patch')
    s=u/speed;axis=np.cross(s,unit(pole))
    if np.linalg.norm(axis)<1e-8:axis=np.cross(s,[1.,0.,0.])
    if np.linalg.norm(axis)<1e-8:axis=np.cross(s,[0.,1.,0.])
    axis=unit(axis);axis=rotate(axis,s,angle)
    alpha=math.asin(1/(1+peri_radius*speed**2/mu));tangent=rotate(s,axis,alpha)
    r=peri_radius*np.cross(tangent,axis);v=math.sqrt(speed**2+2*mu/peri_radius)*tangent
    dt=hyperbolic_time(mu,peri_radius,speed,soi)
    return dict(dt=dt,peri_state=np.r_[r,v],entry=hyperbolic_state(mu,r,v,-dt),
        exit=hyperbolic_state(mu,r,v,dt),turn_deg=math.degrees(2*alpha),
        incoming_vinf_kms=speed,outgoing_vinf_kms=speed)


def finite_encounter(parent,burn_date,burn_state,peri_date,moon,moon_state,options,angle=0.,branch=(0,True)):
    """Shoot a parent Lambert arc onto one finite moon hyperbola.

    The three free asymptote-velocity components solve all three entry-velocity
    residuals. SOI-entry position is the actual Lambert endpoint, not the moon
    center. Any residual is still reported and counted as an explicit impulse.
    """
    mu=BODIES[parent][1];r0=np.asarray(burn_state[:3]);v0=np.asarray(burn_state[3:]);date=float(peri_date)
    center=np.asarray(moon_state(moon['name'],date),float)
    soi=float(np.linalg.norm(center[:3])*(moon['gm']/mu)**.4)
    rp=float(moon['radius_km']+options['min_moon_altitude_km'])
    if rp>=.6*soi:raise ValueError('Safe moon periapsis does not fit inside its sphere of influence')
    period=orbit_elements(burn_state,mu)['period_days']
    m,low=branch;prograde=bool(np.cross(r0,v0)[2]>=0)
    def solve_lambert(r,t):
        if t<=burn_date+1e-5:raise ValueError('Moon SOI entry precedes the correction')
        return izzo2015(mu,r0,r,(t-burn_date)*DAY,M=int(m),low_path=bool(low),prograde=prograde,maxiter=40,atol=1e-9,rtol=1e-10)
    va,vb=solve_lambert(center[:3],date);guess=vb-center[3:]
    if np.linalg.norm(va-v0)>max(.25,options['correction_cap_mps']/1000*4):
        raise ValueError('Center-targeting screen exceeds the small-correction budget')
    pole=np.asarray(reference(parent,date,options,moon_state)['pole_vector'],float)
    def calculate(u):
        patch=hyperbola(u,angle,rp,soi,moon['gm'],pole);entry=date-patch['dt']/DAY;exit=date+patch['dt']/DAY
        entry_moon=np.asarray(moon_state(moon['name'],entry),float)
        target=entry_moon[:3]+patch['entry'][:3];departure,arrival=solve_lambert(target,entry)
        residual=arrival-(entry_moon[3:]+patch['entry'][3:])
        return residual,patch,entry,exit,departure,arrival
    fit=least_squares(lambda u:calculate(u)[0],guess,xtol=1e-9,ftol=1e-9,gtol=1e-9,
        diff_step=1e-5,max_nfev=25)
    residual,patch,entry,exit,departure,arrival=calculate(fit.x)
    mismatch=float(np.linalg.norm(residual));correction=departure-v0
    if mismatch>1e-5:raise ValueError('Finite moon patch did not match entry velocity to 1 cm/s')
    cost=float(np.linalg.norm(correction)*1000+mismatch*1000)
    if cost>options['correction_cap_mps']+1e-7:raise ValueError('Finite moon encounter exceeds the correction cap')
    before=np.r_[r0,departure];coast=coast_arc(burn_date,entry,before,mu)
    entry_state=np.r_[np.asarray(moon_state(moon['name'],entry))[:3]+patch['entry'][:3],
                      np.asarray(moon_state(moon['name'],entry))[3:]+patch['entry'][3:]]
    before_orbit=orbit_elements(entry_state,mu,pole)
    def value(epoch):
        from integrate_export import hyperbolic_state
        rel=hyperbolic_state(moon['gm'],patch['peri_state'][:3],patch['peri_state'][3:],(epoch-date)*DAY)
        return np.asarray(moon_state(moon['name'],epoch))+rel
    moon_arc=dict(start=entry,end=exit,state=value,kind='moon',body=moon['name'],gm=moon['gm'],
        center=moon['name'],peri=date,peri_radius=rp,soi_radius_km=soi)
    after=value(exit);after_orbit=orbit_elements(after,mu,pole)
    if after_orbit['apoapsis_km'] is None:raise ValueError('Moon flyby escapes the planet rather than shrinking the orbit')
    if before_orbit['apoapsis_km'] is None:raise ValueError('Pre-encounter orbit is not bound')
    from system_ops_resonance import useful
    if not useful(before_orbit,after_orbit,options.get('tour_objective','balanced')):
        raise ValueError('This flyby does not improve the selected tour objective')
    from moon_disposal import enabled as disposing
    if after_orbit['periapsis_km']<=BODIES[parent][2]+BODIES[parent][3] and not (disposing(options) and after_orbit['periapsis_km']<BODIES[parent][2]):
        raise ValueError('The post-flyby orbit violates the planet safety floor; enable final moon-assisted disposal to target the planet reference radius')
    from scipy.integrate import solve_ivp
    replay=solve_ivp(lambda t,y:np.r_[y[3:],-moon['gm']*y[:3]/np.linalg.norm(y[:3])**3],
        (-patch['dt'],patch['dt']),patch['entry'],method='DOP853',rtol=1e-12,atol=1e-10)
    replay_error=float(np.linalg.norm(replay.y[:3,-1]-patch['exit'][:3]))
    if not replay.success or replay_error>.1:raise ValueError('Independent moon-patch integration did not reproduce the analytic exit')
    # Account for the tiny solved residual instead of concealing a velocity reset.
    burn=dict(kind='moon_targeting',body=parent,julian_date_tdb=float(burn_date),date=calendar(burn_date),
        position_km=r0.tolist(),delta_v_kms=correction.tolist(),delta_v_mps=(correction*1000).tolist(),
        magnitude_mps=float(np.linalg.norm(correction)*1000),magnitude_kms=float(np.linalg.norm(correction)),
        incoming_state_km_kms=np.asarray(burn_state).tolist(),outgoing_state_km_kms=before.tolist())
    joins=[]
    if mismatch>1e-12:
        joins.append(dict(kind='moon_patch_join',body=moon['name'],julian_date_tdb=entry,date=calendar(entry),
            position_km=entry_state[:3].tolist(),delta_v_kms=(-residual).tolist(),delta_v_mps=(-residual*1000).tolist(),
            magnitude_mps=mismatch*1000,magnitude_kms=mismatch))
    encounter=dict(body=moon['name'],moon_id=str(moon['id']),julian_date_tdb=date,date=calendar(date),
        kind='moon_assist',position_km=value(date)[:3].tolist(),state_km_kms=value(date).tolist(),altitude_km=options['min_moon_altitude_km'],
        periapsis_radius_km=rp,soi_radius_km=soi,entry_jd_tdb=entry,exit_jd_tdb=exit,
        turn_deg=patch['turn_deg'],vinf_in_kms=patch['incoming_vinf_kms'],vinf_out_kms=patch['outgoing_vinf_kms'],
        entry_velocity_residual_mps=mismatch*1000,entry_position_residual_km=float(np.linalg.norm(coast['state'](entry)[:3]-entry_state[:3])),
        independent_moon_patch_replay_error_km=replay_error,
        before_orbit=before_orbit,after_orbit=after_orbit,
        apoapsis_decrease_km=before_orbit['apoapsis_km']-after_orbit['apoapsis_km'],
        correction_mps=cost,moon_burn_mps=0.,unpowered=True)
    return dict(arcs=[coast,moon_arc],burns=[burn]+joins,encounter=encounter,end_state=after,end_jd=exit,
        correction_mps=cost,period_before=period)


def _cancel(cancel):
    if cancel():raise InterruptedError('System exploration stopped')


def _safe_parent(arc,parent):
    if arc['kind']=='moon':
        y=np.array([arc['state'](t) for t in np.linspace(arc['start'],arc['end'],31)])
        minimum=float(np.min(np.linalg.norm(y[:,:3],axis=1)))
    else:minimum=orbit_elements(arc['state'](arc['start']),BODIES[parent][1])['periapsis_km']
    # The user floor is inclusive; allow only millimeter-scale roundoff.
    return minimum>BODIES[parent][2] and minimum>=BODIES[parent][2]+BODIES[parent][3]-1e-6


def close_approaches(arcs,moons,moon_state,minimum_altitude,cancel=lambda:False):
    """Sample-bracketed continuous minima for every modeled moon/arc pair."""
    records=[]
    for arc in arcs:
        _cancel(cancel)
        if arc['end']<=arc['start']:continue
        for moon in moons:
            if arc['kind']=='moon' and arc.get('body')==moon['name']:
                records.append(dict(body=moon['name'],julian_date_tdb=arc['peri'],
                    altitude_km=arc['peri_radius']-moon['radius_km'],planned=True));continue
            mid=np.asarray(moon_state(moon['name'],(arc['start']+arc['end'])/2))
            period=2*math.pi*math.sqrt(np.linalg.norm(mid[:3])**3/BODIES[_PARENT_AUDIT[0]][1])/DAY
            grid=np.linspace(arc['start'],arc['end'],min(3000,max(12,int((arc['end']-arc['start'])/max(.03,period/32))+1)))
            def distance(t):return float(np.linalg.norm(arc['state'](t)[:3]-moon_state(moon['name'],t)[:3]))
            if arc['kind']=='coast':
                from system_ops_batch import cpu_coasts,moon_states
                states=cpu_coasts(np.asarray(arc['state'](arc['start'])),grid-arc['start'],BODIES[_PARENT_AUDIT[0]][1])
                radii=np.linalg.norm(states[:,:3]-moon_states(moon_state,moon['name'],grid)[:,:3],axis=1)
            else:radii=np.array([distance(t) for t in grid])
            idx=int(np.argmin(radii));time0=float(grid[idx]);best=float(radii[idx])
            for k in np.flatnonzero((radii[1:-1]<=radii[:-2])&(radii[1:-1]<=radii[2:]))+1:
                epoch=grid[k]
                fit=minimize_scalar(lambda dt:distance(epoch+dt),bounds=(grid[k-1]-epoch,grid[k+1]-epoch),method='bounded',options=dict(xatol=1e-9,maxiter=40))
                if fit.fun<best:best=float(fit.fun);time0=float(epoch+fit.x)
            records.append(dict(body=moon['name'],julian_date_tdb=time0,altitude_km=best-moon['radius_km'],planned=False))
    return records


# Local audit context is set by the synchronous worker; no shared threaded searches.
_PARENT_AUDIT=['Jupiter']


def _coast_targets(parent,date,state,moon,end,moon_state,count,batch=None):
    """Find timed approach seeds along the real unforced parent orbit."""
    mu=BODIES[parent][1];orbit=orbit_elements(state,mu);period=orbit['period_days']
    duration=end-date
    if duration<=.1:return []
    sample=np.asarray(moon_state(moon['name'],date));tp=2*math.pi*math.sqrt(np.linalg.norm(sample[:3])**3/mu)/DAY
    grid=np.linspace(date+.1,end,min(5000,max(100,int(duration/min(tp/12,period/80)))))
    arc=coast_arc(date,end,state,mu)
    from system_ops_batch import cpu_coasts,moon_states
    states=batch.states(state,grid-date,mu) if batch else cpu_coasts(np.asarray(state),grid-date,mu)
    gaps=np.linalg.norm(states[:,:3]-moon_states(moon_state,moon['name'],grid)[:,:3],axis=1)
    minima=np.flatnonzero((gaps[1:-1]<=gaps[:-2])&(gaps[1:-1]<=gaps[2:]))+1
    choices=[]
    for i in sorted(minima,key=lambda i:gaps[i])[:max(4,count//3)]:
        epoch=grid[i]
        fit=minimize_scalar(lambda dt:np.linalg.norm(arc['state'](epoch+dt)[:3]-moon_state(moon['name'],epoch+dt)[:3]),
            bounds=(grid[i-1]-epoch,grid[i+1]-epoch),method='bounded',options=dict(xatol=1e-7,maxiter=36))
        for delta in (0.,-.15,.15,-.6,.6):
            value=float(epoch+fit.x+delta)
            if date+.1<value<end-.2:choices.append((float(fit.fun),value))
    return [t for _,t in sorted(choices)[:count]]


def search_tour(parent,start_jd,initial_state,moons,moon_state,options,progress=lambda *_args,**_kwargs:None,cancel=lambda:False,on_best=None,audit_moons=None):
    from system_ops_batch import CoastBatch
    options=normalize_options(options,parent,planner_defaults=False)
    if options.get('_reference_pole') is None:set_reference(parent,start_jd,options,moon_state)
    from system_ops_limits import check_state,bind_automatic_inclination
    bind_automatic_inclination(initial_state,parent,options)
    check_state(initial_state,parent,options,'Starting orbit; raise/clear the limit or undo to an earlier flyby')
    audit_moons=moons if audit_moons is None else audit_moons
    if options.get('focus_moon_id'):
        moons=[m for m in moons if str(m['id'])==options['focus_moon_id']]
        if not moons:raise ValueError('Focused moon is missing from the available search ephemerides')
    batch=CoastBatch(options['compute_backend'],lambda **data:progress('Screening moon windows with '+data['selected'].upper()+'...',phase='coast_screening',backend=data))
    try:
        from system_ops_beam import search as beam_search
        from system_tour_checkpoint import search_with_checkpoints
        result=search_with_checkpoints(lambda publish:beam_search(parent,start_jd,initial_state,moons,moon_state,options,progress,cancel,publish,audit_moons,batch),on_best,cancel,progress)
        result['counters']['coast_screening']=dict(batch.info);return result
    finally:batch.close()


def _search_tour(parent,start_jd,initial_state,moons,moon_state,options,progress,cancel,on_best,audit_moons,batch,return_choices=False,last_encounter=None,on_choice=None):
    """Bounded greedy/beam-width search with explicit apoapsis targeting puffs."""
    from system_ops_moon_goal import jupiter_penalty
    options=normalize_options(options,parent,planner_defaults=False);mu=BODIES[parent][1];end=start_jd+options['duration_days'];_PARENT_AUDIT[0]=parent
    initial_state=np.asarray(initial_state,float);pole=np.asarray(options['_reference_pole']);audit_moons=moons if audit_moons is None else audit_moons
    from system_ops_limits import bind_automatic_inclination
    bind_automatic_inclination(initial_state,parent,options)
    if orbit_elements(initial_state,mu)['apoapsis_km'] is None:raise ValueError('System tour requires a bound post-capture orbit')
    state=initial_state.copy();date=float(start_jd);arcs=[];burns=[];encounters=[];attempts=[];used=0.
    counters=dict(center_screened=0,finite_shots=0,minimum_center_targeting_mps=None,rejected={})
    focus_mode=bool(options.get('focus_moon_id') or len(moons)==1)
    record=None
    def reject(reason):
        counters['rejected'][reason]=counters['rejected'].get(reason,0)+1
        if record is not None:record['error']=reason
    def cost_seen(value):
        if math.isfinite(value) and value<1e8:counters['minimum_center_targeting_mps']=min(value,counters['minimum_center_targeting_mps']) if counters['minimum_center_targeting_mps'] is not None else value
    encounter_index=0
    while options['max_encounters'] is None or encounter_index<options['max_encounters']:
        if end-date<=.2:break
        _cancel(cancel);progress(f'Finding moon approach windows for encounter {encounter_index+1}...',phase='moon_window_scan',encounters=encounters)
        orbit=orbit_elements(state,mu,pole);period=orbit['period_days'];best=None;choices=[];choice_limit=max(8,options['beam_width']*3)
        seeds=[]
        for moon in moons:
            _cancel(cancel)
            from system_ops_resonance import return_dates
            dates=_coast_targets(parent,date,state,moon,end,moon_state,max(72,options['samples_per_moon']) if focus_mode else options['samples_per_moon'],batch)
            if options['resonant_returns']:dates=return_dates(parent,moon,date,end,moon_state,encounters[-1] if encounters else last_encounter)+dates
            for t in sorted(set(round(float(t),9) for t in dates)):seeds.append((t,moon))
        # A maneuver at the next apoapsis is usually much cheaper than at pericenter.
        span=min(end-date,period)
        apofit=minimize_scalar(lambda dt:-np.linalg.norm(coast_arc(date,date+span,state,mu)['state'](date+dt)[:3]),
            bounds=(0.,span),method='bounded',options=dict(xatol=1e-6,maxiter=60))
        burn_dates=sorted(set([date,float(date+apofit.x)]))
        screened=[]
        def departure_dates(tm):
            # Waiting whole revolutions is free. Use a late apoapsis too, so
            # long tours do not require a Lambert branch with dozens of M.
            first_apo=float(date+apofit.x)
            cycle=math.floor((tm-first_apo-.2)/period)
            later=[first_apo+(cycle-k)*period for k in (0,1) if cycle-k>0]
            return sorted(set(burn_dates+[t for t in later if date<t<tm-.1]))
        for tm,moon in sorted(seeds,key=lambda row:row[0]):
            for tb in departure_dates(tm):
                if tm<=tb+.1:continue
                _cancel(cancel);base=coast_arc(date,tb,state,mu)['state'](tb)
                max_m=min(3,max(0,int((tm-tb)/period)+1))
                for rev in range(max_m+1):
                    for low in ((True,) if rev==0 else (True,False)):
                        try:
                            target=np.asarray(moon_state(moon['name'],tm));va,vb=izzo2015(mu,base[:3],target[:3],(tm-tb)*DAY,
                                M=rev,low_path=low,prograde=bool(np.cross(base[:3],base[3:])[2]>=0),maxiter=35)
                            cost=float(np.linalg.norm(va-base[3:])*1000);counters['center_screened']+=1;cost_seen(cost)
                            if cost<=max(250.,options['correction_cap_mps']*2):screened.append((cost,tm,moon,tb,base,(rev,low)))
                        except (ValueError,RuntimeError,OverflowError):pass
        if focus_mode:
            # Spatial closest approach and least-cost targeting need not occur
            # at the same epoch. Refine the latter before rejecting a window.
            from system_ops_resonance import moon_period
            coarse=[];seen=set()
            for tm,moon in sorted(seeds,key=lambda row:row[0]):
                key=(moon['name'],round(tm,0))
                if key in seen:continue
                seen.add(key);coarse.append((tm,moon))
            for tm,moon in coarse:
                _cancel(cancel);window=min(.4*moon_period(parent,moon_state,moon['name'],tm),.1*period)
                for tb in departure_dates(tm):
                    lo=max(date+.1,tb+.1,tm-window);hi=min(end-.2,tm+window)
                    if hi<=lo:continue
                    base=coast_arc(date,tb,state,mu)['state'](tb)
                    max_m=min(3,max(0,int((tm-tb)/period)+1))
                    for rev in range(max_m+1):
                        for low in ((True,) if rev==0 else (True,False)):
                            def targeting_cost(t):
                                _cancel(cancel)
                                try:
                                    target=moon_state(moon['name'],t)
                                    va,_=izzo2015(mu,base[:3],target[:3],(t-tb)*DAY,M=rev,low_path=low,prograde=bool(np.cross(base[:3],base[3:])[2]>=0),maxiter=35)
                                    counters['center_screened']+=1
                                    value=float(np.linalg.norm(va-base[3:])*1000);cost_seen(value);return value
                                except (ValueError,RuntimeError,OverflowError):return 1e9
                            fit=minimize_scalar(lambda dt:targeting_cost(tm+dt),bounds=(lo-tm,hi-tm),method='bounded',options=dict(xatol=1e-7,maxiter=36))
                            if fit.fun<=max(250.,options['correction_cap_mps']*2):screened.append((float(fit.fun),float(tm+fit.x),moon,tb,base,(rev,low)))
        if options.get('planner_mode')=='automatic' and not focus_mode:
            from system_ops_timing import refine_windows
            refined=refine_windows(parent,date,end,period,screened,moon_state,options,cancel,progress)
            counters['refined_center_windows']=counters.get('refined_center_windows',0)+len(refined)
            screened.extend(refined)
        screened.sort(key=lambda row:row[0]+(0. if options['tour_objective']=='shrink_apoapsis' else 150.*(row[1]-date)/max(1.,end-date)));shot_limit=max(16,4*options['beam_width'])
        # Do not let near-identical epochs for one easy moon consume the batch.
        queues={m['name']:[] for m in moons}
        for item in screened:
            queue=queues[item[2]['name']]
            if any(abs(item[1]-old[1])<.2 and abs(item[3]-old[3])<.05 and item[5]==old[5] for old in queue):continue
            queue.append(item)
        if options['tour_objective'] in ('match_moon','moon_capture','radius_match'):
            # Prefer inbound opportunities at the outer moons when seeking
            # angular momentum to raise periapsis. Every encounter still needs
            # a full finite solve; radial direction alone proves no benefit.
            for queue in queues.values():
                def circular_seed_rank(item):
                    cheap,tm,moon,tb,base,branch=item
                    try:
                        target=moon_state(moon['name'],tm)
                        _,vb=izzo2015(mu,base[:3],target[:3],(tm-tb)*DAY,M=branch[0],low_path=branch[1],prograde=bool(np.cross(base[:3],base[3:])[2]>=0))
                        inbound=target[:3]@vb<0
                        return cheap- (35. if inbound else 0.),-np.linalg.norm(target[:3])
                    except (ValueError,RuntimeError,OverflowError):return cheap,0.
                queue.sort(key=circular_seed_rank)
        selected=[]
        while len(selected)<shot_limit and any(queues.values()):
            order=(sorted(queues,key=lambda name:-np.linalg.norm(moon_state(name,date)[:3]))
                if options['tour_objective'] in ('match_moon','moon_capture','radius_match') else sorted(queues,key=lambda name:(name!=options.get('priority_moon_name'),jupiter_penalty(parent,name,options))))
            for name in order:
                if queues[name]:selected.append(queues[name].pop(0))
                if len(selected)>=shot_limit:break
            preferred=queues.get(options.get('priority_moon_name'),[])
            if preferred and len(selected)<shot_limit:selected.append(preferred.pop(0))
        for shot,(cheap,tm,moon,tb,base,branch) in enumerate(selected):
            _cancel(cancel)
            if shot%4==0:progress(f'Matching finite {moon["name"]} flyby {shot+1}/{min(len(screened),shot_limit)}...',
                phase='finite_moon_shooting',encounters=encounters,finite_shots=counters['finite_shots'])
            angles=[0.,math.pi,math.pi/2,3*math.pi/2]
            from system_ops_resonance import resonant_angles,inclination_angles,periapsis_angles,circularization_angles,moon_period,score as tour_score
            if (options['resonant_returns'] or options['tour_objective'] in ('inclination','lower_periapsis','match_moon','moon_capture','radius_match')) and moon['gm']>0:
                try:
                    center=moon_state(moon['name'],tm);_,vb=izzo2015(mu,base[:3],center[:3],(tm-tb)*DAY,M=branch[0],low_path=branch[1],prograde=bool(np.cross(base[:3],base[3:])[2]>=0))
                    if options['resonant_returns']:angles=resonant_angles(parent,vb-center[3:],tm,moon,moon_state,options,pole)[:4]+angles
                    if options['tour_objective'] in ('match_moon','moon_capture','radius_match'):angles=circularization_angles(parent,vb-center[3:],tm,moon,moon_state,dict(options,_assisting_moons=moons),pole)+angles
                    if options['tour_objective']=='inclination' or options.get('planner_mode')=='automatic':angles=inclination_angles(parent,vb-center[3:],tm,moon,moon_state,options,pole)+angles
                    if options['tour_objective']=='lower_periapsis':angles=periapsis_angles(parent,vb-center[3:],tm,moon,moon_state,options,pole)+angles
                except (ValueError,RuntimeError,TypeError):pass
            soi=np.linalg.norm(moon_state(moon['name'],tm)[:3])*(moon['gm']/mu)**.4 if moon['gm'] else 0.
            altitudes=encounter_altitudes(moon,soi,options)
            for altitude,angle in [(h,a) for h in altitudes for a in angles]:
                _cancel(cancel);counters['finite_shots']+=1
                record=dict(body=moon['name'],date=calendar(tm),julian_date_tdb=float(tm),passed=False,bplane_angle_rad=float(angle),target_altitude_km=float(altitude),lambert_revolutions=branch[0],lambert_low_path=bool(branch[1]));attempts.append(record)
                try:
                    solver=finite_encounter
                    soi=np.linalg.norm(moon_state(moon['name'],tm)[:3])*(moon['gm']/mu)**.4 if moon['gm'] else 0.
                    if moon['gm']<=0 or moon['radius_km']+altitude>=.6*soi:
                        from system_ops_observation import encounter as solver
                    trial=solver(parent,tb,base,tm,moon,moon_state,dict(options,min_moon_altitude_km=altitude),angle,branch)
                    change=check_encounter_inclination(state,trial['end_state'],parent,options)
                    if change is not None:trial['encounter']['total_inclination_change_deg']=change
                    from moon_disposal import attach as attach_disposal
                    trial=attach_disposal(parent,trial,end,options)
                    record['correction_mps']=trial['correction_mps']
                    if trial['end_jd']>end or used+trial['correction_mps']>options['max_total_correction_mps']+1e-7:
                        reject('duration or total correction budget');continue
                    prefix=([coast_arc(date,tb,state,mu)] if tb>date+1e-9 else [])
                    trialarcs=prefix+trial['arcs']
                    from system_ops_limits import check_state,enabled
                    if enabled(options):
                        for arc in trialarcs:
                            check_state(arc['state'](arc['end'] if arc['kind']=='moon' else arc['start']),parent,options,'New targeting / flyby orbit')
                        check_state(trial['end_state'],parent,options,'Post-flyby orbit')
                    from moon_disposal import safe as safe_disposal
                    if not (safe_disposal(parent,trialarcs,trial.get('disposal')) if trial.get('disposal') else all(_safe_parent(a,parent) for a in trialarcs)):reject('planet clearance');continue
                    target_id=options.get('priority_moon_id') or options.get('focus_moon_id')
                    target=next((m for m in moons if str(m['id'])==target_id),None)
                    if target is not None:
                        target_state=np.asarray(moon_state(target['name'],trial['end_jd']))
                        trial['encounter']['target_moon_orbit']=orbit_elements(target_state,mu,pole)
                        trial['encounter']['target_moon_name']=target['name']
                        from system_ops_moon_goal import insertion_estimate
                        trial['encounter']['moon_insertion_estimate']=insertion_estimate(parent,trial['end_state'],target_state,target,options['moon_capture_altitude_km'])
                        if moon['name']==target['name'] and target['gm']>0:
                            rp=target['radius_km']+options['moon_capture_altitude_km']
                            vinf=trial['encounter']['vinf_in_kms']
                            trial['encounter']['circular_insertion_at_encounter_mps']=(math.sqrt(vinf*vinf+2*target['gm']/rp)-math.sqrt(target['gm']/rp))*1000
                    entry=trial['arcs'][0]['state'](trial['arcs'][0]['start'])
                    trial['encounter']['inbound_parent_approach']=bool(entry[:3]@entry[3:]<0)
                    score=tour_score(trial,date,end,options,moon_period(parent,moon_state,moon['name'],tm))
                    from system_ops_limits import automatic_plane_cost
                    score+=automatic_plane_cost(trial['encounter']['after_orbit'],options)
                    from system_ops_moon_goal import jupiter_penalty
                    score+=jupiter_penalty(parent,moon['name'],options)
                    if options['tour_objective'] not in ('match_moon','moon_capture') and options.get('priority_moon_name') and moon['name']!=options['priority_moon_name']:score+=.35
                    if options.get('balance_moon_visits',True) and not options.get('focus_moon_id'):
                        counts=options.get('_prior_moon_counts',{});least=min((counts.get(m['name'],0) for m in moons),default=0)
                        score+=.25*max(0,counts.get(moon['name'],0)-least)
                    if len(choices)>=choice_limit and score>=choices[-1]['score'] and any(t['encounter']['body']==moon['name'] for t in choices):
                        record.update(outcome='not_retained',error='Another option ranked better; this option was not fully clearance-audited');continue
                    audit=close_approaches(trialarcs,audit_moons,moon_state,options['min_moon_altitude_km'],cancel)
                    if any(a['altitude_km']<options['min_moon_altitude_km']-1e-3 for a in audit):reject('moon clearance');continue
                    post=trial['encounter']['after_orbit'];pre=trial['encounter']['before_orbit']
                    # Favor strong shrinking; inclination/correction break close ties.
                    # Compare orbit shape, elapsed time, correction cost and repeat geometry.
                    trial.update(prefix=prefix,score=score,audit=audit)
                    from system_ops_moon_goal import diverse_choices
                    choices=diverse_choices(choices+[trial],choice_limit);best=choices[0]
                    if on_choice:on_choice(trial)
                    record.update(apoapsis_decrease_km=trial['encounter']['apoapsis_decrease_km'],passed=True,outcome='accepted_option')
                except (ValueError,RuntimeError,OverflowError,AssertionError) as exc:
                    reject(str(exc))
            # Keep this interactive: stop once a meaningful safe reduction is found.
            if best is not None and shot>=shot_limit-1:break
        if return_choices:
            # Spend the expensive finite solves on branches that can lead to
            # another inexpensive encounter, not only a locally attractive turn.
            from system_ops_resonance import coast_opportunities
            for trial in choices:
                try:
                    future=coast_opportunities(parent,trial,end,moons,moon_state,batch,cancel) if options['resonant_returns'] else []
                except (ValueError,RuntimeError,OverflowError) as error:
                    # This is an optional ranking forecast, after the actual
                    # flyby passed its finite solve and clearance checks.
                    # A failed forecast must not discard that verified branch.
                    future=[]
                    trial['encounter']['future_coast_screening_warning']=str(error)
                    counters['coast_forecast_failures']=counters.get('coast_forecast_failures',0)+1
                trial['encounter']['future_coast_opportunities']=future
                trial['encounter']['future_opportunities_verified']=False
                if future:
                    trial['score']+=.35*min(2.,future[0]['estimated_correction_mps']/max(1.,options['correction_cap_mps']))
                else:trial['score']+=.7
            choices.sort(key=lambda trial:trial['score'])
            counters['attempt_examples']=attempts[-12:]
            counters['attempt_records']=attempts
            return choices,counters
        if best is None:
            progress('No safe moon encounter met the correction limits; retaining the connected capture orbit.',
                phase='capture_only' if not encounters else 'tour_complete',encounters=encounters)
            break
        arcs.extend(best['prefix']+best['arcs']);burns.extend(best['burns']);encounters.append(best['encounter'])
        if best['end_jd']<=date+1e-6:raise ValueError('Moon tour encounter did not advance time')
        used+=best['correction_mps'];state=best['end_state'];date=best['end_jd'];encounter_index+=1
        if best.get('disposal'):return dict(arcs=arcs,burns=burns,encounters=encounters,attempts=attempts,counters=counters,correction_mps=used,disposal=best['disposal'])
        if on_best:on_best(dict(arcs=arcs+[coast_arc(date,end,state,mu)],burns=burns,encounters=encounters,
            attempts=attempts,counters=counters,correction_mps=used))
    arcs.append(coast_arc(date,end,state,mu))
    return dict(arcs=arcs,burns=burns,encounters=encounters,attempts=attempts,counters=counters,correction_mps=used)


def _sample_arc(arc,retain_dates=()):
    """Hermite midpoint tolerance for continuous Celestia interpolation."""
    begin,end=arc['start'],arc['end'];step=.2 if arc['kind']=='coast' else 1/288
    initial=np.linspace(begin,end,max(2,min(50000,int((end-begin)/step)+2)))
    initial=np.unique(np.r_[initial,[t for t in retain_dates if begin<=t<=end],([arc['peri']] if 'peri' in arc and begin<=arc['peri']<=end else [])])
    result=[]
    def fill(a,ya,b,yb,depth=0):
        middle=(a+b)/2;ym=arc['state'](middle);seconds=(b-a)*DAY
        estimate=.5*(ya[:3]+yb[:3])+seconds/8*(ya[3:]-yb[3:])
        if np.linalg.norm(ym[:3]-estimate)>.1 and depth<16:
            fill(a,ya,middle,ym,depth+1);fill(middle,ym,b,yb,depth+1)
        else:result.append(np.r_[a,ya])
    for a,b in zip(initial[:-1],initial[1:]):fill(float(a),arc['state'](a),float(b),arc['state'](b))
    result.append(np.r_[end,arc['state'](end)])
    return np.array(result)


def _table(path,rows):
    if not rows:Path(path).write_text('',encoding='utf-8');return
    fields=list(dict.fromkeys(key for row in rows for key in row))
    with Path(path).open('w',encoding='utf-8',newline='') as f:
        writer=csv.DictWriter(f,fields);writer.writeheader();writer.writerows({k:json.dumps(v) if isinstance(v,(list,dict)) else v for k,v in r.items()} for r in rows)


def write_solution(output,parent,start,initial,capture,tour,moons,moon_state,options,source=None,complete=False,cancel=lambda:False,sunlight=None):
    output=Path(output);output.mkdir(parents=True,exist_ok=True);ref=reference(parent,start,options,moon_state);pole=np.asarray(ref['pole_vector']);mu=BODIES[parent][1]
    arcs=tour['arcs'];initial_orbit=orbit_elements(initial,mu,pole);final=arcs[-1]['state'](arcs[-1]['end']);final_orbit=orbit_elements(final,mu,pole)
    paths=[];flat=[];maxjoin=0.;maxvel=0.
    for i,arc in enumerate(arcs):
        _cancel(cancel);rows=_sample_arc(arc,[e['julian_date_tdb'] for e in tour['encounters']])
        if i:
            previous=arcs[i-1]['state'](arc['start']);current=arc['state'](arc['start'])
            pos=float(np.linalg.norm(previous[:3]-current[:3]));maxjoin=max(maxjoin,pos)
            impulses=[b for b in tour['burns'] if abs(b['julian_date_tdb']-arc['start'])*DAY<.05]
            expected=sum((np.asarray(b['delta_v_kms']) for b in impulses),np.zeros(3))
            maxvel=max(maxvel,float(np.linalg.norm(current[3:]-previous[3:]-expected))*1000)
            # Avoid duplicate epochs; bracket explicit impulses by +/-0.01 seconds.
            if flat and abs(flat[-1][0]-rows[0,0])*DAY<.001:
                if np.linalg.norm(current[3:]-previous[3:])>1e-10:
                    flat[-1]=np.r_[arc['start']-.01/DAY,arcs[i-1]['state'](arc['start']-.01/DAY)]
                    rows[0]=np.r_[arc['start']+.01/DAY,arc['state'](arc['start']+.01/DAY)]
                else:rows=rows[1:]
        flat.extend(rows.tolist())
        sample_indices=np.unique(np.r_[np.arange(0,len(rows),max(1,len(rows)//1500)),len(rows)-1])
        paths.append(dict(points=rows[sample_indices,1:4].tolist(),dates_jd_tdb=rows[sample_indices,0].tolist(),kind=arc['kind'],body=arc.get('body',parent),
            start_jd_tdb=arc['start'],end_jd_tdb=arc['end']))
    moon_orbits=[]
    for moon in moons:
        y=moon_state(moon['name'],start);period=2*math.pi*math.sqrt(np.linalg.norm(y[:3])**3/mu)/DAY
        dates=np.linspace(start,min(start+period,start+options['duration_days']),240)
        moon_orbits.append(dict(name=moon['name'],id=moon['id'],radius_km=moon['radius_km'],
            points=[moon_state(moon['name'],float(t))[:3].tolist() for t in dates]))
    burns=[capture]+tour['burns'];events=[dict(kind='capture',body=parent,position_km=initial[:3].tolist(),julian_date_tdb=start,date=calendar(start))]
    events.extend(tour['encounters']);events.extend(dict(kind=b['kind'],body=b['body'],position_km=b['position_km'],
        julian_date_tdb=b['julian_date_tdb'],date=b['date'],magnitude_mps=b['magnitude_mps']) for b in tour['burns'] if b['kind'] in ('moon_targeting','periapsis_raise','moon_capture'))
    incoming_state=capture.get('incoming_state_km_kms')
    if incoming_state is None and 'delta_v_kms' in capture:incoming_state=np.r_[initial[:3],initial[3:]-np.asarray(capture['delta_v_kms'])]
    incoming_summary=arrival_conditions(incoming_state,parent,start,options['capture_apoapsis_km']) if incoming_state is not None else None
    if incoming_summary is not None:
        h=unit(np.cross(incoming_state[:3],incoming_state[3:]));incoming_summary['reference_inclination_deg']=float(np.degrees(np.arccos(np.clip(h@pole,-1,1))))
        incoming_summary['inclination_reference']=ref['name']
    report=dict(focus_moon=next((m['name'] for m in usable_moons(parent) if str(m['id'])==options.get('focus_moon_id')),None),tour_objective=options['tour_objective'],inclination_reference=ref,gravitational_assists=sum(e.get('kind')!='moon_observation' for e in tour['encounters']),observation_flybys=sum(e.get('kind')=='moon_observation' for e in tour['encounters']),parent=parent,model='Finite two-body patched conics: parent-only Kepler coasts; moon-only hyperbolae inside each selected Laplace SOI.',
        checkpoint_id=tour.get('_checkpoint_id'),kept_checkpoint=tour.get('_frozen_checkpoint'),priority_moon=options.get('priority_moon_name'),frame='Planet-centered Ecliptic J2000; km and km/s; JD TDB',start_jd_tdb=start,end_jd_tdb=float(arcs[-1]['end']),
        capture_burn_mps=capture['magnitude_mps'],incoming_conditions=incoming_summary,initial_apoapsis_km=initial_orbit['apoapsis_km'],
        final_apoapsis_km=final_orbit['apoapsis_km'],initial_inclination_deg=initial_orbit['inclination_deg'],
        final_inclination_deg=final_orbit['inclination_deg'],initial_orbit=initial_orbit,final_orbit=final_orbit,
        moon_assists=len(tour['encounters']),count=len(tour['encounters']),capture_only=not tour['encounters'],
        total_correction_mps=tour['correction_mps'],total_system_delta_v_mps=capture['magnitude_mps']+tour['correction_mps'],
        encounters=tour['encounters'],flybys_by_moon={m['name']:sum(e['body']==m['name'] for e in tour['encounters']) for m in moons},burns=burns,options=options,complete=complete,
        numerical_validation_passed=bool(maxjoin<.1 and maxvel<.001),maximum_position_join_residual_km=maxjoin,
        maximum_unaccounted_velocity_join_mps=maxvel,counters=tour.get('counters',{}),source=source,
        warnings=['Preliminary patched-conic model. Rings, radiation, J2, solar tides and simultaneous moon perturbations are omitted.',
            'The bounded search is not a global optimum; an empty assist list means no safe assist was found, not that none exists.',
            'Inclination follows the explicitly named reference and direction. At Uranus, regular moons orbit opposite the IAU north pole. Capture plane changes are charged.',
            'Planet and moon clearance checks are sampled and continuously refined; they do not establish mission operational safety.'])
    target_id=options.get('priority_moon_id') or options.get('focus_moon_id')
    target=next((m for m in moons if str(m['id'])==target_id),None)
    if target is not None:
        from system_ops_moon_goal import insertion_estimate
        report['moon_insertion_estimate']=insertion_estimate(parent,final,moon_state(target['name'],arcs[-1]['end']),target,options['moon_capture_altitude_km'])
    from system_moon_capture import opportunity
    report['moon_capture_opportunity']=opportunity(report,moons,options)
    report['propellant_estimate']=dict(wet_mass_kg=options['wet_mass_kg'],isp_seconds=options['chemical_isp_seconds'],
        fraction=1-math.exp(-report['total_system_delta_v_mps']/(9.80665*options['chemical_isp_seconds'])))
    report['propellant_estimate']['required_kg']=report['propellant_estimate']['fraction']*options['wet_mass_kg']
    from system_ops_limits import audit as audit_limits
    report['leg_limits']=audit_limits(arcs,parent,options)
    if complete and not report['leg_limits']['passed']:raise ValueError('New tour exceeds the user hard orbit limits')
    if complete and not tour['encounters']:
        report['message']=('Capture-only orbit: insertion and the requested coast are retained; no moon search was requested.' if options['max_encounters']==0 else 'Capture only: no moon flyby met the selected timing, targeting-burn and clearance limits. The capture orbit is retained; this is not a successful moon tour.')
        if any(b['kind']=='periapsis_raise' for b in tour['burns']):report['message']='Capture and a budgeted periapsis-raise burn retained; no verified moon flyby was found. The orbit adjustment is not a moon encounter.'
    if complete:
        audit=close_approaches(arcs,moons,moon_state,options['min_moon_altitude_km'],cancel)
        report['moon_clearances']=audit;report['no_moon_impacts']=all(r['altitude_km']>0 for r in audit)
        report['passes_moon_altitude_floor']=all(r['altitude_km']>=options['min_moon_altitude_km']-.001 for r in audit)
        report['passes_planet_floor']=all(_safe_parent(a,parent) for a in arcs)
        if tour.get('disposal'):
            from system_disposal import audit as audit_disposal
            report['disposal']=tour['disposal']
            intentional=audit_disposal(parent,arcs,tour['disposal']) and all(_safe_parent(a,parent) for a in arcs[:-1])
            report['passes_intentional_entry_check']=intentional
            report['message']=('Disposal trajectory contacts the planet reference radius at '+tour['disposal']['entry_date_tdb']+'.' if tour['disposal'].get('contact_jd_tdb') is not None else 'Disposal trajectory reaches the atmospheric entry interface.')+' Drag, heating and destruction are not modeled.'
            events.append(dict(kind='atmospheric_entry',body=parent,position_km=final[:3].tolist(),julian_date_tdb=arcs[-1]['end'],date=calendar(arcs[-1]['end'])))
            report['numerical_validation_passed']&=report['no_moon_impacts'] and intentional
        else:report['numerical_validation_passed']&=report['no_moon_impacts'] and report['passes_planet_floor']
    sunlight=[] if sunlight is None else sunlight
    if not sunlight and moon_state is not None and hasattr(moon_state,'sun_state'):
        for t in np.linspace(start,arcs[-1]['end'],max(2,min(366,int((arcs[-1]['end']-start)/7)+2))):
            sunlight.append(dict(jd_tdb=float(t),to_sun_km=moon_state.sun_state(float(t))[:3].tolist()))
    from system_scene import tracks
    visual=tracks(parent,moons,moon_state,start,arcs[-1]['end']) if moons and moon_state else {}
    preview=dict(view_reference_name=parent+' equator' if has_known_pole(parent) else 'Ecliptic J2000 (equator unknown)',planet_pole_vector=body_pole(parent,start).tolist(),moon_tracks=visual.get('moon_tracks',[]),start_jd_tdb=start,end_jd_tdb=float(arcs[-1]['end']),sunlight=sunlight,parent=parent,frame='Planet-centered Ecliptic J2000',pole_vector=pole.tolist(),
        planet_radius_km=BODIES[parent][2],paths=paths,moon_orbits=moon_orbits,events=events,
        extent_km=float(max(np.linalg.norm(np.asarray(path['points']),axis=1).max() for path in paths if path['points'])),
        complete=complete)
    report['attempt_log_coverage']=tour.get('attempt_log_coverage','saved_examples')
    atomic_json(output/'report.json',report);atomic_json(output/'preview.json',preview)
    _table(output/'burns.csv',burns);_table(output/'encounters.csv',tour['encounters']);atomic_json(output/'attempts.json',tour.get('attempts',[]))
    rows=np.asarray(flat,float)
    if len(rows)<2 or np.any(np.diff(rows[:,0])<=0) or not np.isfinite(rows).all():raise ValueError('System trajectory samples are nonfinite or not increasing')
    for name,comma in [('trajectory.csv',True),('trajectory.xyzv',False)]:
        with (output/name).open('w',encoding='utf-8',newline='') as f:
            if comma:f.write('julian_date_tdb,x_km,y_km,z_km,vx_kms,vy_kms,vz_kms\n')
            else:f.write('# '+report['frame']+'\n')
            for row in rows:f.write((',' if comma else ' ').join([f'{row[0]:.12f}']+[f'{v:.10f}' for v in row[1:]])+'\n')
    if tour.get('_numerical_recovery'):
        report['numerical_recovery']=tour['_numerical_recovery']
        report['message']='A trial coast failed; the last connected tour was retained and audited. '+report.get('message','')
        atomic_json(output/'report.json',report)
    from system_plan_history import save as remember_plan
    remember_plan(output,report,preview,rows)
    return report


def _baseline(request,output,parent,options,progress,cancel):
    from app_paths import worker_command,worker_environment
    supplied=request.get('baseline_folder');folder=Path(supplied) if supplied else output/'source_export'
    arrival=folder/'arrival_state.json'
    if arrival.is_file():
        state=json.loads(arrival.read_text(encoding='utf-8'))
        if canonical_parent(state.get('body'))!=parent:raise ValueError('Finite export belongs to a different arrival body')
        report=folder/'integration_report.json'
        if not report.is_file() or not json.loads(report.read_text(encoding='utf-8')).get('numerical_validation_passed'):
            raise ValueError('Finite export has not passed its numerical checks')
        saved_report=json.loads(report.read_text(encoding='utf-8'))
        source_candidate=json.loads(Path(request['candidate_file']).read_text(encoding='utf-8'))
        if saved_report.get('candidate_id') and saved_report['candidate_id']!=source_candidate.get('id'):
            raise ValueError('Finite export belongs to a different selected candidate')
        # Changing a finite arrival radius requires rebuilding the upstream
        # cruise/planet patch. Never teleport a previously exported periapsis.
        mismatch=abs(float(state.get('altitude_km',np.linalg.norm(state['position_km'])-BODIES[parent][2]))
            -options['capture_periapsis_altitude_km'])
        from arrival_geometry import validate_plane_target
        matching_plane=validate_plane_target(saved_report.get('arrival_plane_target_option'))==validate_plane_target(request.get('_arrival_plane_target'))
        if mismatch<1. and matching_plane:
            progress('Using the validated saved finite-radius arrival; preparing capture from its incoming state.',phase='finite_arrival_cached')
            return folder,dict(state,body=parent)
        progress('The selected finite arrival uses a different periapsis. Retargeting a separate upstream branch...',phase='finite_arrival')
        folder=output/'source_export';arrival=folder/'arrival_state.json'
    from system_arrival_cache import find as find_arrival
    cached=find_arrival(request,parent,options['capture_periapsis_altitude_km'])
    if cached:
        progress('Using cached continuous finite-radius arrival at '+f"{options['capture_periapsis_altitude_km']:g}"+' km altitude; preparing a new capture from the same incoming state.',phase='finite_arrival_cached')
        return cached
    progress('Building a continuous finite-radius interplanetary arrival before capture; no matching validated arrival is cached.',phase='finite_arrival')
    folder.mkdir(parents=True,exist_ok=True)
    config_file=request['config_file']
    if request.get('_arrival_plane_target') or parent not in ('Mercury','Venus','Earth','Mars','Jupiter','Saturn','Uranus','Neptune'):
        config=json.loads(Path(config_file).read_text(encoding='utf-8'));config['_system_capture_parent']=parent
        if request.get('_arrival_plane_target'):config['_arrival_plane_target']=request['_arrival_plane_target']
        config_file=folder/'arrival_target_config.json';atomic_json(config_file,config)
    args=worker_command('integrate_export','--candidate',request['candidate_file'],'--config',str(config_file),
        '--output',str(folder),'--arrival-altitude-km',options['capture_periapsis_altitude_km'],
        '--refine-patches','--patch-epoch-shift-days','2')
    with (folder/'integration.log').open('w',encoding='utf-8') as log:
        process=subprocess.Popen(args,stdout=log,stderr=subprocess.STDOUT,env=worker_environment(folder/'integration.log'),
            creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        while process.poll() is None:
            if cancel():process.terminate();process.wait();raise InterruptedError('System exploration stopped during finite arrival export')
            time.sleep(.25)
    if process.returncode or not arrival.is_file():raise ValueError('Finite arrival export failed; see source_export/integration.log')
    state=json.loads(arrival.read_text(encoding='utf-8'))
    report=json.loads((folder/'integration_report.json').read_text(encoding='utf-8'))
    if not report.get('numerical_validation_passed'):raise ValueError('Finite arrival did not pass numerical checks')
    from system_arrival_cache import remember
    remember(folder,request,parent,options['capture_periapsis_altitude_km'])
    return folder,dict(state,body=parent)


def run(request,output,progress,cancel):
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    q=json.loads(Path(request['candidate_file']).read_text(encoding='utf-8'));parent=canonical_parent(q['bodies'][-1])
    options=normalize_options(request.get('options',{}),parent);options['_prior_moon_counts']={};_PARENT_AUDIT[0]=parent
    if request.get('restore_checkpoint_folder'):
        from system_plan_history import run as restore_plan
        return restore_plan(request,output,progress,cancel)
    if request.get('capture_moon_folder'):
        from system_moon_capture import run as capture_moon
        return capture_moon(request,output,progress,cancel)
    if request.get('disposal_options') is not None:
        from system_disposal import run as dispose_tour
        return dispose_tour(request,output,progress,cancel)
    if request.get('continuation_folder'):
        from system_ops_continuation import run as continue_tour
        return continue_tour(request,output,progress,cancel)
    if options.get('retarget_arrival_plane'):
        epoch=float(q['dates_jd_tdb'][-1]);prepare_reference(request['cache'],parent,epoch,options,progress,cancel)
        request=dict(request,_arrival_plane_target=dict(mode='minimize_reference_inclination',pole_vector=options['_reference_pole'],name=options['_reference_name']))
        progress('Retargeting the incoming B-plane toward '+options['_reference_name']+' before capture; approach corrections will be counted.',phase='arrival_bplane')
    baseline,arrival=_baseline(request,output,parent,options,progress,cancel)
    start=float(arrival['epoch_jd_tdb']);incoming=np.r_[arrival['position_km'],arrival['velocity_kms']]
    progress('Choosing a bound capture and the lowest inclination within its explicit burn cap...',phase='capture')
    prepare_reference(request['cache'],parent,start,options,progress,cancel)
    initial,capture=capture_state(incoming,parent,start,options)
    if options['automatic_goal']!='manual':
        allowance=-math.log1p(-options['max_propellant_fraction'])*9.80665*options['chemical_isp_seconds']
        if capture['magnitude_mps']>allowance:raise ValueError(f'Capture alone needs {capture["magnitude_mps"]:.1f} m/s, exceeding the automatic planner propellant allowance ({allowance:.1f} m/s). Raise the allowed propellant fraction or change the arrival/capture orbit.')
        options['max_total_correction_mps']=min(10000.,max(0.,allowance-capture['magnitude_mps']))
    from system_ops_limits import check_state,bind_automatic_inclination
    bind_automatic_inclination(initial,parent,options)
    check_state(initial,parent,options,'Captured orbit; raise/clear the hard limit or change capture settings')
    selected=set(options['moon_ids']);audit_moons=[m for m in usable_moons(parent) if m['group']=='main' or m['id'] in selected];moons=[m for m in audit_moons if str(m['id']) in selected]
    end=start+options['duration_days']
    capture_tour=dict(arcs=[coast_arc(start,end,initial,BODIES[parent][1])],burns=[],encounters=[],attempts=[],counters={},correction_mps=0.)
    # Publish the actual captured orbit before potentially slow first-time
    # moon downloads. The UI can display it while the worker fills in moons.
    from system_ops_ephemerides import illumination,sample_sunlight
    direction,_=illumination(request['cache'],parent,start,end,progress,cancel)
    write_solution(output,parent,start,initial,capture,capture_tour,[],None,options,
        dict(candidate_id=q.get('id'),baseline_folder=str(baseline),moon_ephemerides_pending=True),False,cancel,sunlight=sample_sunlight(direction,start,end))
    progress('Captured orbit ready; loading geometric JPL moon vectors...',phase='moon_ephemerides')
    from system_ops_ephemerides import load
    moon_state,ephemeris_sources=load(request['cache'],parent,audit_moons,start,end,progress,cancel)
    upstream=json.loads((baseline/'integration_report.json').read_text(encoding='utf-8'))
    upstream['ephemeris_sources']={canonical_parent(k):v for k,v in upstream.get('ephemeris_sources',{}).items()}
    source=dict(candidate_id=q.get('id'),sequence=q.get('sequence'),baseline_folder=str(baseline),
        arrival_state_sha256=__import__('hashlib').sha256((baseline/'arrival_state.json').read_bytes()).hexdigest(),
        finite_arrival_altitude_km=float(np.linalg.norm(incoming[:3])-BODIES[parent][2]),
        upstream_onboard_delta_v_kms=upstream.get('total_onboard_delta_v_kms'),
        upstream_additional_patch_delta_v_kms=upstream.get('patch_join_delta_v_kms'),
        arrival_plane_target=upstream.get('arrival_plane_target_option'),
        budget_note='System delta-v is additional to the source interplanetary DSM/patch burns. See upstream_onboard_delta_v_kms and source integration report.',
        moons_checked=[m['name'] for m in audit_moons],moons_selected_for_assists=[m['name'] for m in moons],
        ephemeris_sources=ephemeris_sources)
    write_solution(output,parent,start,initial,capture,capture_tour,audit_moons,moon_state,options,source,False,cancel)
    def partial(tour):
        report=write_solution(output,parent,start,initial,capture,tour,audit_moons,moon_state,options,source,False,cancel)
        progress(f'Connected capture and {len(tour["encounters"])} moon flybys.',phase='tour_update',encounters=tour['encounters'])
        return report
    tour=search_tour(parent,start,initial,moons,moon_state,options,progress,cancel,partial,audit_moons)
    from system_tour_checkpoint import final_cancel
    cancel=final_cancel(cancel,tour)
    progress('Auditing finite patch joins and closest approaches...',phase='clearance_audit',encounters=tour['encounters'])
    report=write_solution(output,parent,start,initial,capture,tour,audit_moons,moon_state,options,source,True,cancel)
    report['source_interplanetary_report']='source_export/integration_report.json' if baseline==output/'source_export' else str(baseline/'integration_report.json')
    report['upstream_onboard_delta_v_mps']=float(source['upstream_onboard_delta_v_kms'] or 0.)*1000
    report['upstream_additional_patch_delta_v_mps']=float(source['upstream_additional_patch_delta_v_kms'] or 0.)*1000
    report['total_onboard_including_source_mps']=report['upstream_onboard_delta_v_mps']+report['total_system_delta_v_mps']
    atomic_json(output/'report.json',report)
    return report
