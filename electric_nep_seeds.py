"""Source-dated NEP guesses and braking guesses; none inherit feasibility."""
import copy,json,math
import numpy as np
from scipy.interpolate import CubicHermiteSpline
from app_paths import RESOURCE_ROOT
from ephemeris import AU,DAY,MU_SUN,BODIES
from dynamics import lambert
from low_thrust import ElectricVehicle,thrust_capacity
from electric_propulsion import node_from_asymptotes,unit


def seeds(search,options):
    if not options or options['vehicle'].get('constant_power_w',0)<=0:return []
    result=[]
    if search['target']=='Jupiter':
        data=json.loads((RESOURCE_ROOT/'departure_seeds/nuclear_reference_studies.json').read_text(encoding='utf-8'))
        result.extend(copy.deepcopy(data['search_seeds']))
    # Distant rendezvous must have guesses with powered braking, rather than
    # relying exclusively on a high-speed chemical flyby's final coast.
    if search.get('target_object') or search['target'] in ('Jupiter','Saturn','Uranus','Neptune'):
        target_id=(search.get('target_object') or {}).get('id',BODIES.get(search['target'],('unknown',))[0])
        for years in sorted({8.,12.,16.,20.,float(search['max_flight_years'])}):
            if years>search['max_flight_years']+1e-8:continue
            result.append(dict(id=f"nep_direct_{target_id}_{years:g}y",
                name=f"NEP {search['target']} braking guess · {years:g} years",sequence='EX',
                events=[dict(body='Earth',jd_tdb=search['start_jd_tdb']),dict(body=search['target'],jd_tdb=search['start_jd_tdb']+years*365.25)],
                initialization='nep_dates',launch_c3_km2_s2=float(np.clip(30.,search['minimum_c3'],search['maximum_c3'])),
                vehicle_preset=options['vehicle_preset'],notes='Unvalidated finite-thrust initialization with powered braking. No inherited pass, capture or launch-mass capability.'))
    return result


def materialize(seed,launch,ep,options,search):
    """Create physical finite patches and bounded controls at requested epochs."""
    from electric_search import arrival_speed_limit
    value=copy.deepcopy(seed);shift=launch-value['events'][0]['jd_tdb']
    for event in value['events']:event['jd_tdb']+=shift
    events=value['events'];states=[ep.state(e['body'],e['jd_tdb']) for e in events];legs=[]
    for i,(a,b) in enumerate(zip(states,states[1:])):
        legs.append(lambert(a[:3],b[:3],events[i+1]['jd_tdb']-events[i]['jd_tdb'],(0,True)))
    nodes=[]
    for i,event in enumerate(events):
        body=event['body'];incoming=legs[i-1][1]-states[i][3:] if i else None
        outgoing=legs[i][0]-states[i][3:] if i<len(legs) else None
        if i==0:outgoing=unit(outgoing)*math.sqrt(float(np.clip(seed['launch_c3_km2_s2'],search['minimum_c3'],search['maximum_c3'])))
        if i==len(events)-1:incoming=unit(incoming)*min(.5,arrival_speed_limit(search)*.9)
        altitude=search['arrival_altitude_km'] if i==len(events)-1 else 200. if body in ('Earth','Venus','Mars','Mercury') else 10000.
        nodes.append(node_from_asymptotes(body,event['jd_tdb'],incoming,outgoing,ep,altitude,'departure' if i==0 else 'arrival' if i==len(events)-1 else 'flyby'))
    vehicle=ElectricVehicle(**options['vehicle']);warm=[]
    for a,b in zip(nodes,nodes[1:]):
        length=b['entry_jd_tdb']-a['exit_jd_tdb']
        if length<=0:raise ValueError('NEP starting patches overlap')
        edges=np.linspace(0.,length,max(9,int(math.ceil(length/60.))+1));mid=(edges[:-1]+edges[1:])/2
        start=np.array(a['exit_state_km_kms']);end=np.array(b['entry_state_km_kms'])
        path=CubicHermiteSpline([0.,length*DAY],np.array([start[:3],end[:3]]),np.array([start[3:],end[3:]]))
        controls=[]
        for t in mid:
            r=path(t*DAY);rnorm=np.linalg.norm(r);acc=path(t*DAY,2)+MU_SUN*r/rnorm**3
            capacity=thrust_capacity(rnorm/AU,t,vehicle.vector())
            command=acc*1000*vehicle.initial_mass_kg/max(1e-9,capacity)
            command/=max(1.,np.linalg.norm(command)/.85);controls.append(command.tolist())
        warm.append(dict(edges_days=edges.tolist(),controls=controls))
    value.update(warm_plan=dict(nodes=nodes,warm_controls=warm),source_vehicle=options['vehicle'],vehicle_preset=options['vehicle_preset'])
    return value
