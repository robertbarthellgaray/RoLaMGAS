"""Reuse published giant-assisted geometries as unvalidated electric guesses."""
from pathlib import Path
from functools import lru_cache
import copy,json,math
import numpy as np
from app_paths import RESOURCE_ROOT,DATA_ROOT
from ephemeris import BODIES,atomic_json

def target_ids(search):
    d=search['target_object'];ids={str(d['id'])}
    if str(d['id'])=='999':ids.update(['9','20134340','134340'])
    if str(d.get('designation','')).isdigit():
        ids.add(str(20000000+int(d['designation'])));ids.add(str(2000000+int(d['designation'])))
    return ids

@lru_cache(maxsize=2)
def _records(path,mtime):
    try:return json.loads(Path(path).read_text(encoding='utf-8')).get('candidates',[])
    except (OSError,ValueError):return []

def repository_seeds(search,options=None):
    ids=target_ids(search);mapping={str(v[0]):k for k,v in BODIES.items()};giants={'599','699','799','899'};rows=[];seen=set()
    for path in [DATA_ROOT/'electric_repository'/('target_'+str(search['target_object']['id'])+'.json'),RESOURCE_ROOT/'community_seed_catalog.json']:
        if not path.exists():continue
        for r in _records(str(path),path.stat().st_mtime_ns):
            try:
                body_ids=list(map(str,r['body_ids']));dates=list(map(float,r['dates_jd_tdb']));identifier=str(r['id'])
                if identifier in seen or body_ids[-1] not in ids or not giants.intersection(body_ids[1:-1]):continue
                if body_ids[0]!='399' or any(i not in mapping for i in body_ids[:-1]) or len(dates)!=len(body_ids) or len(dates)<3 or not np.isfinite(dates).all() or np.any(np.diff(dates)<=0):continue
                if not search['start_jd_tdb']<=dates[0]<=search['end_jd_tdb']:continue
                if r.get('classification') not in ('pass','yellow'):continue
                bodies=[mapping[i] for i in body_ids[:-1]]+[search['target']];c3=float(r['metrics']['launch_c3_km2_s2'])
                if not math.isfinite(c3) or c3<5:continue
                seen.add(identifier);rows.append(dict(id='repository_'+identifier,name='Repository giant-assist '+r['sequence'],sequence=r['sequence'],events=[dict(body=b,jd_tdb=t) for b,t in zip(bodies,dates)],repository_record=r,repository_priority=True,vehicle_preset=(options or {}).get('vehicle_preset','flagship'),launch_c3_km2_s2=c3))
            except (KeyError,ValueError,TypeError,IndexError):continue
    rows.sort(key=lambda s:(abs(s['launch_c3_km2_s2']-float(np.clip(s['launch_c3_km2_s2'],search['minimum_c3'],search['maximum_c3']))),(s['events'][-1]['jd_tdb']-s['events'][0]['jd_tdb'])))
    return rows[:18]

def refresh_repository(search,progress=lambda message:None):
    from community import settings,exchange
    import urllib.parse
    pref=settings()
    if not pref.get('use_candidates') or not pref.get('endpoint'):return
    progress('Checking the shared repository for giant-assisted routes to '+search['target'])
    records=[]
    try:
        params=dict(target=str(search['target_object']['id']),min_c3=5,max_c3=250,launch_start=search['start_jd_tdb'],launch_end=search['end_jd_tdb'],max_years=60,max_arrival_vinf=100,limit=100)
        for _ in range(3):
            page=exchange(pref['endpoint']+'/v1/candidates?'+urllib.parse.urlencode(params));values=page.get('candidates',[])
            if not isinstance(values,list):raise ValueError('Invalid repository response')
            records.extend(values);cursor=page.get('next_cursor')
            if not cursor:break
            params['cursor']=cursor
        atomic_json(DATA_ROOT/'electric_repository'/('target_'+str(search['target_object']['id'])+'.json'),dict(candidates=records))
        progress('Repository checked: '+str(len(records))+' records; electric feasibility will be solved separately')
    except Exception as exc:progress('Online repository unavailable; using bundled/cached giant-assist routes ('+type(exc).__name__+')')

def materialize(seed,ep,options,search):
    from electric_propulsion import candidate_plan,normalize_options
    r=seed['repository_record'];bodies=[e['body'] for e in seed['events']];dates=[e['jd_tdb'] for e in seed['events']]
    q=dict(id=r['id'],sequence=r['sequence'],bodies=bodies,events=[dict(body=b,julian_date_tdb=t) for b,t in zip(bodies,dates)],segments=r['segments'],dsms=[],launch_c3_km2_s2=r['metrics']['launch_c3_km2_s2'])
    if len(q['segments'])<len(bodies)-1:raise ValueError('Repository trajectory has no reusable heliocentric arcs')
    plan=candidate_plan(q,ep,options);warm=[]
    for i,(a,b) in enumerate(zip(plan['nodes'],plan['nodes'][1:])):
        d=b['entry_jd_tdb']-a['exit_jd_tdb'];w=plan['warm_controls'][i]
        warm.append(w or dict(edges_days=np.linspace(0,d,9).tolist(),controls=np.zeros((8,3)).tolist()))
    value=copy.deepcopy(seed);value['warm_plan']=dict(nodes=plan['nodes'],warm_controls=warm);value['source_vehicle']=options['vehicle'];value['target_object']=search['target_object']
    return value
