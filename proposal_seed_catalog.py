"""Merge source-backed proposal route envelopes without replacing user routes."""
import copy,json,re
from app_paths import RESOURCE_ROOT

FILENAME='neptune_titan_proposals.json'

def catalog():
    return json.loads((RESOURCE_ROOT/'departure_seeds'/FILENAME).read_text(encoding='utf-8'))

def augment_database(database):
    """Expose architectures and admit stated resonant-return initializations.

    No published feasibility or accepted candidate is supplied by this merge.
    Existing route metadata, choices and bounds survive; bounds only widen.
    """
    result=copy.deepcopy(database);lookup={r['id']:r for r in result['sequences']}
    from proposal_replays import references
    for m in catalog()['missions']+references():
        if not m.get('seed_eligible'):continue
        code=m['sequence'];bodies=m['bodies'];legs=m['planet_leg_days']
        if code not in lookup:
            tokens=re.findall(r'Me|dv|[EVMJSUN]',code);dsms=[];seen=0
            for token in tokens:
                if token=='dv':dsms.append(seen-1)
                else:seen+=1
            from sequence_timing import pair_bounds
            route=dict(id=code,bodies=bodies,target=bodies[-1],dsm_legs=dsms,
                leg_days=[pair_bounds(a,b,result) for a,b in zip(bodies,bodies[1:])],
                branch_options=[[[0,True]]+([[1,True],[1,False],[2,True],[2,False]] if a==b or {a,b}<={'Earth','Venus','Mercury'} else []) for a,b in zip(bodies,bodies[1:])],
                provenance='Proposal architecture; timing initialization only; independent validation required')
            lookup[code]=route;result['sequences'].append(route)
        route=lookup[code]
        if route['bodies']!=bodies:raise ValueError('Proposal body/sequence conflict: '+code)
        # Approximate durations are solver guesses. They must not be silently
        # clipped to shorter Venus/Earth returns by older template envelopes.
        for bounds,days in zip(route['leg_days'],legs):
            bounds[0]=min(bounds[0],max(1.,days*.8));bounds[1]=max(bounds[1],days*1.2)
        for options,branch in zip(route['branch_options'],m.get('record',{}).get('branches',[])):
            if branch not in options:options.append(list(branch))
        # Existing analyst templates often permit long inner-planet flights but
        # expose only M=0. E.g. Titan Explorer Feb-2015 C3=12 requires an M=1
        # Earth/Venus departure. A long time bound alone cannot enable that arc.
        for a,b,bounds,options in zip(bodies,bodies[1:],route['leg_days'],route['branch_options']):
            if {a,b}<={'Earth','Venus','Mercury'} and bounds[1]>=350.:
                for branch in ([1,True],[1,False]):
                    if branch not in options:options.append(branch)
    return result
