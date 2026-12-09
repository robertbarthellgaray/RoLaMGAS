"""A neighborhood search starts from the selected validated thrust controls."""
from pathlib import Path
import copy,hashlib,json,math
import numpy as np


def request(candidate,config,runs,days=30.,objective='inclination',inclination_target=None):
    from electric_bridge import source_folder
    from arrival_plane_objective import node_inclination
    days=float(days)
    if not math.isfinite(days) or not 0<days<=365.25:raise ValueError('Use a date variation between zero and 365.25 days')
    objective={'arrival':'vinf','dsm':'fuel','balanced':'fuel'}.get(objective,objective)
    if objective not in ('fuel','c3','time','vinf','inclination'):raise ValueError('Unsupported electric refinement objective')
    case=source_folder(candidate,runs);read=lambda name:json.loads((case/name).read_text(encoding='utf-8'))
    report=read('electric_report.json');plan=read('plan.json');options=read('options.json')
    if not report.get('feasible'):raise ValueError('Refine a fully connected electric candidate')
    source=candidate['electric_source']
    for name,key in [('plan.json','plan_sha256'),('trajectory.xyzv','trajectory_sha256')]:
        if source.get(key) and hashlib.sha256((case/name).read_bytes()).hexdigest()!=source[key]:raise ValueError('Saved electric source changed: '+name)
    controls=[]
    for i in range(len(plan['nodes'])-1):
        name=f'leg_{i+1:02d}_controls.json';expected=source.get('controls_sha256',{}).get(name)
        if expected and hashlib.sha256((case/name).read_bytes()).hexdigest()!=expected:raise ValueError('Saved electric controls changed')
        controls.append(read(name))
    dates=np.array([n['periapsis_jd_tdb'] for n in plan['nodes']]);windows=[]
    for i,t in enumerate(dates):
        gaps=np.diff(dates[max(0,i-1):min(len(dates),i+2)]);half=min(days,*list(.45*gaps));windows.append([float(t-half),float(t+half)])
    seed=dict(id='selected_'+candidate['id'],name='Refine '+plan['name'],sequence=plan['sequence'],vehicle_preset=options['vehicle_preset'],
        source_vehicle=copy.deepcopy(options['vehicle']),events=[dict(body=n['body'],jd_tdb=n['periapsis_jd_tdb']) for n in plan['nodes']],
        warm_plan=dict(nodes=copy.deepcopy(plan['nodes']),warm_controls=controls),cutoff_jd_tdb=options.get('cutoff_jd_tdb'),thrust_windows_fraction=options.get('thrust_windows_fraction'))
    original=config.get('electric_search') or {};c3=report['launch_c3_km2_s2']
    search=dict(target=plan['nodes'][-1]['body'],target_object=options.get('target_object'),start_jd_tdb=windows[0][0],end_jd_tdb=windows[0][1],
        minimum_c3=original.get('minimum_c3',max(0.,c3*.8)),maximum_c3=original.get('maximum_c3',min(250.,c3*1.2+1)),
        max_flight_years=original.get('max_flight_years',(dates[-1]-dates[0]+2*days)/365.25+.01),max_arrival_vinf_kms=original.get('max_arrival_vinf_kms',max(1.,report['arrival_vinf_kms']*1.2)),
        compute_backend=options.get('compute_backend','auto'),cpu_workers=options.get('cpu_workers',1),launch_step_days=max(1.,days),max_attempts=5,
        search_iterations=80,polish_iterations=40,objective=objective,seed_id=seed['id'],families=[],local_seed=seed,date_windows_jd=windows,
        refinement_source=dict(candidate_id=candidate['id'],run=source['run'],date_variation_days=days,arrival_inclination_deg=node_inclination(plan['nodes'][-1]) if plan['nodes'][-1]['body'] in ('Mercury','Venus','Earth','Mars','Jupiter','Saturn','Uranus','Neptune') else None))
    from arrival_plane_objective import normalize_target
    search['arrival_plane_objective']=normalize_target(inclination_target)
    search['arrival_altitude_km']=float(plan['nodes'][-1].get('altitude_km',candidate.get('arrival_altitude_km',1000.)))
    # Reserve trials for retiming arrival as well as B-plane rotations.
    if objective=='inclination':search['max_attempts']=5
    options=dict(options,maxiter=max(40,int(options.get('maxiter',1))))
    return options,search
