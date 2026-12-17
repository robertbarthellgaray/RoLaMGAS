"""Revalidate reconstructed proposal records; exact branches are part of a seed."""
from functools import lru_cache
import json,time
from app_paths import RESOURCE_ROOT

@lru_cache(maxsize=1)
def references():
    path=RESOURCE_ROOT/'departure_seeds/reconstructed_proposals.json'
    rows=json.loads(path.read_text(encoding='utf-8'))['missions'] if path.exists() else []
    return rows

@lru_cache(maxsize=1)
def search_references():
    rows=references()
    for filename in ('mars_assist_windows.json','mars_earth_windows.json'):
        extra=RESOURCE_ROOT/'departure_seeds'/filename
        if extra.exists():rows=rows+json.loads(extra.read_text(encoding='utf-8')).get('missions',[])
    return rows

def preferred_branch(config,route):
    if not config.get('historical_mission_seeds',True) or config.get('local_refinement') or config.get('append_flyby'):return None
    candidates=[m for m in search_references() if m['sequence']==route['id']]
    from proposal_seed_catalog import catalog
    from ephemeris import jd
    for m in catalog()['missions']:
        if m['sequence']==route['id'] and m.get('branch_hint') and config['min_c3']<=m['c3']<=config['max_c3']:
            candidates.append(dict(record=dict(dates_jd_tdb=[jd(m['launch_start'])],branches=m['branch_hint'])))
    center=sum(config['launch_jd'])/2
    for m in sorted(candidates,key=lambda m:abs(m['record']['dates_jd_tdb'][0]-center)):
        branches=m['record']['branches']
        if all(b in options for b,options in zip(branches,route['branch_options'])):return branches
    return None

def verified_seeds(config,routes,ep):
    from dynamics import Model
    from community import record_variables
    result=dict(accepted=[],stats=dict(attempted=0,rejected=0,accepted=0))
    if not config.get('historical_mission_seeds',True) or config.get('local_refinement') or config.get('append_flyby'):return result
    for route in routes:
        model=Model(route,config,ep)
        for m in search_references():
            if m['sequence']!=route['id']:continue
            result['stats']['attempted']+=1
            try:
                x,branches=record_variables(m['record'],model);q=model.evaluate(x,branches)
                if not model.accepted(q):raise ValueError('Reference outside requested physical limits')
            except (ValueError,RuntimeError,KeyError,TypeError,AssertionError,OverflowError,ZeroDivisionError,FloatingPointError):
                result['stats']['rejected']+=1;continue
            q.update(status='passes_configured_patched_conic_screen',discovered_unix=time.time(),reused_from=dict(library='Independently reconstructed proposal',candidate=m['id'],name=m['name'],revalidated=True))
            result['accepted'].append(q);result['stats']['accepted']+=1
    return result
