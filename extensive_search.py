"""Explicit, bounded second-pass search plans; original runs remain immutable."""
from copy import deepcopy
import re
import json,math
from pathlib import Path
import numpy as np


def stage(source,output):
    from ephemeris import atomic_json
    source=Path(source);output=Path(output)
    manifest=json.loads((source/'run_manifest.json').read_text(encoding='utf-8'))
    data=json.loads((source/'results.json').read_text(encoding='utf-8'))
    rows=data.get('candidates',[])+data.get('near_misses',[])
    rows.sort(key=lambda q:q.get('screening_residual_norm',q.get('max_vinf_mismatch_mps',1e30)))
    rows=rows[:256];attempt_file=source/'lunar_optimizer_attempts.jsonl'
    if attempt_file.is_file():
        from collections import deque
        routes={r['id']:r for r in manifest['routes']};attempts=[]
        with attempt_file.open(encoding='utf-8') as stream:
            for line in deque(stream,maxlen=512):
                try:
                    item=json.loads(line);route=routes.get(item.get('sequence'));controls=item.get('controls')
                    if route is None or controls is None or not item.get('reference') or not np.isfinite(controls).all():continue
                    attempts.append(item)
                except (ValueError,TypeError):continue
        for item in sorted(attempts,key=lambda v:v.get('maximum_velocity_gap_mps',math.inf))[:128]:
            rows.append(dict(sequence=item['sequence'],lunar_departure=dict(reference=item['reference'],controls=item['controls'],
                dsm_legs=routes[item['sequence']].get('dsm_legs',[]),model_kind=item.get('model_kind','early_departure'))))
    solar=[]
    for folder in source.glob('*source_*'):
        if not (folder/'results.json').is_file():continue
        history=json.loads((folder/'results.json').read_text(encoding='utf-8'))
        for q in (history['candidates']+history['near_misses'])[:64]:
            solar.append({k:q[k] for k in ('sequence','x','branches')})
    atomic_json(output/'extensive_seed_results.json',dict(routes=manifest['routes'],config=manifest['config'],candidates=rows,solar_sources=solar))


def staged(output):
    try:return json.loads((Path(output)/'extensive_seed_results.json').read_text(encoding='utf-8'))
    except (OSError,ValueError):return dict(candidates=[],routes=[],config={})


def warm_candidates(output,config,routes):
    """Map dates and existing DSMs explicitly; inserted DSMs start at zero."""
    data=staged(output);old_routes={r['id']:r for r in data['routes']};result=[]
    for route in routes:
        count=0
        for q in data['candidates']:
            prior=old_routes.get(q.get('sequence'));dates=q.get('dates_jd_tdb',[])
            if not prior or q.get('lunar_departure') or prior['bodies']!=route['bodies'] or len(dates)!=len(route['bodies']):continue
            n=len(dates);x=[]
            for i,t in enumerate(dates):
                if config.get('event_windows_jd'):a,b=config['event_windows_jd'][i]
                elif i==0:a,b=config['launch_jd']
                elif i==n-1 and config.get('arrival_window_jd'):a,b=config['arrival_window_jd']
                else:
                    lo,hi=route['leg_days'][i-1];a,b=dates[i-1]+lo,dates[i-1]+hi
                x.append((t-a)/(b-a) if b>a else .5)
            if any(v<0 or v>1 for v in x):continue
            for leg in route.get('dsm_legs',[]):
                if leg in prior.get('dsm_legs',[]):
                    j=prior['dsm_legs'].index(leg);control=q['x'][n+4*j:n+4*j+4]
                    if len(control)!=4:break
                    ratio=data['config'].get('dsm_velocity_box_kms',6.)/config.get('dsm_velocity_box_kms',6.)
                    x+=list(control[:1])+[.5+(v-.5)*ratio for v in control[1:]]
                else:x+=[.99,.5,.5,.5]
            if len(x)!=n+4*len(route.get('dsm_legs',[])) or not np.isfinite(x).all() or min(x)<0 or max(x)>1:continue
            result.append(dict(sequence=route['id'],branches=q['branches'],x=x));count+=1
            if count>=64:break
    return result


def lunar_sources(output):
    rows=staged(output)['candidates']
    saved=Path(output)/'guided_lunar_sources.json'
    if saved.is_file():rows+=json.loads(saved.read_text(encoding='utf-8'))
    return [dict(q['lunar_departure'],sequence=q.get('sequence','')) for q in rows if q.get('lunar_departure')]


def lunar_controls(output,reference,dsm_legs,paired=False,earth_first=False):
    guesses=[];primary=len(reference['bodies'])+4
    for old in lunar_sources(output):
        if old['sequence'].startswith(('EdvEMo','EdVEMo'))!=earth_first:continue
        ref=old.get('reference') or {};x=old.get('controls',[]);legs=old.get('dsm_legs',[])
        if (old.get('model_kind')=='lunar_earth_pair')!=paired or ref!=reference or len(x)!=primary+4*len(legs):continue
        seed=list(x[:primary])
        for leg in dsm_legs:
            j=legs.index(leg) if leg in legs else None
            seed+=list(x[primary+4*j:primary+4*j+4]) if j is not None else [.5,0.,0.,0.]
        if np.isfinite(seed).all():guesses.append(np.array(seed))
    return guesses[:8]


def plan(raw,config_dir,guided=False,deep=False,expand=True):
    from mission_search import normalize,routes_for
    if not isinstance(expand,bool):raise ValueError('Choose whether to expand timing and Lambert choices')
    c=normalize(raw,config_dir);routes=routes_for(c);request=deepcopy(c)
    if c.get('append_flyby') or c.get('local_refinement') or c.get('lunar_refinement'):
        raise ValueError('This is a frozen/refinement search. Start a fresh sequence search to explore different maneuver layouts without changing its saved prefix.')
    for key in ('launch_jd','effective_min_c3','event_windows_jd','arrival_window_jd','lunar_event_windows'):request.pop(key,None)
    if deep:
        request.update(guided_search=True,deep_search=True,seed=(c['seed']+104729) % (2**32))
        overrides=deepcopy(c['route_overrides'])
        changes=[]
        years=c['max_years']*365.25
        for route in routes:
            proposal={k:deepcopy(route[k]) for k in ('leg_days','branch_options')}
            for i,(a,b) in enumerate(zip(route['bodies'],route['bodies'][1:])):
                old=proposal['leg_days'][i]
                if not c.get('event_windows_jd'):
                    inner={'Mercury','Venus','Earth','Mars'}
                    low=10 if 'Mercury' in (a,b) else (45 if a in inner and b in inner else 100)
                    high=1100 if a in inner and b in inner else 4000
                    bound=[min(old[0],low),max(old[1],min(high,years))]
                    if bound!=old:
                        changes.append(dict(sequence=route['id'],leg=i+1,bodies=[a,b],kind='Coast days',before=old,after=bound))
                        if expand:proposal['leg_days'][i]=bound
                old=proposal['branch_options'][i]
                directions=set(branch[2] if len(branch)>2 else True for branch in old)
                added=[([m,low] if direction else [m,low,False])
                    for direction in sorted(directions,reverse=True)
                    for m,low in [(0,True),(1,True),(1,False)]]
                new=[list(b) for b in dict.fromkeys(tuple(v) for v in [*old,*added])]
                if new!=old:
                    changes.append(dict(sequence=route['id'],leg=i+1,bodies=[a,b],kind='Lambert choices',before=old,after=new))
                    if expand:proposal['branch_options'][i]=new
            overrides[route['id']]=proposal
        request.update(route_overrides=overrides)
        normalized=normalize(request,config_dir);routes_for(normalized)
        return dict(request=request,changes=[],route_changes=changes if expand else [],
                    available_route_changes=changes,added_sequences=[],expanded=bool(expand),
                    summary='Search launch windows separately, match flyby speeds before extending each route, and check new solutions independently. C3, burn budgets, total flight time, altitude floors and explicit dates keep their current values.')
    if guided:
        request.update(guided_search=True,seed=(c['seed']+104729) % (2**32))
        return dict(request=request,changes=[],added_sequences=[],
            summary='Reuse saved attempts, solve individual flyby dates and refit the full route within your existing limits.')
    changes=[]
    # Keep explicitly requested encounter dates, launch dates and altitude floors.
    # Widen energy/time/burn allowances only in this separately confirmed run.
    for key,factor,floor,ceiling in [('max_c3',1.25,5.,250.),('max_years',1.25,1.,60.),
            ('max_arrival_vinf_kms',1.25,1.,100.),('max_dsm_kms',1.5,.7,10.),
            ('max_single_dsm_kms',1.5,.7,2.),('max_powered_flyby_kms',1.5,.2,1.)]:
        old=c[key];new=max(old,min(ceiling,max(old*factor,floor)))
        request[key]=new
        if new!=old:changes.append(dict(field=key,before=old,after=new))
    request.update(samples_per_sequence=max(c['samples_per_sequence'],min(60000,max(6000,c['samples_per_sequence']*4))),
        refinements_per_sequence=max(c['refinements_per_sequence'],min(400,max(96,c['refinements_per_sequence']*3))),
        branch_families=max(c['branch_families'],min(64,max(24,c['branch_families']*2))),max_nfev=max(c['max_nfev'],min(1200,max(500,c['max_nfev']*2))),
        batches=max(c['batches'],min(8,max(2,c['batches']*2))),seed=c['seed']+104729,
        cost_refinements=max(8,c['cost_refinements']),search_objective='feasibility')
    sequences=list(c['sequences'] or [r['id'] for r in routes]);overrides=deepcopy(c['route_overrides'])
    for route in routes:
        if c.get('event_windows_jd') and len(c['event_windows_jd'])>len(route['bodies']):continue
        tokens=re.findall(r'Mo|Me|dv|dV|[EVMJSUNX]',route['id']);bodies=[];burns=set();pending=False
        for token in tokens:
            if token.lower()=='dv':pending=True;continue
            if bodies and pending:burns.add(len(bodies)-1)
            bodies.append(token);pending=False
        pieces=[bodies[0]]
        for i,body in enumerate(bodies[1:]):
            # A close Earth/Moon pair is one finite departure/return model;
            # put exploratory DSMs on the interplanetary coasts, not inside it.
            if i in burns or not ({bodies[i],body}=={'E','Mo'}):pieces.append('dv')
            pieces.append(body)
        extra=''.join(pieces)
        if extra not in sequences:sequences.append(extra)
        overrides[extra]={k:deepcopy(route[k]) for k in ('leg_days','branch_options')}
    if c.get('event_windows_jd') and len(sequences)>1:sequences=[sequences[-1]]
    request.update(sequences=sequences,route_overrides=overrides)
    # The solver must validate the actual proposed routes before presenting them.
    normalized=normalize(request,config_dir);routes_for(normalized)
    return dict(request=request,changes=changes,added_sequences=[s for s in sequences if s not in c['sequences']],
        summary='More randomized starts, Lambert branches, independent batches and optimizer iterations; DSM variants on the interplanetary legs. Launch/explicit encounter dates and minimum altitudes stay fixed. All candidates are judged against the displayed revised limits; this does not guarantee a feasible trajectory.')
