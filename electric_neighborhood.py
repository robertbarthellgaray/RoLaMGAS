"""Preserve a validated electric baseline before exploring physical neighbors."""
from pathlib import Path
import copy,hashlib,json,math,traceback
import numpy as np
from ephemeris import atomic_json,calendar
from electric_propulsion import prepare_ephemerides,solve_plan,node_from_peri,unit
from arrival_plane_objective import node_inclination,regular_pole


def initial_plan(seed,search):
    warm=copy.deepcopy(seed['warm_plan'])
    return dict(name='Original baseline · '+seed['name'],sequence=seed['sequence'],
        nodes=warm['nodes'],warm_controls=warm['warm_controls'],source_seed_id=seed['id'],
        target_object=search.get('target_object'),refinement_baseline=True,
        source_note='Unchanged selected nodes and thrust-switch times; independently replayed before retaining the baseline.')


def plane_variants(plan,ep,target=None):
    """Rotate only the terminal B-plane; hold incoming V∞, dates and launch fixed."""
    n=plan['nodes'][-1];date=n['periapsis_jd_tdb'];axis=unit(n['incoming_vinf_kms'])
    pole=unit(target['pole_vector']) if target else regular_pole(n['body'],date);h=unit(np.cross(n['peri_r_km'],n['peri_v_kms']))
    if target:
        from arrival_geometry import target_plane_axis,inclination_bounds
        low,high=inclination_bounds(axis,pole)
        wanted=target_plane_axis(axis,pole,h,float(np.clip(target['angle_deg'],low,high)))
    else:wanted=pole-float(pole@axis)*axis
    if np.linalg.norm(wanted)<1e-10:return []
    wanted=unit(wanted);angle=math.atan2(float(axis@np.cross(h,wanted)),float(h@wanted))
    if abs(angle)<1e-7:return []
    def rotate(v,a):
        v=np.asarray(v,float)
        return v*math.cos(a)+np.cross(axis,v)*math.sin(a)+axis*float(axis@v)*(1-math.cos(a))
    result=[]
    for fraction in (1.,.5,.25):
        changed=copy.deepcopy(plan);changed['refinement_baseline']=False
        changed['nodes'][-1]=node_from_peri(n['body'],date,rotate(n['peri_r_km'],fraction*angle),rotate(n['peri_v_kms'],fraction*angle),ep,n['kind'])
        changed['name']=f"Arrival inclination {node_inclination(changed['nodes'][-1]):.3f}° · {plan['sequence']}"
        changed['refinement_step']=dict(kind='arrival_b_plane',fraction=fraction,angle_deg=math.degrees(fraction*angle),dates_held_fixed=True,launch_held_fixed=True)
        result.append(changed)
    return result


def duration_bounds(durations,search):
    """Independent date-window bounds must contain the original feasible point."""
    windows=np.asarray(search['date_windows_jd'],float)
    low=np.maximum(.1,windows[1:,0]-windows[:-1,1]);high=windows[1:,1]-windows[:-1,0]
    if len(durations)!=len(low) or np.any(high<=low):raise ValueError('Refinement encounter windows overlap or have invalid durations')
    if np.any(np.asarray(durations)<low-1e-8) or np.any(np.asarray(durations)>high+1e-8):raise ValueError('Selected baseline lies outside refinement date windows')
    return low.tolist(),high.tolist()


def run(search,options,output,cache,progress=lambda **kw:None):
    from electric_search import seed_pool,candidate_row,rank_key,fit_trial,YEAR
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    seed=seed_pool(search,options)[0];base=initial_plan(seed,search)
    options=dict(options,maxiter=max(40,int(search['polish_iterations'])),compute_backend=search['compute_backend'])
    rows=[];attempts=[];limit=search['max_attempts'];total=limit+1
    atomic_json(output/'search.json',search);atomic_json(output/'options.json',options);atomic_json(output/'candidates.json',rows)
    def update(**data):
        status=dict(state='running',batch=True,total_attempts=total,completed_attempts=len(attempts),connected_candidates=len(rows),**data)
        atomic_json(output/'status.json',status);progress(**status)
    update(message='Replaying the unchanged selected trajectory before searching nearby variants...',current_attempt=1)
    dates=[n['periapsis_jd_tdb'] for n in base['nodes']];windows=np.asarray(search['date_windows_jd'])
    bodies=[n['body'] for n in base['nodes']]
    ep=prepare_ephemerides(cache,bodies,float(windows[0,0]-30),float(windows[-1,1]+180),lambda **d:update(**d))
    from arrival_plane_objective import node_score
    target=search.get('arrival_plane_objective')
    baseline_i=node_score(base['nodes'][-1],target) if search['objective']=='inclination' else None
    def solve(plan,number,case_options,baseline=False):
        identifier=hashlib.sha256(json.dumps(dict(nodes=plan['nodes'],controls=plan['warm_controls'],baseline=baseline,options=case_options),sort_keys=True).encode()).hexdigest()[:12]
        case=output/'candidates'/identifier;case.mkdir(parents=True,exist_ok=True)
        update(message=('Replaying original baseline' if baseline else f'Refinement {number}/{limit}: '+plan['name']),current_attempt=number+1)
        try:
            report=solve_plan(plan,case_options,case,ep,lambda **d:update(message=('Original baseline' if baseline else f'Refinement {number}/{limit}')+' · '+d.get('message','Independent replay'),current_attempt=number+1,fit=d))
            inside=search['minimum_c3']-1e-7<=report['launch_c3_km2_s2']<=search['maximum_c3']+1e-7
            if not report['feasible']:
                attempts.append(dict(id=identifier,baseline=baseline,connected=False,reason=report.get('failure_reasons',[])));return None
            row=candidate_row(identifier,plan,report,search);row.update(refinement_baseline=baseline)
            improvement=baseline_i-node_score(plan['nodes'][-1],target) if baseline_i is not None else None
            row['inclination_improvement_deg']=improvement
            if baseline and not inside:
                row['status']='yellow';row['reference_only']=True;row['warnings'].append('Original baseline is outside the current C3 limits; retained as a reference')
            elif not inside:
                attempts.append(dict(id=identifier,connected=False,reason='Outside hard launch C3 limits'));return None
            if not baseline and baseline_i is not None and improvement<1e-4:
                attempts.append(dict(id=identifier,connected=True,retained=False,reason='Connected but no improvement toward the requested arrival plane'));return None
            rows.append(row);rows.sort(key=lambda r:rank_key(r,search['objective']));atomic_json(output/'candidates.json',rows)
            attempts.append(dict(id=identifier,baseline=baseline,connected=True,retained=True,arrival_inclination_deg=row.get('arrival_inclination_deg')))
            return row
        except Exception as exc:
            traceback.print_exc();atomic_json(case/'status.json',dict(state='failed',message=str(exc)))
            attempts.append(dict(id=identifier,baseline=baseline,connected=False,reason=str(exc)));return None
        finally:atomic_json(output/'attempts.json',attempts)
    baseline=solve(base,0,dict(options,maxiter=1),True)
    if baseline is None:raise ValueError('The selected baseline did not pass independent replay; inspect its diagnostics. The original source is unchanged.')
    update(message='Original baseline retained. Exploring nearby trajectories...',current_attempt=2)
    variants=plane_variants(base,ep,target)[:max(1,min(2,limit-1))] if search['objective']=='inclination' and limit>1 else []
    atomic_json(output/'trial_plan.json',[dict(kind='unchanged_baseline',launch_jd_tdb=dates[0])]+[dict(v['refinement_step'],name=v['name']) for v in variants[:limit]])
    number=0
    for number,plan in enumerate(variants[:limit],1):solve(plan,number,options)
    # Date searches begin near the actual selected epoch, with the full C3
    # range. Preserve both the baseline and already connected plane variants.
    for i in range(limit-number):
        attempt=number+i+1
        shift=(1 if i%2==0 else -1)*min(search['refinement_source']['date_variation_days'],(3. if i<2 else search['refinement_source']['date_variation_days']))
        launch=dates[0] if search['objective']=='inclination' else float(np.clip(dates[0]+shift,search['start_jd_tdb'],search['end_jd_tdb']))
        trial_seed=dict(seed,trial_c3_bounds=[search['minimum_c3'],search['maximum_c3']],trial_energy_band='selected candidate neighborhood')
        if search['objective']=='inclination':
            retimed=list(dates);retimed[-1]=float(np.clip(dates[-1]+shift,windows[-1,0],windows[-1,1]));trial_seed['initial_dates_jd']=retimed
            update(message=f'Refinement {attempt}/{limit}: varying arrival near {calendar(retimed[-1])}; encounter dates may optimize within their windows',current_attempt=attempt+1)
        else:update(message=f'Refinement {attempt}/{limit}: small date variation near {calendar(launch)}',current_attempt=attempt+1)
        try:
            plan,polish=fit_trial(trial_seed,launch,ep,options,search,lambda **d:update(message=f'Refinement {attempt}/{limit}: retiming and thrust',current_attempt=attempt+1,fit=d))
            solve(plan,attempt,polish)
        except Exception as exc:
            traceback.print_exc();attempts.append(dict(connected=False,reason=str(exc)));atomic_json(output/'attempts.json',attempts)
    improved=sum(not r.get('refinement_baseline') for r in rows)
    status=dict(state='finished',batch=True,feasible=True,message=f'Refinement finished: original baseline retained; {improved} connected alternative(s).',total_attempts=len(attempts),completed_attempts=len(attempts),connected_candidates=len(rows),baseline_retained=True,improved_candidates=improved)
    atomic_json(output/'status.json',status);progress(**status)
    return rows
