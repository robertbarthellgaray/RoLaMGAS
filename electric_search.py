"""Local launch-window searches around transported finite-thrust control histories.

Every displayed candidate must independently replay all cruise arcs. A shifted
seed is only an initial guess. Planet positions, finite patches, thrust power
and carried mass are recalculated at the new dates.
"""
import bootstrap
from pathlib import Path
from dataclasses import replace
import argparse,copy,hashlib,json,math,re,time,traceback
import numpy as np
from scipy.optimize import least_squares
from ephemeris import AU,DAY,MU_SUN,BODIES,jd,calendar,atomic_json
from dynamics import kepler,lambert
from integrate_export import hyperbolic_state
from electric_propulsion import study_presets,vehicle_presets,normalize_options,scale_vehicle,prepare_ephemerides,node_from_peri,node_from_asymptotes,solve_plan,allowed_thrust_windows,electric_target,electric_parameters,capture_estimate
from electric_multiple_shooting import encode_nodes,decode_nodes
from low_thrust import ElectricVehicle,initial_state,_propagate,thrust_capacity
from app_paths import DATA_ROOT

YEAR=365.256363004
FAMILIES=('direct','EEX','EEEX','EJX','EEJX','other')
REFERENCE_VEHICLES=dict(Mercury='bepi',Venus='bepi',Earth='probe',Mars='probe',
    Jupiter='flagship',Saturn='flagship',Uranus='flagship',Neptune='flagship')

def route_family(bodies):
    if len(bodies)==2:return 'direct'
    if len(bodies)==3 and bodies[:2]==['Earth','Earth']:return 'EEX'
    if len(bodies)==4 and bodies[:3]==['Earth']*3:return 'EEEX'
    if len(bodies)==3 and bodies[:2]==['Earth','Jupiter']:return 'EJX'
    if len(bodies)==4 and bodies[:3]==['Earth','Earth','Jupiter']:return 'EEJX'
    return 'other'

def normalize_search(raw):
    raw=raw or {};target=raw.get('target')
    descriptor=electric_target(raw['target_object']) if raw.get('target_object') else None
    if descriptor:target=descriptor['name']
    if target not in BODIES and descriptor is None:raise ValueError('Choose a planet or resolve a Horizons destination first')
    start=float(raw['start_jd_tdb']) if 'start_jd_tdb' in raw else jd(raw.get('launch_start','2030-01-01'))
    end=float(raw['end_jd_tdb']) if 'end_jd_tdb' in raw else jd(raw.get('launch_end','2040-12-31'))
    if descriptor:
        from horizons_targets import target_for_epoch
        descriptor=target_for_epoch(descriptor,start)
    altitude=float(raw.get('arrival_altitude_km',1000.))
    if not math.isfinite(altitude) or not .001<=altitude<=1e7:raise ValueError('Approach altitude/distance must be between 0.001 and 10,000,000 km')
    goal=raw.get('arrival_goal','flyby');capture_budget=float(raw.get('max_capture_dv_kms',.5))
    if goal not in ('flyby','capture'):raise ValueError('Unknown electric arrival goal')
    if not math.isfinite(capture_budget) or capture_budget<=0:raise ValueError('Capture burn budget must be positive and finite')
    values=dict(target=target,target_object=descriptor,arrival_altitude_km=altitude,arrival_goal=goal,max_capture_dv_kms=capture_budget,start_jd_tdb=start,end_jd_tdb=end,launch_step_days=float(raw.get('launch_step_days',90)),
        compute_backend=raw.get('compute_backend','cpu'),cpu_workers=int(raw.get('cpu_workers',1)),max_attempts=int(raw.get('max_attempts',12)),search_iterations=int(raw.get('search_iterations',45)),
        polish_iterations=int(raw.get('polish_iterations',25)),
        minimum_c3=float(raw.get('minimum_c3',0)),maximum_c3=float(raw.get('maximum_c3',60)),
        max_flight_years=float(raw.get('max_flight_years',25)),max_arrival_vinf_kms=float(raw.get('max_arrival_vinf_kms',15)),
        objective=raw.get('objective','fuel'),families=list(raw.get('families') or []),seed_id=raw.get('seed_id'),
        local_seed=copy.deepcopy(raw.get('local_seed')),date_windows_jd=raw.get('date_windows_jd'),refinement_source=raw.get('refinement_source'),
        launch_c3=None if raw.get('launch_c3') is None else float(raw['launch_c3']),
        wet_mass_kg=None if raw.get('wet_mass_kg') is None else float(raw['wet_mass_kg']),
        xenon_mass_kg=None if raw.get('xenon_mass_kg') is None else float(raw['xenon_mass_kg']),
        spacecraft_mode=raw.get('spacecraft_mode','scaled_reference' if raw.get('wet_mass_kg') is not None else 'fixed_hardware'),
        reference_vehicle=raw.get('reference_vehicle','automatic'),steering_terms=int(raw.get('steering_terms',6)))
    if values['launch_c3'] is not None:
        if not math.isfinite(values['launch_c3']) or not 0<=values['launch_c3']<=250:raise ValueError('Initial launch C3 must be between 0 and 250 km²/s²')
        values['minimum_c3']=values['maximum_c3']=values['launch_c3']
    mass=values['wet_mass_kg'];xenon=values['xenon_mass_kg']
    if mass is not None and (not math.isfinite(mass) or not 1<=mass<=1e7):raise ValueError('Initial wet mass must be between 1 and 10,000,000 kg')
    if xenon is not None and (mass is None or not math.isfinite(xenon) or not 0<=xenon<mass):raise ValueError('Xenon allowance must be nonnegative and smaller than the initial wet mass')
    if values['spacecraft_mode'] not in ('scaled_reference','fixed_hardware'):raise ValueError('Unknown electric spacecraft sizing mode')
    if values['reference_vehicle']!='automatic' and values['reference_vehicle'] not in vehicle_presets():raise ValueError('Unknown electric reference vehicle')
    if not 2<=values['steering_terms']<=8:raise ValueError('Use 2 to 8 electric steering terms')
    if not math.isfinite(start+end) or not start<=end or end-start>80*YEAR:raise ValueError('Use an ordered launch window spanning at most 80 years')
    if values['compute_backend'] not in ('cpu','gpu','auto'):raise ValueError('Unknown electric compute backend')
    for key,low,high in [('cpu_workers',1,16),('launch_step_days',1,730),('max_attempts',1,200),('search_iterations',2,300),('polish_iterations',1,300),('minimum_c3',0,250),('maximum_c3',0,250),('max_flight_years',.1,60),('max_arrival_vinf_kms',.01,100)]:
        if not math.isfinite(values[key]) or not low<=values[key]<=high:raise ValueError('Electric search '+key+' is outside its supported range')
    if values['maximum_c3']<values['minimum_c3']:raise ValueError('Maximum C3 must be at least minimum C3')
    from arrival_plane_objective import normalize_target
    values['arrival_plane_objective']=normalize_target(raw.get('arrival_plane_objective'))
    if values['objective'] not in ('fuel','c3','time','vinf','inclination'):raise ValueError('Unknown electric ranking objective')
    if values['objective']=='inclination' and target not in BODIES:raise ValueError('Inclination refinement needs a supported target equator')
    if any(f not in FAMILIES for f in values['families']):raise ValueError('Unknown electric route family')
    return values

def arrival_speed_limit(search):
    """Constrain braking during the solve, rather than merely warn afterwards."""
    cap=search['max_arrival_vinf_kms']
    if search.get('arrival_goal')=='capture':
        _,mu,radius,_=electric_parameters(search['target'])
        if mu<=0 or radius<=0:raise ValueError('Orbit-capable arrival requires a measured target GM and radius')
        circular=math.sqrt(mu/(radius+search['arrival_altitude_km']))
        square=(search['max_capture_dv_kms']+circular)**2-2*circular*circular
        if square<=1e-8:raise ValueError('Capture budget is below the near-parabolic circularization burn at this altitude; raise the budget or altitude')
        cap=min(cap,math.sqrt(square))
    return cap

def local_seeds(target):
    result=[]
    indexes=sorted((DATA_ROOT/'runs').glob('*/electric/*/candidates.json'),key=lambda p:p.stat().st_mtime,reverse=True)
    for index in indexes[:40]:
        try:
            for row in json.loads(index.read_text(encoding='utf-8')):
                if row.get('target')!=target or not re.fullmatch(r'[a-f0-9]{12}',str(row.get('id',''))):continue
                folder=index.parent/'candidates'/row['id'];report=json.loads((folder/'electric_report.json').read_text());plan=json.loads((folder/'plan.json').read_text());options=json.loads((folder/'options.json').read_text())
                if not report.get('feasible'):continue
                warm=dict(nodes=plan['nodes'],warm_controls=[json.loads((folder/f'leg_{i+1:02d}_controls.json').read_text()) for i in range(len(plan['nodes'])-1)])
                result.append(dict(id='local_'+row['id'],name='Local connected '+plan['sequence'],sequence=plan['sequence'],events=[dict(body=n['body'],jd_tdb=n['periapsis_jd_tdb']) for n in plan['nodes']],warm_plan=warm,vehicle_preset=options['vehicle_preset'],source_vehicle=options['vehicle'],cutoff_jd_tdb=options.get('cutoff_jd_tdb'),thrust_windows_fraction=options.get('thrust_windows_fraction')))
                if len(result)>=40:return result
        except (OSError,ValueError,KeyError,TypeError):continue
    return result

def seed_distance(seed,search,options=None):
    """Choose useful initial guesses, without inheriting their feasible status."""
    nodes=seed.get('warm_plan',{}).get('nodes',[]);source_c3=float(nodes[0]['vinf_kms'])**2 if nodes else float(seed.get('launch_c3_km2_s2',search['minimum_c3']))
    requested=float(np.clip(source_c3,search['minimum_c3'],search['maximum_c3']))
    score=abs(math.sqrt(source_c3)-math.sqrt(requested))
    epoch=seed['events'][0]['jd_tdb'];nearest=float(np.clip(epoch,search['start_jd_tdb'],search['end_jd_tdb']))
    score+=.03*abs(epoch-nearest)/YEAR+.2*bool(seed.get('retarget_to'))
    if options:
        source=ElectricVehicle(**seed.get('source_vehicle',vehicle_presets()[seed['vehicle_preset']]['vehicle']))
        target=ElectricVehicle(**options['vehicle'])
        a=float(thrust_capacity(1.,0.,source.vector()))/source.initial_mass_kg
        b=float(thrust_capacity(1.,0.,target.vector()))/target.initial_mass_kg
        score+=.3*abs(math.log(max(a,1e-12)/max(b,1e-12)))+.15*abs(math.log(source.isp_s/target.isp_s))
    return score


def seed_pool(search,options=None):
    if search.get('local_seed'):
        seed=copy.deepcopy(search['local_seed'])
        if not isinstance(seed,dict) or not seed.get('warm_plan') or seed['events'][-1]['body']!=search['target']:raise ValueError('Invalid selected electric starting seed')
        return [seed]
    connected=[copy.deepcopy(p) for p in study_presets() if p.get('warm_plan')]+local_seeds(search['target'])
    result=[p for p in connected if p['events'][-1]['body']==search['target']]
    from electric_nep_seeds import seeds as nuclear_seeds
    result+=nuclear_seeds(search,options)
    # Shared Earth-return families can initialize other destinations as well.
    # These retargeted templates acquire no inherited feasible status.
    if search['target_object']:
        from electric_repository_seeds import repository_seeds
        result=repository_seeds(search,options)+result
        # Generic direct candidates complement repository giant-assist routes.
        direct=next((copy.deepcopy(p) for p in connected if route_family([e['body'] for e in p['events']])=='direct' and p['events'][-1]['body']=='Mars'),None)
        if direct:
            direct.update(id=direct['id']+'_object',retarget_to=search['target']);direct['events'][-1]['body']=search['target'];result.append(direct)
    if search['target']!='Earth':
        for family,key in [('EEX','earth_sep_jupiter_2038'),('EEEX','uop_sep_2035'),('EEJX','earth_earth_jupiter_saturn')]:
            if any(route_family([e['body'] for e in p['events']])==family for p in result):continue
            if family=='EEJX' and search['target'] not in ('Saturn','Uranus','Neptune') and not search['target_object']:continue
            p=next((copy.deepcopy(p) for p in connected if p['id']==key),None)
            if p is None:continue
            p.update(id=key+'_to_'+search['target'].lower(),retarget_to=search['target'])
            p['events'][-1]['body']=search['target'];result.append(p)
    if search['families']:result=[p for p in result if route_family([e['body'] for e in p['events']]) in search['families']]
    if search.get('seed_id'):result=[p for p in result if p['id']==search['seed_id']]
    if not result:raise ValueError('No connected starting family matches this selection; select All routes or another seed')
    return sorted(result,key=lambda p:(0 if p.get('repository_priority') else 1,seed_distance(p,search,options),len(p['events']),p['id']))


def resolve_search_options(search,raw=None):
    """Resolve explicit mass/C3 inputs into a documented physical vehicle.

    Auto sizing assumes proportionately sized thrust/power hardware. Fixed mode
    leaves that hardware unchanged. Neither gives an edited spacecraft a pass.
    """
    raw=copy.deepcopy(raw or {})
    if search.get('target_object'):raw['target_object']=search['target_object']
    if search.get('wet_mass_kg') is None:return normalize_options(raw)
    key=raw.get('vehicle_preset') or search['reference_vehicle']
    if key=='automatic':key=REFERENCE_VEHICLES.get(search['target'],'flagship')
    if key not in vehicle_presets():raise ValueError('Unknown electric reference vehicle')
    mass=search['wet_mass_kg'];reference=vehicle_presets()[key]['vehicle']
    custom=raw.get('vehicle',{})
    if 'initial_mass_kg' in custom and not math.isclose(float(custom['initial_mass_kg']),mass,rel_tol=1e-10):
        raise ValueError('Search wet mass and spacecraft wet mass disagree')
    vehicle=scale_vehicle(key,mass) if search['spacecraft_mode']=='scaled_reference' else dict(reference)
    vehicle.update(custom);vehicle['initial_mass_kg']=mass
    if search['xenon_mass_kg'] is not None:vehicle['minimum_mass_kg']=mass-search['xenon_mass_kg']
    elif 'minimum_mass_kg' not in custom:vehicle['minimum_mass_kg']=mass*reference['minimum_mass_kg']/reference['initial_mass_kg']
    resolved=normalize_options(dict(raw,vehicle_preset=key,vehicle=vehicle))
    resolved['design_assumptions']=dict(spacecraft_mode=search['spacecraft_mode'],reference_vehicle=key,
        wet_mass_kg=mass,xenon_allowance_kg=mass-resolved['vehicle']['minimum_mass_kg'],
        note='Mass, thrust and power are sized together from a reference; engineering mass closure is not modeled.' if search['spacecraft_mode']=='scaled_reference' else 'Entered engine and power hardware are held fixed; the trajectory is re-solved for this mass.')
    return resolved

def make_trials(search,seeds):
    if search.get('refinement_source') and search.get('local_seed'):
        seed=seeds[0];epoch=seed['events'][0]['jd_tdb'];days=search['refinement_source']['date_variation_days']
        launches=[epoch]+[float(np.clip(epoch+delta,search['start_jd_tdb'],search['end_jd_tdb'])) for delta in (-days/10,days/10,-days/2,days/2)]
        return [(dict(seed,trial_c3_bounds=[search['minimum_c3'],search['maximum_c3']],trial_energy_band='selected candidate neighborhood'),t) for t in dict.fromkeys(launches)][:search['max_attempts']]
    start=search['start_jd_tdb'];end=search['end_jd_tdb'];step=search['launch_step_days'];queues=[]
    for seed in seeds:
        epoch=seed['events'][0]['jd_tdb'];dates=list(np.arange(start,end+1e-8,step));dates.append(end)
        for year in range(math.ceil((start-epoch)/YEAR),math.floor((end-epoch)/YEAR)+1):dates.append(epoch+year*YEAR)
        if start<=epoch<=end:dates.append(epoch)
        dates=sorted(set(float(t) for t in dates),key=lambda t:(abs(((t-epoch+YEAR/2)%YEAR)-YEAR/2),t))
        kept=[]
        for t in dates:
            if not kept or min(abs(t-d) for d in kept)>=min(step/3,10.):kept.append(t)
        dates=kept
        queues.append([(seed,t) for t in dates])
    # Reserve the first round for distinct launch years and route families.
    # Many near-identical local histories must not consume the entire attempt
    # budget in the first year of a multi-year query.
    buckets={};families=[]
    for rank,queue in enumerate(queues):
        for seed,t in queue:
            bodies=[e.get('body') for e in seed['events']]
            family=route_family(bodies) if all(bodies) else seed.get('sequence','unspecified')
            if family not in families:families.append(family)
            year=int(calendar(t)[:4]);epoch=seed['events'][0]['jd_tdb']
            phase=abs(((t-epoch+YEAR/2)%YEAR)-YEAR/2)
            priority=(-1000000 if seed.get('repository_priority') else round(phase/10),round(abs(t-epoch)/YEAR,3),rank,t)
            buckets.setdefault((family,year),[]).append((priority,seed,t))
    for entries in buckets.values():entries.sort(key=lambda item:item[0])
    # Round-robin families even when the attempt budget cannot cover every
    # family/year pair. Spread the available years across the whole window.
    limit=search['max_attempts'];year_orders={};cursors={}
    for i,family in enumerate(families):
        years=sorted(year for f,year in buckets if f==family)
        quota=max(1,limit//len(families)+(i<limit%len(families)))
        picked=list(dict.fromkeys(years[int(round(k))] for k in np.linspace(0,len(years)-1,min(quota,len(years)))))
        year_orders[family]=picked+[year for year in years if year not in picked]
        cursors[family]=0
    trials=[]
    while any(buckets.values()) and len(trials)<limit:
        for family in families:
            order=year_orders[family];cursor=cursors[family]
            available=[order[(cursor+k)%len(order)] for k in range(len(order)) if buckets.get((family,order[(cursor+k)%len(order)]))]
            if not available:continue
            year=available[0];queue=buckets[(family,year)]
            # A feasibility solve tends to stay near a known seed's C3. Reserve
            # alternating attempts for the lower quarter of the requested range
            # instead of repeatedly reconnecting high-C3 histories. Other slots
            # retain the full range. A fixed-C3 request stays fixed.
            low=search['minimum_c3'];high=search['maximum_c3']
            explore_low=limit>=2*len(families) and high-low>=2 and cursor%2==0
            if explore_low:
                high=low+.25*(high-low)
                def energy_priority(item):
                    priority,seed,_=item
                    nodes=seed.get('warm_plan',{}).get('nodes',[])
                    c3=float(nodes[0]['vinf_kms'])**2 if nodes else low
                    return (priority[0],abs(math.sqrt(c3)-math.sqrt(float(np.clip(c3,low,high)))),priority[1],c3,priority[2:])
                index=min(range(len(queue)),key=lambda j:energy_priority(queue[j]))
            else:index=0
            _,seed,t=queue.pop(index)
            seed=dict(seed,trial_c3_bounds=[low,high],trial_energy_band='lower quarter' if explore_low else 'full range')
            trials.append((seed,t));cursors[family]+=1
            if len(trials)>=limit:break
    if search.get('target_object'):trials.sort(key=lambda pair:0 if pair[0].get('repository_priority') else 1)
    return trials


def trial_search(search,seed):
    """Intersect internal exploration bands with the user's hard C3 limits."""
    low,high=seed.get('trial_c3_bounds',[search['minimum_c3'],search['maximum_c3']])
    low=max(float(low),search['minimum_c3']);high=min(float(high),search['maximum_c3'])
    if low>high:raise ValueError('Trial C3 range does not intersect the requested bounds')
    return dict(search,minimum_c3=low,maximum_c3=high)



def orbital_frame(state):
    r=np.asarray(state[:3]);v=np.asarray(state[3:]);radial=r/np.linalg.norm(r);normal=np.cross(r,v);normal/=np.linalg.norm(normal)
    return np.column_stack([radial,np.cross(normal,radial),normal])

def reference_planet_state(node):
    """Recover the saved planet frame without downloading old seed epochs."""
    mu=BODIES[node['body']][1];tau=(node['exit_jd_tdb']-node['periapsis_jd_tdb'])*DAY
    planet=np.array(node['exit_state_km_kms'])-hyperbolic_state(mu,np.array(node['peri_r_km']),np.array(node['peri_v_kms']),tau)
    r,v=kepler(planet[:3],planet[3:],-tau)
    return np.r_[r,v]

def seed_frame(node,ep):
    try:return orbital_frame(ep.state(node['body'],node['periapsis_jd_tdb']))
    except ValueError:return orbital_frame(reference_planet_state(node))

def transport_seed(seed,launch,ep,options):
    old=seed['warm_plan']['nodes'];shift=launch-old[0]['periapsis_jd_tdb'];dates=[n['periapsis_jd_tdb']+shift for n in old]
    if seed.get('initial_dates_jd') is not None:
        trial=np.asarray(seed['initial_dates_jd'],float)
        if trial.shape!=(len(old),) or not np.isfinite(trial).all() or np.any(np.diff(trial)<=0):raise ValueError('Invalid retimed seed dates')
        dates=trial.tolist()
    if seed.get('retarget_to'):
        target=seed['retarget_to'];days={'Mercury':350.,'Venus':300.,'Mars':500.,'Jupiter':1100.,'Saturn':2100.,'Uranus':3600.,'Neptune':5800.}.get(target,3000.)
        if target not in BODIES:
            radius=np.linalg.norm(ep.state(target,dates[-2]+days)[:3]);r0=np.linalg.norm(ep.state(old[-2]['body'],dates[-2])[:3]);days=float(np.clip(.5*math.pi*math.sqrt(((radius+r0)/2)**3/MU_SUN)/DAY,200.,8000.))
        if old[-2]['body']=='Jupiter':days={'Saturn':1000.,'Uranus':3000.,'Neptune':5000.}.get(target,days)
        dates[-1]=dates[-2]+days
    nodes=[]
    exact=abs(shift)<1e-10 and not seed.get('retarget_to') and not seed.get('initial_dates_jd')
    for i,(n,date) in enumerate(zip(old,dates)):
        if exact and (i<len(old)-1 or abs(n['altitude_km']-options.get('arrival_altitude_km',n['altitude_km']))<1e-8):
            nodes.append(copy.deepcopy(n));continue
        if i==len(old)-1 and seed.get('retarget_to'):
            body=seed['retarget_to'];left=ep.state(old[-2]['body'],dates[-2]);right=ep.state(body,date)
            _,arrival=lambert(left[:3],right[:3],date-dates[-2],(0,True))
            nodes.append(node_from_asymptotes(body,date,arrival-right[3:],None,ep,options.get('arrival_altitude_km',1000.),'arrival'))
        else:
            rotation=orbital_frame(ep.state(n['body'],date))@seed_frame(n,ep).T
            if i==len(old)-1 and abs(n['altitude_km']-options.get('arrival_altitude_km',n['altitude_km']))>1e-8:
                nodes.append(node_from_asymptotes(n['body'],date,rotation@np.array(n['incoming_vinf_kms']),None,ep,options['arrival_altitude_km'],'arrival'))
            else:nodes.append(node_from_peri(n['body'],date,rotation@np.array(n['peri_r_km']),rotation@np.array(n['peri_v_kms']),ep,n['kind']))
    return dict(name=seed['name']+' — launch-window variant',sequence=seed['sequence'] if not seed.get('retarget_to') else ''.join('Me' if n['body']=='Mercury' else n['body'][0] if n['body'] in BODIES else 'X' for n in nodes),nodes=nodes,
        source_seed_id=seed['id'],target_object=options.get('target_object'),repository_source_id=seed.get('repository_record',{}).get('id'),source_note='Transported and re-solved finite-thrust seed; independent replay required. No correction impulse is permitted.')

def fit_trial(seed,launch,ep,options,search,progress=lambda **kw:None):
    search=trial_search(search,seed)
    if seed.get('repository_record'):
        from electric_repository_seeds import materialize
        seed=materialize(seed,ep,options,search)
    elif seed.get('initialization')=='nep_dates':
        from electric_nep_seeds import materialize
        seed=materialize(seed,launch,ep,options,search)
    options=dict(options,arrival_altitude_km=search.get('arrival_altitude_km',1000.))
    from electric_backend import BackendJacobian
    import threading
    evaluation_lock=threading.RLock()
    plan=transport_seed(seed,launch,ep,options);reference=plan['nodes'];old=seed['warm_plan']['nodes'];leg_count=len(reference)-1
    vehicle=ElectricVehicle(**options['vehicle']);source_vehicle=ElectricVehicle(**seed.get('source_vehicle',vehicle_presets()[seed['vehicle_preset']]['vehicle']))
    z,lower,upper,slices=encode_nodes(reference,ep);node_count=len(z)
    upper[slices[-1].start]=min(upper[slices[-1].start],arrival_speed_limit(search))
    for i,n in enumerate(reference[1:-1],1):
        floor=min(n['altitude_km'],BODIES[n['body']][3]);lower[slices[i].start+3]=math.log(max(1,floor))
    initial_durations=np.diff([n['periapsis_jd_tdb'] for n in reference]);duration_low=[];duration_high=[]
    for i,days in enumerate(initial_durations):
        returning=reference[i]['body']==reference[i+1]['body']=='Earth';spread=min(90.,days*.12) if returning else days*.45
        duration_low.append(max(45.,days-spread));duration_high.append(days+spread)
    maximum_days=search['max_flight_years']*YEAR
    if sum(duration_low)>=maximum_days:raise ValueError('This seed family needs more flight time; increase maximum flight years or choose another family')
    if search.get('date_windows_jd') is not None:
        from electric_neighborhood import duration_bounds
        duration_low,duration_high=duration_bounds(initial_durations,search)
    if sum(duration_high)>maximum_days and not search.get('refinement_source'):
        factor=(maximum_days-sum(duration_low))/(sum(duration_high)-sum(duration_low))
        duration_high=(np.array(duration_low)+factor*(np.array(duration_high)-duration_low)).tolist()
    half=min(search['launch_step_days']/2,60.)
    launch_low=max(search['start_jd_tdb'],launch-half);launch_high=min(search['end_jd_tdb'],launch+half)
    # A nonzero numerical interval supports a genuinely fixed launch date too.
    fixed_launch=launch_low==launch_high
    tlo=(launch_low-launch)/YEAR;thi=(launch_high-launch)/YEAR
    if fixed_launch:tlo=-1e-10;thi=1e-10
    min_speed=math.sqrt(search['minimum_c3']);max_speed=math.sqrt(search['maximum_c3'])
    fixed_c3=min_speed==max_speed
    if fixed_c3:min_speed-=1e-10;max_speed+=1e-10
    terms=search.get('steering_terms',6);control_count=3*terms*leg_count
    x=np.r_[z,math.sqrt(np.clip(reference[0]['vinf_kms']**2,search['minimum_c3'],search['maximum_c3'])),0.,initial_durations/YEAR,np.zeros(control_count)]
    lo=np.r_[lower,min_speed,tlo,np.array(duration_low)/YEAR,np.full(control_count,-.8)]
    hi=np.r_[upper,max_speed,thi,np.array(duration_high)/YEAR,np.full(control_count,.8)]
    x=np.minimum(np.maximum(x,lo+1e-12),hi-1e-12)
    old_frames=[seed_frame(n,ep) for n in old[:-1]]
    source_capacity=float(thrust_capacity(1.,0.,source_vehicle.vector()));new_capacity=float(thrust_capacity(1.,0.,vehicle.vector()))
    command_scale=vehicle.initial_mass_kg/source_vehicle.initial_mass_kg*source_capacity/max(1e-9,new_capacity)
    schedule=options.get('thrust_windows_fraction')
    if schedule is None and vehicle.constant_power_w==0:schedule=seed.get('thrust_windows_fraction')
    if schedule is not None and len(schedule)!=leg_count:raise ValueError('Thrust windows need one entry per cruise leg')
    # A nuclear stage does not inherit the source SEP stage's solar-distance
    # shutdown. An explicitly entered cutoff still applies to either model.
    cutoff=options.get('cutoff_jd_tdb')
    if cutoff is None and vehicle.constant_power_w==0:cutoff=seed.get('cutoff_jd_tdb')
    relative_cutoff=None if cutoff is None else cutoff-old[0]['periapsis_jd_tdb']
    evaluations=0;last_notice=0.;best=[float('inf'),x.copy()]
    def unpack(values):
        c3=values[node_count]**2;epoch=launch if fixed_launch else launch+values[node_count+1]*YEAR
        dates=np.r_[epoch,epoch+np.cumsum(values[node_count+2:node_count+2+leg_count])*YEAR]
        if search.get('date_windows_jd') is not None:
            windows=np.asarray(search['date_windows_jd'],float)
            if windows.shape!=(len(dates),2) or not np.isfinite(windows).all() or np.any(windows[:,1]<windows[:,0]):raise ValueError('Invalid electric refinement date windows')
            dates=np.clip(dates,windows[:,0],windows[:,1])
        ref=[dict(n,periapsis_jd_tdb=float(t)) for n,t in zip(reference,dates)];ref[0]['vinf_kms']=math.sqrt(c3)
        nodes=decode_nodes(values[:node_count],ref,slices,ep);controls=[];corrections=values[node_count+2+leg_count:].reshape(leg_count,terms,3)
        for i,(a,b) in enumerate(zip(nodes,nodes[1:])):
            length=b['entry_jd_tdb']-a['exit_jd_tdb'];warm=seed['warm_plan']['warm_controls'][i]
            if length<=.1:raise ValueError('Planetary patches overlap')
            window_options=dict(options,thrust_windows_fraction=schedule,cutoff_jd_tdb=dates[0]+relative_cutoff if relative_cutoff is not None else None)
            windows=allowed_thrust_windows(window_options,a,b,i)
            preserve_switches=bool(search.get('refinement_source'))
            warm_length=warm['edges_days'][-1]
            mapped=np.array(warm['edges_days']) if preserve_switches else np.array(warm['edges_days'])*length/warm_length
            mapped=mapped[(mapped>=0)&(mapped<=length)]
            edges=np.unique(np.r_[0.,length,mapped,np.array(windows).reshape(-1)])
            edges=edges[np.r_[True,np.diff(edges)>1e-8]]
            mid=(edges[:-1]+edges[1:])/2;idx=np.clip(np.searchsorted(warm['edges_days'],mid if preserve_switches else mid/length*warm_length,side='right')-1,0,len(warm['controls'])-1)
            basis=orbital_frame(ep.state(a['body'],a['periapsis_jd_tdb']))@old_frames[i].T
            base=np.array(warm['controls'])[idx]*command_scale
            if preserve_switches:base[mid>warm_length]=0.
            changed=base+np.polynomial.legendre.legvander(2*mid/length-1,terms-1)@corrections[i]
            command=changed@basis.T;command/=np.maximum(1.,np.linalg.norm(command,axis=1))[:,None]
            active=np.array([any(x>=start-1e-8 and y<=end+1e-8 for start,end in windows) for x,y in zip(edges,edges[1:])]);command[~active]=0.
            controls.append(dict(edges_days=edges.tolist(),controls=command.tolist()))
        return nodes,controls,dates[0]+relative_cutoff if relative_cutoff is not None else None
    backend_info={'requested':search.get('compute_backend','cpu'),'selected':'pending'}
    def prepare(values):
        nodes,commands,cutoff=unpack(values)
        jobs=[dict(state=a['exit_state_km_kms'],edges_days=w['edges_days'],controls=w['controls'],age_days=a['exit_jd_tdb']-nodes[0]['periapsis_jd_tdb']) for a,w in zip(nodes,commands)]
        return nodes,jobs
    def assemble(values,nodes,states,radii):
        nonlocal evaluations,last_notice
        mass=vehicle.initial_mass_kg;res=[]
        for b,state,rmin in zip(nodes[1:],states,radii):
            current_mass=max(mass,vehicle.minimum_mass_kg)
            actual=np.r_[state[:3]*AU,state[3:6]*AU/DAY];target=np.array(b['entry_state_km_kms']);mass=float(state[6]*current_mass)
            res.extend((actual[:3]-target[:3])/1e5);res.extend((actual[3:]-target[3:])/.01)
            res.extend([100*max(0,vehicle.minimum_mass_kg-mass)/vehicle.initial_mass_kg,100*max(0,vehicle.minimum_solar_radius_au-rmin)])
        days=nodes[-1]['periapsis_jd_tdb']-nodes[0]['periapsis_jd_tdb'];res.append(10*max(0,days/(search['max_flight_years']*YEAR)-1))
        if search['objective']=='inclination':
            from arrival_plane_objective import node_score
            res.append(node_score(nodes[-1],search.get('arrival_plane_objective'))/30.)
        res.extend(1e-8*values[node_count+2+leg_count:]);res=np.array(res)
        if search.get('refinement_source'):
            for j in range(leg_count):
                res[8*j:8*j+3]*=1000.
                res[8*j+3:8*j+6]*=10.
        score=float(np.linalg.norm(res))
        with evaluation_lock:
            evaluations+=1
            if score<best[0]:best[:]=[score,values.copy()]
            if time.monotonic()-last_notice>2:
                progress(stage='retiming and thrust',evaluations=evaluations,scaled_defect=score,propellant_kg=vehicle.initial_mass_kg-mass,cpu_workers=search.get('cpu_workers',1),backend=dict(backend_info));last_notice=time.monotonic()
        return res
    def residual(values):
        try:
            nodes,jobs=prepare(values);mass=vehicle.initial_mass_kg;states=[];radii=[]
            for job in jobs:
                cur=replace(vehicle,initial_mass_kg=max(mass,vehicle.minimum_mass_kg),array_age_days=job['age_days'])
                state,rmin,_=_propagate(initial_state(job['state'],cur),np.array(job['edges_days']),np.array(job['controls']),cur.vector(),options['step_days'],MU_SUN*DAY**2/AU**3)
                states.append(state);radii.append(rmin);mass=float(state[6]*cur.initial_mass_kg)
            return assemble(values,nodes,states,radii)
        except (ValueError,RuntimeError,OverflowError):return np.full(8*leg_count+1+control_count+int(search['objective']=='inclination'),1e6)
    def residual_batch(points,gpu):
        prepared=[prepare(v) for v in points]
        states,radii=gpu.propagate([p[1] for p in prepared],vehicle.vector(),options['step_days'],MU_SUN*DAY**2/AU**3)
        return np.array([assemble(v,p[0],y,r) for v,p,y,r in zip(points,prepared,states,radii)])
    def backend_notice(**data):
        backend_info.update(data.get('backend',{}));progress(**data)
    initial=residual(x)
    with BackendJacobian(residual,(lo,hi),search.get('cpu_workers',1),backend=search.get('compute_backend','cpu'),batch_fun=residual_batch,notice=backend_notice) as derivative:
        fit=least_squares(residual,x,bounds=(lo,hi),jac=derivative if derivative.workers>1 or derivative.requested!='cpu' else '2-point',x_scale='jac',diff_step=2e-5,max_nfev=search['search_iterations'],ftol=1e-11,xtol=1e-12,gtol=1e-11)
        backend_info.update(derivative.info)
    chosen=fit.x if np.linalg.norm(residual(fit.x))<=best[0] else best[1]
    nodes,commands,cutoff=unpack(chosen);power='NEP' if vehicle.constant_power_w>0 else 'SEP';plan.update(name=f"{nodes[-1]['body']} {power}: C3 {nodes[0]['vinf_kms']**2:.2f}, {vehicle.initial_mass_kg:g} kg",nodes=nodes,warm_controls=commands)
    plan['search_fit']=dict(evaluations=evaluations,optimizer_success=bool(fit.success),message=fit.message,scaled_defect=best[0],launch_window_jd_tdb=[search['start_jd_tdb'],search['end_jd_tdb']],fixed_c3=search['minimum_c3'] if fixed_c3 else None,c3_bounds=[search['minimum_c3'],search['maximum_c3']],energy_band=seed.get('trial_energy_band','full range'),steering_terms=terms,cpu_workers=search.get('cpu_workers',1),compute_backend=dict(backend_info))
    final_options=dict(options,compute_backend=search.get('compute_backend','cpu'),cpu_workers=search.get('cpu_workers',1),method='fixed',thrust_windows_fraction=schedule,cutoff_jd_tdb=cutoff,maxiter=search['polish_iterations'] if search.get('refinement_source') else min(options['maxiter'],search['polish_iterations']))
    return plan,final_options

def candidate_row(identifier,plan,report,search):
    nodes=plan['nodes'];start=nodes[0]['periapsis_jd_tdb'];end=nodes[-1]['periapsis_jd_tdb'];years=(end-start)/365.25;warnings=[]
    if report['arrival_vinf_kms']>search['max_arrival_vinf_kms']:warnings.append('Arrival V-infinity exceeds requested limit')
    capture=capture_estimate(nodes[-1])
    if search.get('arrival_goal')=='capture' and (not capture['available'] or capture['delta_v_kms']>search['max_capture_dv_kms']+1e-8):warnings.append('Circular capture burn exceeds requested budget')
    if years>search['max_flight_years']+1e-6:warnings.append('Flight time exceeds requested limit')
    inclination=None
    if nodes[-1].get('peri_r_km') and nodes[-1]['body'] in BODIES:
        from arrival_plane_objective import node_inclination
        inclination=node_inclination(nodes[-1])
    target=search.get('arrival_plane_objective');target_result=None
    if target:
        from arrival_plane_objective import node_score
        h=np.cross(nodes[-1]['peri_r_km'],nodes[-1]['peri_v_kms']);h=h/np.linalg.norm(h)
        actual=float(np.degrees(np.arccos(np.clip(h@np.asarray(target['pole_vector']),-1,1))))
        target_result=dict(**target,achieved_inclination_deg=actual,inclination_error_deg=node_score(nodes[-1],target),scope='Finite incoming hyperbola; capture burn is separate')
    return dict(capture_estimate=capture,arrival_goal=search.get('arrival_goal','flyby'),power_model=report.get('power_model'),arrival_plane_target_result=target_result,arrival_inclination_deg=inclination,refinement_source=search.get('refinement_source'),id=identifier,sequence=plan['sequence'],target=search['target'],target_object=search.get('target_object'),seed_id=plan['source_seed_id'],status='yellow' if warnings else 'pass',warnings=warnings,
        launch_jd_tdb=start,arrival_jd_tdb=end,launch_calendar_tdb=calendar(start),arrival_calendar_tdb=calendar(end),flight_years=years,
        launch_c3_km2_s2=report['launch_c3_km2_s2'],propellant_kg=report['propellant_kg'],propellant_fraction=report['propellant_kg']/report['initial_mass_kg'],
        initial_mass_kg=report['initial_mass_kg'],integrated_thrust_delta_v_kms=report['integrated_thrust_delta_v_kms'],arrival_vinf_kms=report['arrival_vinf_kms'])

def rank_key(row,objective):
    field={'fuel':'propellant_fraction','c3':'launch_c3_km2_s2','time':'flight_years','vinf':'arrival_vinf_kms','inclination':'arrival_inclination_deg'}[objective]
    if objective=='inclination' and row.get('arrival_plane_target_result'):
        return (row['status']!='pass',row['arrival_plane_target_result']['inclination_error_deg'],row['flight_years'],row['id'])
    return (row['status']!='pass',row[field] if row.get(field) is not None else float('inf'),row['flight_years'],row['id'])

def run_search(search,options,output,cache,progress=lambda **kw:None):
    search=normalize_search(search);options=resolve_search_options(search,options);output=Path(output);output.mkdir(parents=True,exist_ok=True)
    
    if search.get('refinement_source') and search.get('local_seed'):
        from electric_neighborhood import run as run_neighborhood
        return run_neighborhood(search,options,output,cache,progress)
    if search.get('target_object'):
        from electric_repository_seeds import refresh_repository
        refresh_repository(search,lambda message:progress(message=message))
    seeds=seed_pool(search,options);trials=make_trials(search,seeds);rows=[];attempts=[];seen={};continuations=[]
    atomic_json(output/'search.json',search);atomic_json(output/'options.json',options);atomic_json(output/'candidates.json',rows)
    atomic_json(output/'trial_plan.json',[dict(seed_id=s['id'],family=route_family([e['body'] for e in s['events']]),launch_calendar_tdb=calendar(t),launch_jd_tdb=t,c3_bounds=s['trial_c3_bounds'],energy_band=s['trial_energy_band']) for s,t in trials])
    bodies=sorted({e['body'] for seed in seeds for e in seed['events']})
    def preparing(**data):
        status=dict(state='running',batch=True,total_attempts=len(trials),completed_attempts=0,connected_candidates=0,**data)
        atomic_json(output/'status.json',status);progress(**status)
    ep=prepare_ephemerides(cache,bodies,search['start_jd_tdb']-30,max(search['end_jd_tdb']+search['max_flight_years']*YEAR+220,max(e['jd_tdb'] for seed in seeds for e in seed['events'])+180),preparing)
    def update(**data):
        status=dict(state='running',batch=True,total_attempts=len(trials),completed_attempts=len(attempts),connected_candidates=len(rows),**data)
        atomic_json(output/'status.json',status);progress(**status)
    for number,(seed,launch) in enumerate(trials,1):
        related=[p for p in continuations if [e['body'] for e in p['events']]==[e['body'] for e in seed['events']]]
        case_search=trial_search(search,seed)
        selected=min([seed,*related],key=lambda p:seed_distance(p,case_search,options)+.03*abs(p['events'][0]['jd_tdb']-launch)/YEAR)
        seed=dict(selected,trial_c3_bounds=seed['trial_c3_bounds'],trial_energy_band=seed['trial_energy_band'])
        identifier=hashlib.sha256((seed['id']+f'{launch:.10f}'+json.dumps(dict(options=options,search=case_search),sort_keys=True)).encode()).hexdigest()[:12]
        case=output/'candidates'/identifier;case.mkdir(parents=True,exist_ok=True)
        update(message=f'Attempt {number}/{len(trials)}: {seed["events"][-1]["body"]}, launch near {calendar(launch)}',current_attempt=number)
        try:
            plan,case_options=fit_trial(seed,launch,ep,options,search,lambda **data:update(message=f'Attempt {number}/{len(trials)}: {data.get("evaluations",0)} evaluations; {len(rows)} connected',current_attempt=number,fit=data))
            atomic_json(case/'search_fit.json',plan['search_fit'])
            if plan['search_fit']['scaled_defect']>20:
                atomic_json(case/'plan.json',plan);atomic_json(case/'options.json',case_options)
                reason='Retiming did not converge close enough for full-arc polishing; increase search effort or use another starting family'
                atomic_json(case/'status.json',dict(state='finished',feasible=False,message=reason));attempts.append(dict(id=identifier,connected=False,reason=reason));atomic_json(output/'attempts.json',attempts)
                continue
            plan['target_object']=search.get('target_object')
            report=solve_plan(plan,case_options,case,ep,lambda **data:update(message=f'Attempt {number}/{len(trials)} · '+data.get('message','Independent replay'),current_attempt=number))
            in_window=search['start_jd_tdb']-1e-7<=plan['nodes'][0]['periapsis_jd_tdb']<=search['end_jd_tdb']+1e-7
            in_c3=case_search['minimum_c3']-1e-7<=report['launch_c3_km2_s2']<=case_search['maximum_c3']+1e-7
            if report['feasible'] and in_window and in_c3:
                row=candidate_row(identifier,plan,report,search)
                signature=tuple((n['body'],int(math.floor(n['periapsis_jd_tdb']))) for n in plan['nodes'])
                previous=seen.get(signature)
                if previous is None or rank_key(row,search['objective'])<rank_key(previous,search['objective']):
                    if previous is not None:rows.remove(previous)
                    rows.append(row);seen[signature]=row;rows.sort(key=lambda r:rank_key(r,search['objective']));atomic_json(output/'candidates.json',rows)
                continuations.append(dict(id='continuation_'+identifier,name=plan['name'],sequence=plan['sequence'],events=[dict(body=n['body'],jd_tdb=n['periapsis_jd_tdb']) for n in plan['nodes']],vehicle_preset=options['vehicle_preset'],source_vehicle=case_options['vehicle'],cutoff_jd_tdb=case_options.get('cutoff_jd_tdb'),thrust_windows_fraction=case_options.get('thrust_windows_fraction'),warm_plan=dict(nodes=plan['nodes'],warm_controls=[json.loads((case/f'leg_{i+1:02d}_controls.json').read_text()) for i in range(len(plan['nodes'])-1)])))
                attempts.append(dict(id=identifier,connected=True,seed_id=seed['id']))
            else:attempts.append(dict(id=identifier,connected=False,reason=report.get('failure_reasons',[]) or ['Outside hard launch/C3 limits']))
        except Exception as error:
            traceback.print_exc();atomic_json(case/'status.json',dict(state='failed',message=str(error)));attempts.append(dict(id=identifier,connected=False,reason=str(error)))
        atomic_json(output/'attempts.json',attempts)
    status=dict(state='finished',batch=True,feasible=bool(rows),message=f'Electric search finished: {len(rows)} connected candidates from {len(attempts)} attempts.',total_attempts=len(trials),completed_attempts=len(attempts),connected_candidates=len(rows))
    atomic_json(output/'status.json',status);progress(**status)
    return rows

def run_bank(bank,options,output,cache,progress=lambda **kw:None):
    """Build a resumable local bank of independently solved C3/destination cases.

    Put output under runs/NAME/electric to make completed controls available to
    later automatic searches. A mass grid is redundant when hardware is scaled;
    use separate fixed-hardware banks to explore different acceleration levels.
    """
    targets=bank.get('targets',list(BODIES));energies=bank.get('c3_values',[6.25,10,20,30,45])
    if not isinstance(targets,list) or not targets or any(t not in BODIES for t in targets):raise ValueError('Choose supported destination planets for the bank')
    if not isinstance(energies,list) or not energies or len(targets)*len(energies)>500:raise ValueError('Use 1 to 500 target/C3 cases in one bank')
    queries=[normalize_search(dict({k:v for k,v in bank.items() if k not in ('targets','c3_values')},target=t,launch_c3=c,
        wet_mass_kg=bank.get('wet_mass_kg',6000.))) for t in targets for c in energies]
    output=Path(output);output.mkdir(parents=True,exist_ok=True);rows=[]
    for query in queries:
        identifier=hashlib.sha256(json.dumps(dict(search=query,options=options),sort_keys=True).encode()).hexdigest()[:12]
        case=output/identifier
        if (case/'status.json').is_file() and json.loads((case/'status.json').read_text()).get('state')=='finished':
            connected=json.loads((case/'candidates.json').read_text()) if (case/'candidates.json').is_file() else []
        else:
            case.mkdir(exist_ok=True)
            atomic_json(case/'request.json',dict(mode='search',search=query,options=options,label=f"Seed bank: {query['target']} C3={query['launch_c3']:g}, {query['wet_mass_kg']:g} kg"))
            connected=run_search(query,options,case,cache,lambda **data:progress(bank_target=query['target'],bank_c3=query['launch_c3'],**data))
        rows.append(dict(job=identifier,target=query['target'],c3=query['launch_c3'],connected=len(connected)))
        atomic_json(output/'bank_index.json',rows)
    return rows


def main():
    p=argparse.ArgumentParser(description=__doc__);mode=p.add_mutually_exclusive_group(required=True);mode.add_argument('--search',type=Path);mode.add_argument('--bank',type=Path);p.add_argument('--options',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--cache',type=Path,required=True);a=p.parse_args()
    try:
        runner=run_bank if a.bank else run_search
        runner(json.loads((a.bank or a.search).read_text(encoding='utf-8')),json.loads(a.options.read_text(encoding='utf-8')),a.output,a.cache,lambda **kw:print(json.dumps(kw),flush=True))
    except Exception as error:
        atomic_json(a.output/'status.json',dict(state='failed',batch=True,message=str(error)));raise

if __name__=='__main__':main()
