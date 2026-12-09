"""Multi-leg solar/nuclear electric propulsion with unpowered finite flybys.

An electric solution never inherits the Lambert candidate's passing status. Each
leg must independently replay within tolerance; remaining mass is carried forward.
Failed legs remain diagnostics and never become a joined/exportable trajectory.
"""
import bootstrap
from dataclasses import asdict,replace
from pathlib import Path
import argparse,csv,json,math,traceback
import numpy as np
from scipy.optimize import minimize_scalar
from ephemeris import AU,DAY,MU_SUN,BODIES,Ephemerides,fetch,jd,calendar,atomic_json
from dynamics import kepler,lambert
from integrate_export import hyperbolic_time,hyperbolic_state
from powered_flyby import geometry
from low_thrust import ElectricVehicle,solve_arc,thrust_capacity,grid
from app_paths import RESOURCE_ROOT

MODEL='Experimental Sun-only finite-thrust cruise and two-body unpowered planetary flybys'

def vehicle_presets():
    return {
      'bepi':dict(label='Bepi-like ion stage',vehicle=asdict(ElectricVehicle(initial_mass_kg=4074.,minimum_mass_kg=3494.,thrust_limit_n=.25,array_power_1au_w=14000.,array_power_cap_w=11500.,minimum_solar_radius_au=.28))),
      'uop':dict(label='UOP-like four-PPS5000 stage',vehicle=asdict(ElectricVehicle(initial_mass_kg=9225.8,minimum_mass_kg=7577.8,thrust_limit_n=1.2,isp_s=2000.,efficiency=.5,array_power_1au_w=35000.,array_power_cap_w=20500.,minimum_ep_power_w=1000.,minimum_solar_radius_au=.8,power_taper_w=200.))),
      'flagship':dict(label='Hypothetical 6000 kg SEP flagship (60 kW)',vehicle=asdict(ElectricVehicle(initial_mass_kg=6000.,minimum_mass_kg=3500.,thrust_limit_n=1.2,isp_s=3000.,array_power_1au_w=60000.,array_power_cap_w=42000.,bus_power_w=2000.,minimum_ep_power_w=2000.,minimum_solar_radius_au=.75,power_taper_w=800.))),
      'probe':dict(label='Illustrative lightweight outer-planet probe',vehicle=asdict(ElectricVehicle(initial_mass_kg=1500.,minimum_mass_kg=1100.,thrust_limit_n=.3,isp_s=3000.,array_power_1au_w=15000.,array_power_cap_w=10500.,minimum_solar_radius_au=.75,power_taper_w=200.))),
      'freedom':dict(label='SR-1 Freedom-inspired hybrid · 12 t / 20 kWe + 48 kW solar (assumed fuel/Isp)',vehicle=asdict(ElectricVehicle(initial_mass_kg=12000.,minimum_mass_kg=11000.,thrust_limit_n=1.8,isp_s=2600.,efficiency=.6,array_power_1au_w=48000.,constant_power_w=20000.,reactor_start_days=30.,reactor_stop_days=120.,bus_power_w=2000.,array_power_cap_w=36000.,minimum_ep_power_w=500.,duty_cycle=.9,minimum_solar_radius_au=.7))),
      'nep_jimo':dict(label='Nuclear electric · paper-like 20 t / 95 kWe (6 t fuel allowance)',vehicle=asdict(ElectricVehicle(initial_mass_kg=20000.,minimum_mass_kg=14000.,thrust_limit_n=2.26,isp_s=6000.,efficiency=.7,array_power_1au_w=0.,constant_power_w=95000.,bus_power_w=0.,array_power_cap_w=95000.,minimum_ep_power_w=0.,duty_cycle=1.))),
      'nep_explorer':dict(label='Nuclear electric · hypothetical explorer (10 t / 100 kWe)',vehicle=asdict(ElectricVehicle(initial_mass_kg=10000.,minimum_mass_kg=5000.,thrust_limit_n=2.5,isp_s=6000.,efficiency=.7,array_power_1au_w=0.,constant_power_w=102000.,bus_power_w=2000.,array_power_cap_w=102000.,minimum_ep_power_w=0.,duty_cycle=.95)))}

MASS_SCALED_FIELDS=('initial_mass_kg','minimum_mass_kg','thrust_limit_n','array_power_1au_w','constant_power_w','bus_power_w','array_power_cap_w','minimum_ep_power_w','power_taper_w')

def power_description(vehicle):
    """Serializable model assumptions accompany every result, including failures."""
    v=ElectricVehicle(**vehicle) if isinstance(vehicle,dict) else vehicle
    mode='hybrid' if v.constant_power_w>0 and v.array_power_1au_w>0 else 'nuclear' if v.constant_power_w>0 else 'solar'
    return dict(mode=mode,constant_electrical_power_w=v.constant_power_w,solar_power_1au_w=v.array_power_1au_w,
        bus_power_w=v.bus_power_w,output_cap_w=v.array_power_cap_w,
        reactor_start_days=v.reactor_start_days,reactor_stop_days=v.reactor_stop_days,reactor_ramp_days=1.,
        note='Reactor output follows the configured activation interval, with one-day smooth startup/shutdown ramps; solar output remains available. Reactor, shielding, radiators and thrusters must fit within dry mass. Lifetime, thermal design and engineering mass closure are not modeled.' if v.constant_power_w>0 else 'Solar power varies with inverse square of Sun distance and array age.')

def capture_estimate(node):
    """Impulsive circularization from the saved incoming hyperbola; not applied."""
    if not node.get('body') or not node.get('peri_r_km'):return dict(available=False,applied=False,note='Arrival state unavailable in this legacy summary.')
    mu=electric_parameters(node['body'])[1];radius=electric_parameters(node['body'])[2]
    rp=float(np.linalg.norm(node['peri_r_km']));vinf=float(node['vinf_kms'])
    if mu<=0 or radius<=0:return dict(available=False,applied=False,note='A measured GM and radius are required for an orbital-capture estimate.')
    circular=math.sqrt(mu/rp);incoming=math.sqrt(vinf*vinf+2*mu/rp)
    return dict(available=True,applied=False,altitude_km=rp-radius,radius_km=rp,arrival_vinf_kms=vinf,
        circular_speed_kms=circular,delta_v_kms=incoming-circular,
        note='Ideal tangential chemical burn into a circular orbit at arrival periapsis. Not included in xenon, trajectory or flight time; use System ops to propagate capture. No terrain, binaries, tides or nonspherical gravity are modeled.')

def scale_vehicle(preset,wet_mass_kg):
    """Scale a reference design, including hardware, to preserve acceleration."""
    if preset not in vehicle_presets():raise ValueError('Unknown electric vehicle preset')
    mass=float(wet_mass_kg)
    if not math.isfinite(mass) or mass<=0:raise ValueError('Wet mass must be positive and finite')
    v=dict(vehicle_presets()[preset]['vehicle']);factor=mass/v['initial_mass_kg']
    for key in MASS_SCALED_FIELDS:v[key]*=factor
    return asdict(ElectricVehicle(**v))

def study_presets():
    data=json.loads((RESOURCE_ROOT/'departure_seeds/electric_missions.json').read_text(encoding='utf-8'))
    return data['missions']

def normalize_thrust_windows(value):
    """Per-leg allowed arcs as fractions of the finite-SOI cruise duration.

    None leaves all legs unrestricted; a null leg uses the normal guard/cutoff;
    an empty leg forces coasting throughout. Explicit arcs are hard constraints.
    """
    if value is None:return None
    if not isinstance(value,list):raise ValueError('Thrust windows must be a list of per-leg arcs')
    result=[]
    for arcs in value:
        if arcs is None:result.append(None);continue
        if not isinstance(arcs,list):raise ValueError('Each thrust-window leg must be a list or null')
        checked=[]
        for arc in arcs:
            if not isinstance(arc,(list,tuple)) or len(arc)!=2:raise ValueError('A thrust arc needs start/end fractions')
            a,b=map(float,arc)
            if not math.isfinite(a+b) or not 0<=a<b<=1 or (checked and a<checked[-1][1]):raise ValueError('Thrust arcs must be ordered, disjoint fractions between 0 and 1')
            checked.append([a,b])
        result.append(checked)
    return result


def allowed_thrust_windows(options,left,right,index):
    duration=right['entry_jd_tdb']-left['exit_jd_tdb']
    if duration<=0:raise ValueError('Overlapping planetary patches: no solar cruise interval')
    guard=min(options['coast_days'],duration*.1);end=duration-guard
    cutoff=options.get('cutoff_jd_tdb')
    if cutoff is not None:end=min(end,cutoff-left['exit_jd_tdb'])
    schedule=options.get('thrust_windows_fraction')
    if schedule is not None and index>=len(schedule):raise ValueError('Thrust windows need one entry per cruise leg')
    arcs=None if schedule is None else schedule[index]
    arcs=[[0.,1.]] if arcs is None else arcs
    return [[max(guard,a*duration),min(end,b*duration)] for a,b in arcs if min(end,b*duration)>max(guard,a*duration)]


def electric_target(descriptor):
    from horizons_targets import canonical_target,register_target,moon_model_notice
    if not isinstance(descriptor,dict):raise ValueError('Resolve and confirm a Horizons destination first')
    descriptor=canonical_target(descriptor);register_target(descriptor)
    notice=moon_model_notice(descriptor)
    if notice:raise ValueError(notice)
    if str(descriptor['id'])=='10':raise ValueError('The Sun cannot be an electric terminal target')
    return descriptor


def electric_parameters(body):
    if body in BODIES:return BODIES[body]
    from horizons_targets import identity
    from moon_targets import parent_parameters
    descriptor=identity(body)
    try:return parent_parameters(body)
    except ValueError:pass
    radius=float(descriptor.get('effective_radius_km') or 0.)
    if not math.isfinite(radius) or radius<0:raise ValueError('Invalid Horizons target radius')
    # Unknown mass is never invented from an object name or assumed density.
    return int(descriptor['id']),0.,radius,0.


def relative_patch_state(node,date):
    mu=electric_parameters(node['body'])[1];dt=(date-node['periapsis_jd_tdb'])*DAY
    if mu==0:return np.r_[np.array(node['peri_r_km'])+dt*np.array(node['peri_v_kms']),node['peri_v_kms']]
    return hyperbolic_state(mu,np.array(node['peri_r_km']),np.array(node['peri_v_kms']),dt)


def normalize_options(raw):
    raw=raw or {};presets=vehicle_presets();key=raw.get('vehicle_preset','uop')
    if key not in presets:raise ValueError('Unknown electric vehicle preset')
    vehicle=dict(presets[key]['vehicle']);vehicle.update(raw.get('vehicle',{}));v=ElectricVehicle(**vehicle)
    options=dict(vehicle_preset=key,vehicle=asdict(v),segment_days=float(raw.get('segment_days',30)),step_days=float(raw.get('step_days',.125)),
       compute_backend=raw.get('compute_backend','cpu'),cpu_workers=int(raw.get('cpu_workers',1)),maxiter=int(raw.get('maxiter',180)),coast_days=float(raw.get('coast_days',2)),position_tolerance_km=float(raw.get('position_tolerance_km',10)),velocity_tolerance_mps=float(raw.get('velocity_tolerance_mps',1)))
    if options['compute_backend'] not in ('cpu','gpu','auto'):raise ValueError('Unknown electric compute backend')
    for key,lo,hi in [('cpu_workers',1,16),('segment_days',1,180),('step_days',.01,1),('maxiter',1,1500),('coast_days',0,30),('position_tolerance_km',.01,100),('velocity_tolerance_mps',.00001,10)]:
        if not math.isfinite(options[key]) or not lo<=options[key]<=hi:raise ValueError('Electric '+key+' is outside the supported range')
    cutoff=raw.get('cutoff_jd_tdb')
    if cutoff is not None and not math.isfinite(float(cutoff)):raise ValueError('Invalid electric cutoff epoch')
    options['cutoff_jd_tdb']=float(cutoff) if cutoff is not None else None
    options['thrust_windows_fraction']=normalize_thrust_windows(raw.get('thrust_windows_fraction'))
    options['target_object']=electric_target(raw['target_object']) if raw.get('target_object') else None
    options['method']=raw.get('method','joint')
    if options['method'] not in ('joint','fixed'):raise ValueError('Unknown electric shooting method')
    return options


def preset_options(raw,preset):
    """Apply mission defaults only to omitted settings; preserve user edits."""
    mission=next((m for m in study_presets() if m['id']==preset),None)
    if mission is None:raise ValueError('Unknown electric study preset')
    defaults=dict(vehicle_preset=mission['vehicle_preset'],method=mission.get('recommended_method','joint'),cutoff_jd_tdb=mission.get('cutoff_jd_tdb'),thrust_windows_fraction=mission.get('thrust_windows_fraction'),target_object=mission.get('target_object'))
    values=dict(defaults,**(raw or {}))
    # A connected custom design must replay with its demonstrated fuel/hardware.
    # Explicit vehicle edits win; a different reference selects its own defaults.
    recommended=mission.get('recommended_vehicle',{}) if values['vehicle_preset']==mission['vehicle_preset'] else {}
    values['vehicle']=dict(recommended,**((raw or {}).get('vehicle') or {}))
    return normalize_options(values)


def connection_failures(reports,total_legs):
    failures=[]
    for i,r in enumerate(reports):
        if r.get('feasible'):continue
        reasons=[];vehicle=r.get('vehicle',{})
        if r.get('final_mass_kg',float('inf'))<vehicle.get('minimum_mass_kg',0)-1e-5:reasons.append('xenon allowance exceeded')
        if r.get('minimum_solar_radius_au',float('inf'))<vehicle.get('minimum_solar_radius_au',0)-1e-8:reasons.append('minimum Sun distance violated')
        if r.get('maximum_command_norm',0)>1+1e-7:reasons.append('thrust limit exceeded')
        if r.get('position_error_km',0)>r.get('position_tolerance_km',10):reasons.append(f"position missed by {r['position_error_km']:,.1f} km")
        if r.get('velocity_error_mps',0)>r.get('velocity_tolerance_mps',1):reasons.append(f"velocity missed by {r['velocity_error_mps']:,.2f} m/s")
        failures.append(f"Leg {i+1} ({r.get('from_body','?')} → {r.get('to_body','?')}): "+('; '.join(reasons) or 'independent replay did not pass'))
    if len(reports)<total_legs:failures.append(f'Only {len(reports)} of {total_legs} legs could be attempted within the mass allowance')
    return failures

def prepare_ephemerides(cache,bodies,start,end,progress=lambda **k:None):
    for body in set(bodies):
        from horizons_targets import identity
        identity(body)  # Registered, resolved objects use the same strict cache checks.
        try:Ephemerides(cache,[body],start,end,1.,mercury_fine=False)
        except ValueError:
            progress(message='Downloading JPL vectors for '+body)
            fetch(cache,body,start,end,1.)
    return Ephemerides(cache,bodies,start,end,1.,mercury_fine=False)

def unit(v):
    v=np.asarray(v,dtype=float);n=np.linalg.norm(v)
    if n<1e-8 or not np.isfinite(v).all():raise ValueError('Degenerate electric flyby asymptote')
    return v/n

def node_from_peri(body,date,r,v,ep,kind='flyby'):
    mu=electric_parameters(body)[1];r=np.asarray(r,dtype=float);v=np.asarray(v,dtype=float);rp=float(np.linalg.norm(r));speed2=float(v@v-2*mu/rp)
    if mu==0:
        if kind!='arrival':raise ValueError('An object without measured gravity is supported only as a terminal approach')
        if np.linalg.norm(v)<1e-6:raise ValueError('Require a nonzero relative approach velocity')
        if abs(r@v)>1e-6*rp*np.linalg.norm(v):raise ValueError('Approach radius must be perpendicular to relative velocity')
        if rp<=electric_parameters(body)[2]:raise ValueError('Approach lies below the target radius')
        state=ep.state(body,date)+np.r_[r,v]
        return dict(body=body,kind=kind,periapsis_jd_tdb=float(date),altitude_km=rp-electric_parameters(body)[2],peri_r_km=r.tolist(),peri_v_kms=v.tolist(),incoming_vinf_kms=v.tolist(),outgoing_vinf_kms=v.tolist(),vinf_kms=float(np.linalg.norm(v)),soi_radius_km=0.,entry_jd_tdb=float(date),exit_jd_tdb=float(date),entry_state_km_kms=state.tolist(),exit_state_km_kms=state.tolist(),arrival_model='Geometric finite-offset approach; target gravity omitted because no measured GM is available')
    if speed2<=0:raise ValueError('Bound planetary orbit cannot be replaced by an unpowered hyperbolic patch')
    if abs(r@v)>1e-6*rp*np.linalg.norm(v):raise ValueError('Electric patch state must be tangent at periapsis')
    if rp<=electric_parameters(body)[2]:raise ValueError('Electric flyby is below the surface of '+body)
    planet=ep.state(body,date);soi=np.linalg.norm(planet[:3])*(mu/MU_SUN)**.4
    if rp>=.9*soi:raise ValueError('Electric flyby periapsis is outside its finite patch')
    tau=hyperbolic_time(mu,rp,math.sqrt(speed2),soi)/DAY
    a=date-tau;b=date+tau
    before=ep.state(body,a)+hyperbolic_state(mu,r,v,-tau*DAY)
    after=ep.state(body,b)+hyperbolic_state(mu,r,v,tau*DAY)
    p=r/rp;t=unit(v);alpha=math.asin(1/(1+rp*speed2/mu));speed=math.sqrt(speed2)
    return dict(body=body,kind=kind,periapsis_jd_tdb=float(date),altitude_km=rp-electric_parameters(body)[2],peri_r_km=r.tolist(),peri_v_kms=v.tolist(),
        incoming_vinf_kms=(speed*(math.sin(alpha)*p+math.cos(alpha)*t)).tolist(),outgoing_vinf_kms=(speed*(-math.sin(alpha)*p+math.cos(alpha)*t)).tolist(),
        vinf_kms=speed,soi_radius_km=float(soi),entry_jd_tdb=float(a),exit_jd_tdb=float(b),entry_state_km_kms=before.tolist(),exit_state_km_kms=after.tolist())

def node_from_osculating(body,date,relative_state,ep,kind='flyby'):
    mu=electric_parameters(body)[1];r=np.array(relative_state[:3]);v=np.array(relative_state[3:]);rn=np.linalg.norm(r);h=np.cross(r,v);hn=np.linalg.norm(h)
    evec=np.cross(v,h)/mu-r/rn;e=np.linalg.norm(evec)
    if e<=1:raise ValueError('JPL reference is already captured at '+body+'; chemical capture is outside this SEP cruise model')
    p=evec/e;t=unit(np.cross(h,p));rp=hn*hn/(mu*(1+e));vinf=math.sqrt(v@v-2*mu/rn)
    F=math.asinh(float(r@v)/(e*math.sqrt(mu*(mu/(vinf*vinf)))))
    elapsed=mu/vinf**3*(e*math.sinh(F)-F)
    return node_from_peri(body,date-elapsed/DAY,rp*p,math.sqrt(vinf*vinf+2*mu/rp)*t,ep,kind)


def planet_patch_dates(node,start,end):
    """Resolve fast periapsis motion for cubic XYZV playback, in inertial axes."""
    if end==start and electric_parameters(node['body'])[1]==0:return np.array([float(start)])
    if end<=start:raise ValueError('Require increasing planetary patch times')
    mu=electric_parameters(node['body'])[1];r=np.array(node['peri_r_km']);v=np.array(node['peri_v_kms']);date=node['periapsis_jd_tdb']
    maximum_step=min(21600.,max(60.,(end-start)*DAY/100));dates=[float(start)];t=float(start)
    while t<end:
        state=hyperbolic_state(mu,r,v,(t-date)*DAY)
        dt=min(maximum_step,max(1.,.025*np.linalg.norm(state[:3])/np.linalg.norm(state[3:])))
        t=min(float(end),t+dt/DAY);dates.append(t)
    if start<=date<=end:dates.append(float(date))
    return np.unique(dates)

def node_from_asymptotes(body,date,incoming,outgoing,ep,altitude=200.,kind='flyby'):
    mu=electric_parameters(body)[1];radius=electric_parameters(body)[2];planet=ep.state(body,date);soi=np.linalg.norm(planet[:3])*(mu/MU_SUN)**.4
    if incoming is None or outgoing is None:
        a=unit(outgoing if incoming is None else incoming);speed=np.linalg.norm(outgoing if incoming is None else incoming)
        if speed<(.15 if body in BODIES else 1e-6):raise ValueError('Nearly co-orbital Lambert boundary: select a different seed or provide an explicit departure vector')
        rp=radius+altitude;alpha=math.asin(1/(1+rp*speed*speed/mu)) if mu else 0.
        normal=np.cross(a,planet[3:]);normal=unit(normal if np.linalg.norm(normal)>1e-6 else np.cross(a,[0,0,1]))
        w=unit(np.cross(normal,a));p=math.sin(alpha)*a+math.cos(alpha)*w
        t=math.cos(alpha)*a-math.sin(alpha)*w
        if incoming is None:p=-math.sin(alpha)*a+math.cos(alpha)*w;t=a*math.cos(alpha)+w*math.sin(alpha)
        return node_from_peri(body,date,rp*p,math.sqrt(speed*speed+2*mu/rp)*t,ep,kind)
    speed=(np.linalg.norm(incoming)+np.linalg.norm(outgoing))/2
    if speed<.3:raise ValueError('Nearly co-orbital flyby branch is not an electric mission seed')
    a=unit(incoming);b=unit(outgoing);angle=math.acos(float(np.clip(a@b,-1,1)))
    maximum=2*math.asin(1/(1+(radius+altitude)*speed*speed/mu))
    minimum=2*math.asin(1/(1+.5*soi*speed*speed/mu))
    target=float(np.clip(angle,minimum*1.001,maximum*.999))
    perp=b-a*(a@b)
    if np.linalg.norm(perp)<1e-8:perp=np.cross(a,[0,0,1])
    b=a*math.cos(target)+unit(perp)*math.sin(target)
    # Equal-speed geometry has an exact analytic bisector. Avoid the tiny
    # out-of-plane roundoff of the more general powered-flyby construction.
    rp=mu/(speed*speed)*(1/math.sin(target/2)-1)
    peri_position=rp*unit(a-b);peri_velocity=math.sqrt(speed*speed+2*mu/rp)*unit(a+b)
    return node_from_peri(body,date,peri_position,peri_velocity,ep,kind)

def candidate_plan(q,ep,options):
    if not math.isfinite(q.get('launch_c3_km2_s2',math.nan)) or q.get('launch_c3_km2_s2',math.nan)<0:raise ValueError('Electric candidate seeds require a finite, nonnegative launch C3')
    events=q['events'];segments=q['segments'];incoming=[];outgoing=[]
    if any(e['body'] not in BODIES for e in events[:-1]):raise ValueError('Small bodies are terminal targets; only planets can be assist bodies in this electric model')
    for i,event in enumerate(events):
        date=event['julian_date_tdb'];planet=ep.state(event['body'],date);prior=[s for s in segments if abs(s['end_jd']-date)<1e-6];after=[s for s in segments if abs(s['start_jd']-date)<1e-6]
        incoming.append(kepler(np.array(prior[-1]['r']),np.array(prior[-1]['v']),(date-prior[-1]['start_jd'])*DAY)[1]-planet[3:] if prior else None)
        outgoing.append(np.array(after[0]['v'])-planet[3:] if after else None)
    nodes=[node_from_asymptotes(e['body'],e['julian_date_tdb'],incoming[i],outgoing[i],ep,
        altitude=options.get('arrival_altitude_km',1000.) if e['body'] not in BODIES else 200. if e['body'] in ['Earth','Venus','Mercury','Mars'] else 10000.,kind='departure' if i==0 else 'arrival' if i==len(events)-1 else 'flyby') for i,e in enumerate(events)]
    plan=dict(name=q.get('mission_name') or q['sequence']+' electric study',sequence=q['sequence'],source_candidate_id=q['id'],nodes=nodes,
      target_object=options.get('target_object'),source_note='Candidate DSMs and powered flyby impulses are not applied. EP must connect newly constructed unpowered flybys. This is a new variant, not validation of the original Lambert path.')
    plan['warm_controls']=spread_impulse_guesses(plan,options,q.get('dsms',[]))
    return plan

def spread_impulse_guesses(plan,options,impulses):
    """Turn impulse vectors into bounded initial *thrust guesses*, never burns."""
    vehicle=ElectricVehicle(**options['vehicle']);result=[];launch=plan['nodes'][0]['periapsis_jd_tdb']
    for i,(left,right) in enumerate(zip(plan['nodes'],plan['nodes'][1:])):
        a=left['exit_jd_tdb'];days=right['entry_jd_tdb']-a;windows=allowed_thrust_windows(options,left,right,i)
        segment=min(options['segment_days'],max(.1,sum(y-x for x,y in windows)/4)) if windows else options['segment_days'];edges,active=grid(days,windows,segment)
        mids=(edges[:-1]+edges[1:])/2;dt=np.diff(edges);commands=np.zeros((len(dt),3));capacity=[]
        for t in mids:
            r,_=kepler(np.array(left['exit_state_km_kms'][:3]),np.array(left['exit_state_km_kms'][3:]),t*DAY)
            capacity.append(thrust_capacity(np.linalg.norm(r)/AU,a+t-launch,vehicle.vector()))
        capacity=np.array(capacity)
        for impulse in impulses:
            date=impulse.get('jd_tdb',impulse.get('julian_date_tdb'))
            vector=impulse.get('vector_kms',impulse.get('delta_v_vector_kms'))
            if date is None or vector is None or not a<date<right['entry_jd_tdb']:continue
            dv=np.asarray(vector)*1000.;width=min(60.,days/5)
            for _ in range(12):
                weights=np.exp(-.5*((mids-(date-a))/width)**2)*active*(capacity>0)
                norm=float(weights@dt)
                if norm<=0:break
                add=vehicle.initial_mass_kg*weights[:,None]*dv[None,:]/(DAY*norm*np.maximum(capacity,1e-12)[:,None])
                if np.max(np.linalg.norm(add,axis=1))<=.9 or width>days*3:break
                width*=1.5
            if norm>0:commands+=add
        commands/=np.maximum(1.,np.linalg.norm(commands,axis=1)/.95)[:,None]
        result.append(dict(edges_days=edges.tolist(),controls=commands.tolist()) if np.linalg.norm(commands)>1e-12 else None)
    return result

def solve_plan(plan,options,output,ep=None,progress=lambda **k:None):
    output=Path(output);output.mkdir(parents=True,exist_ok=True);atomic_json(output/'plan.json',plan);atomic_json(output/'options.json',options)
    for file in ['trajectory.csv','trajectory.xyzv']:(output/file).unlink(missing_ok=True)
    nodes=plan['nodes']
    if options.get('thrust_windows_fraction') is not None and len(options['thrust_windows_fraction'])!=len(nodes)-1:raise ValueError('Thrust windows need one entry per cruise leg')
    vehicle=ElectricVehicle(**options['vehicle']);mass=vehicle.initial_mass_kg;launch=nodes[0]['periapsis_jd_tdb'];reports=[];histories=[];schedules=[]
    for i,(left,right) in enumerate(zip(nodes,nodes[1:])):
        progress(message=f'Electric leg {i+1}/{len(nodes)-1}: {left["body"]} → {right["body"]}',leg=i+1,total_legs=len(nodes)-1)
        a=left['exit_jd_tdb'];b=right['entry_jd_tdb'];days=b-a
        if days<=0:raise ValueError('Overlapping planetary patches: no solar cruise interval')
        windows=allowed_thrust_windows(options,left,right,i)
        current=replace(vehicle,initial_mass_kg=mass,array_age_days=a-launch)
        result=solve_arc(np.array(left['exit_state_km_kms']),np.array(right['entry_state_km_kms']),days,current,windows=windows,
          segment_days=min(options['segment_days'],max(.1,sum(y-x for x,y in windows)/4)) if windows else options['segment_days'],step_days=options['step_days'],maxiter=options['maxiter'],
          position_tolerance_km=options['position_tolerance_km'],velocity_tolerance_mps=options['velocity_tolerance_mps'],
          compute_backend=options.get('compute_backend','cpu'),cpu_workers=options.get('cpu_workers',1),initial_controls=plan.get('warm_controls',[None]*(len(nodes)-1))[i],
          progress=lambda data:progress(**dict(data, message=data.get('message') or f'Leg {i+1}: iteration {data.get("iteration",0)}; xenon {data.get("propellant_kg",0):.2f} kg',leg=i+1,total_legs=len(nodes)-1)))
        r=result['report'];r.update(index=i,from_body=left['body'],to_body=right['body'],start_jd_tdb=a,end_jd_tdb=b)
        atomic_json(output/f'leg_{i+1:02d}_report.json',r);atomic_json(output/f'leg_{i+1:02d}_controls.json',dict(edges_days=result['edges'].tolist(),controls=result['controls'].tolist()))
        times=result['times_days']+a;states=result['states_km_kms_kg'];histories.append((times,states))
        np.savetxt(output/f'leg_{i+1:02d}_diagnostic.csv',np.column_stack([times,states]),delimiter=',',comments='',header='jd_tdb,x_km,y_km,z_km,vx_kms,vy_kms,vz_kms,mass_kg,integrated_thrust_dv_kms')
        for a0,b0,u in zip(result['edges'],result['edges'][1:],result['controls']):schedules.append(dict(leg=i+1,start_jd_tdb=a+a0,end_jd_tdb=a+b0,capacity_fraction=float(np.linalg.norm(u)),ux=u[0],uy=u[1],uz=u[2]))
        reports.append(r);mass=float(states[-1,6])
        # Preserve diagnostic results for later legs without violating minimum
        # mass in the next solve. A failed budget ends the physically allowed tour.
        if mass<vehicle.minimum_mass_kg+1e-6:break
    complete=len(reports)==len(nodes)-1 and all(r['feasible'] for r in reports)
    report=dict(model=MODEL,name=plan['name'],sequence=plan['sequence'],status='connected_within_reduced_model' if complete else 'not_connected',feasible=complete,
      automatic_sharing_allowed=False,initial_mass_kg=vehicle.initial_mass_kg,final_mass_kg=mass,propellant_kg=vehicle.initial_mass_kg-mass,
      integrated_thrust_delta_v_kms=sum(r['integrated_thrust_delta_v_kms'] for r in reports),legs=reports,flybys=nodes[1:-1],launch_c3_km2_s2=nodes[0]['vinf_kms']**2,
      hidden_patch_burn_kms=0.,arrival_vinf_kms=nodes[-1]['vinf_kms'],source_candidate_id=plan.get('source_candidate_id'),
      limitation='Fixed dates/asymptotes, simplified power/throttle, Sun-only cruise. Endpoint matches are not a full n-body or spacecraft engineering validation. Chemical capture is not included.')
    report['thrust_windows_fraction']=options.get('thrust_windows_fraction')
    report['source_note']=plan.get('source_note','')
    report['target_object']=options.get('target_object')
    report['repository_source_id']=plan.get('repository_source_id')
    report['arrival_model']=nodes[-1].get('arrival_model','Finite two-body gravitational arrival patch')
    report['power_model']=power_description(vehicle)
    report['capture_estimate']=capture_estimate(nodes[-1])
    report['failure_reasons']=connection_failures(reports,len(nodes)-1)
    atomic_json(output/'electric_report.json',report)
    with (output/'thrust_schedule.csv').open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=list(schedules[0]) if schedules else ['leg']);w.writeheader();w.writerows(schedules)
    if complete:
        joined=[];dv_offset=0.
        for i,(times,states) in enumerate(histories):
            if ep is not None:
                n=nodes[i];start=n['periapsis_jd_tdb'] if i==0 else n['entry_jd_tdb'];end=n['exit_jd_tdb'];mu=electric_parameters(n['body'])[1]
                patch_times=planet_patch_dates(n,start,end)
                for date in patch_times:
                    s=ep.state(n['body'],date)+relative_patch_state(n,date)
                    joined.append(np.r_[date,s,states[0,6],dv_offset])
            states=states.copy();states[:,7]+=dv_offset;joined.extend(np.column_stack([times,states]));dv_offset=states[-1,7]
        if ep is not None:
            n=nodes[-1];mu=electric_parameters(n['body'])[1]
            for date in planet_patch_dates(n,n['entry_jd_tdb'],n['periapsis_jd_tdb'])[1:]:
                s=ep.state(n['body'],date)+relative_patch_state(n,date)
                joined.append(np.r_[date,s,mass,dv_offset])
        joined=np.array(joined);order=np.argsort(joined[:,0],kind='stable');joined=joined[order];joined=joined[np.r_[True,np.diff(joined[:,0])>1e-10]]
        np.savetxt(output/'trajectory.csv',joined,delimiter=',',comments='',header='jd_tdb,x_km,y_km,z_km,vx_kms,vy_kms,vz_kms,mass_kg,integrated_thrust_dv_kms')
        np.savetxt(output/'trajectory.xyzv',joined[:,:7],fmt=['%.12f']+['%.9f']*6,header='Experimental finite-thrust Sun/ECLIPJ2000 km km/s JD TDB; inspect electric_report.json')
    plot_result(output,histories,plan,reports)
    from electric_reporting import write_electric_report
    write_electric_report(output,plan,options,report,histories,schedules)
    message='All electric cruise legs connected within model.' if complete else 'Not connected. '+' | '.join(report['failure_reasons'])+'. Diagnostics saved; no joined trajectory exported.'
    atomic_json(output/'status.json',dict(state='finished',message=message,feasible=complete,failure_reasons=report['failure_reasons']))
    return report

def plot_result(output,histories,plan,reports):
    import matplotlib;matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig,axes=plt.subplots(1,3,figsize=(16,5));fig.suptitle(plan['name']+' — electric study')
    vehicle=ElectricVehicle(**json.loads((Path(output)/'options.json').read_text())['vehicle']);p=vehicle.vector();p[11]=0.;history_rows=[]
    for (dates,states),r in zip(histories,reports):
        axes[0].plot(states[:,0]/AU,states[:,1]/AU,ls='-' if r['feasible'] else '--',label=f'{r["from_body"]}–{r["to_body"]} '+('matched' if r['feasible'] else 'NOT matched'))
        i=r['index'];controls=json.loads((Path(output)/f'leg_{i+1:02d}_controls.json').read_text());edges=np.array(controls['edges_days']);u=np.array(controls['controls']);idx=np.clip(np.searchsorted(edges,dates-dates[0],side='right')-1,0,len(u)-1)
        elapsed=dates-plan['nodes'][0]['periapsis_jd_tdb'];radii=np.linalg.norm(states[:,:3],axis=1)/AU;capacity=np.array([thrust_capacity(radius,t,p) for radius,t in zip(radii,elapsed)]);force=capacity[:,None]*u[idx];magnitude=np.linalg.norm(force,axis=1)
        axes[1].plot(elapsed/365.25,magnitude*1000,label=f'Leg {i+1}');axes[2].plot(elapsed/365.25,states[:,6])
        active_points=states[:,:2].copy()/AU;active_points[magnitude<.001]=np.nan;axes[0].plot(active_points[:,0],active_points[:,1],color='darkorange',lw=2,alpha=.8)
        for t,radius,f,mag,mass in zip(dates,radii,force,magnitude,states[:,6]):history_rows.append(dict(leg=i+1,jd_tdb=t,calendar_tdb=calendar(t),solar_distance_au=radius,fx_n=f[0],fy_n=f[1],fz_n=f[2],thrust_n=mag,mass_kg=mass,xenon_flow_kg_s=mag/(9.80665*vehicle.isp_s)))
    axes[0].scatter([0],[0],c='orange');axes[0].set(xlabel='Ecliptic X (AU)',ylabel='Ecliptic Y (AU)',aspect='equal');axes[0].legend(fontsize=7)
    axes[1].set(xlabel='Years after launch',ylabel='Duty-averaged thrust (mN)');axes[2].set(xlabel='Years after launch',ylabel='Remaining mass (kg)')
    for ax in axes:ax.grid(alpha=.2)
    fig.tight_layout();fig.savefig(output/'electric_trajectory.png',dpi=150);plt.close(fig)
    if history_rows:
        with (Path(output)/'thrust_history.csv').open('w',newline='',encoding='utf-8') as f:
            writer=csv.DictWriter(f,fieldnames=list(history_rows[0]));writer.writeheader();writer.writerows(history_rows)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--candidate',type=Path);p.add_argument('--preset');p.add_argument('--options',type=Path,required=True);p.add_argument('--cache',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True)
    def progress(**data):atomic_json(a.output/'status.json',dict(state='running',**data));print(json.dumps(data),flush=True)
    try:
        raw=json.loads(a.options.read_text());options=preset_options(raw,a.preset) if a.preset else normalize_options(raw);atomic_json(a.output/'status.json',dict(state='running',message='Preparing electric mission boundaries'))
        if a.candidate:
            q=json.loads(a.candidate.read_text());dates=q['dates_jd_tdb'];ep=prepare_ephemerides(a.cache,q['bodies'],dates[0]-20,dates[-1]+180,progress)
            plan=candidate_plan(q,ep,options)
        else:
            from electric_seeds import preset_plan
            plan,ep,options=preset_plan(a.preset,a.cache,options,progress)
        if options['method']=='joint':
            from electric_multiple_shooting import solve_joint
            report=solve_joint(plan,options,a.output,ep,progress,finalize=False)
            if not report['feasible']:
                progress(message='Joint geometry prepared; polishing full cruise arcs against independent endpoint constraints')
                refined=json.loads((a.output/'plan.json').read_text());refined['warm_controls']=[json.loads((a.output/f'leg_{i+1:02d}_controls.json').read_text()) for i in range(len(refined['nodes'])-1)]
                atomic_json(a.output/'joint_replay_report.json',report)
                solve_plan(refined,options,a.output,ep,progress)
            else:atomic_json(a.output/'status.json',dict(state='finished',message='All electric legs connected within model.',feasible=True))
        else:solve_plan(plan,options,a.output,ep,progress)
    except KeyboardInterrupt:
        atomic_json(a.output/'status.json',dict(state='cancelled',message='Electric study interrupted; completed diagnostics preserved.'));raise
    except Exception as exc:
        atomic_json(a.output/'status.json',dict(state='failed',message=str(exc)));traceback.print_exc();raise

if __name__=='__main__':main()
