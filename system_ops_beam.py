"""Retain several connected moon-tour branches rather than one greedy choice."""
import math
import numpy as np
from ephemeris import BODIES,calendar


def search(parent,start,initial,moons,moon_state,options,progress,cancel,on_best,audit,batch):
    from system_ops import _search_tour,coast_arc,orbit_elements,_cancel
    from system_ops_moon_goal import insertion_estimate,jupiter_penalty,raise_candidates
    end=start+options['duration_days'];width=max(1,min(4,options['beam_width']));limit=options['max_encounters']
    origin=dict(date=start,state=np.asarray(initial),arcs=[],burns=[],encounters=[],attempts=[],correction_mps=0.)
    if options.get('planner_mode')=='automatic' and options['tour_objective'] in ('match_moon','moon_capture'):
        target=next(m for m in moons if str(m['id'])==(options.get('priority_moon_id') or options.get('focus_moon_id')))
        goal=insertion_estimate(parent,initial,moon_state(target['name'],start),target,options['moon_capture_altitude_km'])
        key='insertion_score' if options['tour_objective']=='moon_capture' else 'match_score'
        options=dict(options,_automatic_goal_scale=max(1.,goal[key] if goal else 1.))
    attempt_log=[]
    beam=[origin];best=origin;depth=0;counters=dict(center_screened=0,finite_shots=0,branches_expanded=0,branch_diagnostics=[])
    def visit_counts(node):
        result=dict(options.get('_prior_moon_counts',{}))
        for event in node['encounters']:result[event['body']]=result.get(event['body'],0)+1
        return result
    def rank(node):
        orbit=orbit_elements(node['state'],BODIES[parent][1],np.asarray(options['_reference_pole']))
        from system_ops_limits import automatic_plane_cost
        plane=automatic_plane_cost(orbit,options)
        objective=options['tour_objective'];cost=node['correction_mps']/max(1.,options['max_total_correction_mps'])
        if objective=='inclination':return (orbit['inclination_deg'],-len(node['encounters']),cost)
        if objective=='lower_periapsis':return (0 if node.get('disposal') else 1,orbit['periapsis_km'],-len(node['encounters']),cost)
        count=len(node['encounters'])
        priority=options.get('priority_moon_name')
        preferred=sum(e['body']==priority for e in node['encounters']) if priority else 0
        exposure=sum(jupiter_penalty(parent,e['body'],options) for e in node['encounters'])/max(1,count)
        if objective=='circularize':return (orbit['eccentricity']+.15*exposure,-preferred,-count,cost)
        if objective=='radius_match':
            radius=options['target_orbit_radius_km']
            return (4*math.log(orbit['periapsis_km']/radius)**2+math.log(orbit['apoapsis_km']/radius)**2+.05*cost+.15*exposure+plane,-count,cost)
        if objective in ('match_moon','moon_capture'):
            target=next(m for m in moons if str(m['id'])==(options.get('priority_moon_id') or options.get('focus_moon_id')))
            goal=insertion_estimate(parent,node['state'],moon_state(target['name'],node['date']),target,options['moon_capture_altitude_km'])
            quality=goal['insertion_score' if objective=='moon_capture' else 'match_score'] if goal else 1e6
            if options.get('planner_mode')=='automatic':
                # Normalize against the original orbit: a large squared radius
                # mismatch must not dwarf the propellant cost of a 400 m/s hop.
                return (quality/options['_automatic_goal_scale']+.5*cost+.15*exposure+plane+.05*(node['date']-start)/max(1.,end-start)-.02*count,-preferred,-count,cost)
            return (quality+(.001*node['correction_mps'] if objective=='moon_capture' else .05*cost)+.15*exposure+plane,-preferred,-count,cost)
        if objective=='shrink_apoapsis':quality=orbit['apoapsis_km']/max(1.,orbit_elements(initial,BODIES[parent][1])['apoapsis_km'])
        else:
            before=orbit_elements(initial,BODIES[parent][1])
            # Raising periapsis is the primary early circularization leverage;
            # merely collapsing apoapsis must not dominate that improvement.
            quality=orbit['eccentricity']-.3*math.log(orbit['periapsis_km']/before['periapsis_km'])+.15*(node['date']-start)/max(1.,end-start)+.001*orbit['inclination_deg']
        if options.get('balance_moon_visits',True) and not options.get('focus_moon_id'):
            visits=visit_counts(node);values=[visits.get(m['name'],0) for m in moons]
            quality+=.25*(max(values,default=0)-min(values,default=0))
        # A full correction budget for each encounter quickly destroys a tour.
        # Prefer more verified encounters, but penalize budget consumed per
        # encounter before tiny differences in orbit shape or elapsed time.
        budget_per_encounter=cost/max(1,count)
        opportunities=node['encounters'][-1].get('future_coast_opportunities',[]) if count else []
        future=min(2.,opportunities[0]['estimated_correction_mps']/max(1.,options['correction_cap_mps'])) if opportunities else 2.
        if objective=='balanced':return (quality-.14*count-.18*preferred+.12*budget_per_encounter+.03*future+exposure,cost,-count)
        return (-(count+.5*preferred)+exposure+plane,budget_per_encounter+.1*future,quality,cost)
    def finish(node):
        return dict(disposal=node.get('disposal'),arcs=node['arcs']+([] if node.get('disposal') else [coast_arc(node['date'],end,node['state'],BODIES[parent][1])]),burns=node['burns'],
            encounters=node['encounters'],attempts=list(attempt_log),attempt_log_coverage='complete_finite_attempts',correction_mps=node['correction_mps'],counters=dict(counters))
    while beam:
        _cancel(cancel);children=[]
        for number,node in enumerate(beam,1):
            if node.get('disposal') or (limit is not None and len(node['encounters'])>=limit) or end-node['date']<1 or node['correction_mps']>options['max_total_correction_mps']+1e-7:continue
            remaining=dict(options,duration_days=end-node['date'],max_encounters=1,
                max_total_correction_mps=max(0.,options['max_total_correction_mps']-node['correction_mps']),_prior_moon_counts=visit_counts(node))
            progress(f'Exploring tour branch {number}/{len(beam)} at encounter {depth+1}...',phase='moon_beam_search',encounters=node['encounters'],beam_depth=depth+1,current_jd_tdb=node['date'],current_date_tdb=calendar(node['date']),flybys_by_moon=visit_counts(node))
            def child_for(trial):
                return dict(date=trial['end_jd'],state=trial['end_state'],arcs=node['arcs']+trial['prefix']+trial['arcs'],
                    burns=node['burns']+trial['burns'],encounters=node['encounters']+[trial['encounter']],attempts=node['attempts'],
                    disposal=trial.get('disposal'),correction_mps=node['correction_mps']+trial['correction_mps'])
            def observe(trial):
                nonlocal best
                child=child_for(trial)
                if rank(child)<rank(best):
                    best=child
                    if on_best:on_best(finish(best))
            choices,counts=_search_tour(parent,node['date'],node['state'],moons,moon_state,remaining,progress,cancel,None,audit,batch,True,node['encounters'][-1] if node['encounters'] else None,on_choice=observe)
            attempt_log.extend(counts.pop('attempt_records',counts.get('attempt_examples',[])))
            counters['branches_expanded']+=1
            counters['branch_diagnostics'].append(dict(date_jd_tdb=node['date'],**{k:v for k,v in counts.items() if k not in ('center_screened','finite_shots')}))
            for key in ('center_screened','finite_shots'):counters[key]+=counts[key]
            for trial in choices:
                if trial['end_jd']<=node['date']+1e-6:continue
                child=dict(date=trial['end_jd'],state=trial['end_state'],arcs=node['arcs']+trial['prefix']+trial['arcs'],
                    burns=node['burns']+trial['burns'],encounters=node['encounters']+[trial['encounter']],
                    attempts=node['attempts']+[dict(body=trial['encounter']['body'],date=trial['encounter']['date'],passed=True,correction_mps=trial['correction_mps'])],
                    disposal=trial.get('disposal'),correction_mps=node['correction_mps']+trial['correction_mps'])
                children.append(child)
                if rank(child)<rank(best):
                    best=child
                    if on_best:on_best(finish(best))
            # Search moon assists before discretionary orbit shaping. Automatic
            # only considers a small, charged fallback if no flyby connected.
            if (options.get('planner_mode')!='automatic' or not choices) and not any(b.get('kind')=='periapsis_raise' for b in node['burns']):
                for proposal in raise_candidates(parent,node['date'],node['state'],end,moons,moon_state,remaining,audit,cancel):
                    child=dict(date=proposal['date'],state=proposal['state'],arcs=node['arcs']+proposal['prefix'],
                        burns=node['burns']+[proposal['burn']],encounters=node['encounters'],attempts=node['attempts'],
                        correction_mps=node['correction_mps']+proposal['correction_mps'])
                    children.append(child)
                    if rank(child)<rank(best):
                        best=child
                        if on_best:on_best(finish(best))
        if best.get('disposal'):break
        children.sort(key=rank);beam=[];seen=set();bodies=set()
        # Preserve different destination moons first, then alternative resonances.
        for diverse in (True,False):
            for node in children:
                moon=node['encounters'][-1]['body'] if node['encounters'] else 'periapsis_raise';orb=orbit_elements(node['state'],BODIES[parent][1])
                signature=(moon,round(node['date'],2),round(orb['period_days'],2),round(node['correction_mps'],1))
                if signature in seen or (diverse and moon in bodies):continue
                seen.add(signature);bodies.add(moon);beam.append(node)
                if len(beam)>=width:break
            if len(beam)>=width:break
        depth+=1
    progress(f'Best connected branch: {len(best["encounters"])} moon flybys.',phase='tour_complete',encounters=best['encounters'],beam_depth=depth)
    return finish(best)
