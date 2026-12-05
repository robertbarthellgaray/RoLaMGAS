"""Retain several connected moon-tour branches rather than one greedy choice."""
import math
import numpy as np
from ephemeris import BODIES,calendar


def search(parent,start,initial,moons,moon_state,options,progress,cancel,on_best,audit,batch):
    from system_ops import _search_tour,coast_arc,orbit_elements,_cancel
    end=start+options['duration_days'];width=max(1,min(4,options['beam_width']));limit=options['max_encounters']
    origin=dict(date=start,state=np.asarray(initial),arcs=[],burns=[],encounters=[],attempts=[],correction_mps=0.)
    attempt_log=[]
    beam=[origin];best=origin;depth=0;counters=dict(center_screened=0,finite_shots=0,branches_expanded=0,branch_diagnostics=[])
    def visit_counts(node):
        result=dict(options.get('_prior_moon_counts',{}))
        for event in node['encounters']:result[event['body']]=result.get(event['body'],0)+1
        return result
    def rank(node):
        orbit=orbit_elements(node['state'],BODIES[parent][1],np.asarray(options['_reference_pole']))
        objective=options['tour_objective'];cost=node['correction_mps']/max(1.,options['max_total_correction_mps'])
        if objective=='inclination':return (orbit['inclination_deg'],-len(node['encounters']),cost)
        if objective=='lower_periapsis':return (0 if node.get('disposal') else 1,orbit['periapsis_km'],-len(node['encounters']),cost)
        if objective=='shrink_apoapsis':quality=orbit['apoapsis_km']/max(1.,orbit_elements(initial,BODIES[parent][1])['apoapsis_km'])
        elif objective=='circularize':quality=math.log(orbit['apoapsis_km']/orbit['periapsis_km'])
        else:quality=(node['date']-start)/max(1.,end-start)+.1*cost+.001*orbit['inclination_deg']
        if options.get('balance_moon_visits',True) and not options.get('focus_moon_id'):
            visits=visit_counts(node);values=[visits.get(m['name'],0) for m in moons]
            quality+=.25*(max(values,default=0)-min(values,default=0))
        return (-len(node['encounters']),quality,cost)
    def finish(node):
        return dict(disposal=node.get('disposal'),arcs=node['arcs']+([] if node.get('disposal') else [coast_arc(node['date'],end,node['state'],BODIES[parent][1])]),burns=node['burns'],
            encounters=node['encounters'],attempts=list(attempt_log),attempt_log_coverage='complete_finite_attempts',correction_mps=node['correction_mps'],counters=dict(counters))
    while beam and (limit is None or depth<limit):
        _cancel(cancel);children=[]
        for number,node in enumerate(beam,1):
            if node.get('disposal') or end-node['date']<1 or node['correction_mps']>options['max_total_correction_mps']+1e-7:continue
            remaining=dict(options,duration_days=end-node['date'],max_encounters=1,
                max_total_correction_mps=max(0.,options['max_total_correction_mps']-node['correction_mps']),_prior_moon_counts=visit_counts(node))
            progress(f'Exploring tour branch {number}/{len(beam)} at encounter {depth+1}...',phase='moon_beam_search',encounters=node['encounters'],beam_depth=depth+1,current_jd_tdb=node['date'],current_date_tdb=calendar(node['date']),flybys_by_moon=visit_counts(node))
            choices,counts=_search_tour(parent,node['date'],node['state'],moons,moon_state,remaining,progress,cancel,None,audit,batch,True,node['encounters'][-1] if node['encounters'] else None)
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
        if best.get('disposal'):break
        children.sort(key=rank);beam=[];seen=set();bodies=set()
        # Preserve different destination moons first, then alternative resonances.
        for diverse in (True,False):
            for node in children:
                moon=node['encounters'][-1]['body'];orb=orbit_elements(node['state'],BODIES[parent][1])
                signature=(moon,round(node['date'],2),round(orb['period_days'],2),round(node['correction_mps'],1))
                if signature in seen or (diverse and moon in bodies):continue
                seen.add(signature);bodies.add(moon);beam.append(node)
                if len(beam)>=width:break
            if len(beam)>=width:break
        depth+=1
    progress(f'Best connected branch: {len(best["encounters"])} moon flybys.',phase='tour_complete',encounters=best['encounters'],beam_depth=depth)
    return finish(best)
