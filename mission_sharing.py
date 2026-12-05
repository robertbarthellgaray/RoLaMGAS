"""Manual moon-tour publication and opt-out-aware electric mission files."""
from pathlib import Path
import base64,gzip,hashlib,json,urllib.request,urllib.parse
from community import settings,exchange,public_record
from network import tls_context

def publish(record,document,kind,label=''):
    pref=settings()
    if not pref['share_candidates'] or not pref['endpoint']:raise ValueError('Enable community sharing in Settings first')
    from system_mission_transfer import unpack
    _,files=unpack(document)
    if kind=='moon_tour':
        report=json.loads(files['study/report.json']);details=dict(parent=report['parent'],flybys=report['count'],tour_start=report['start_jd_tdb'],tour_end=report['end_jd_tdb'],complete=report['complete'],numerical_validation_passed=report['numerical_validation_passed'])
    else:
        report=json.loads(files['electric/electric_report.json']);plan=json.loads(files['electric/plan.json']);details=dict(parent=plan['nodes'][-1]['body'],flybys=max(0,len(plan['nodes'])-2),complete=report['feasible'],numerical_validation_passed=report['feasible'])
    payload=json.dumps(document,separators=(',',':'),allow_nan=False).encode()
    if len(payload)>110_000_000:raise ValueError('Mission exceeds the 110 MB public transfer limit')
    result=exchange(pref['endpoint']+'/v1/candidates',dict(candidates=[record]))
    if result.get('accepted')!=1 or not result.get('ids'):raise ValueError('Source sharing was not acknowledged')
    meta=base64.b64encode(json.dumps(dict(kind=kind,label=label,**details),separators=(',',':')).encode()).decode()
    sha=hashlib.sha256(payload).hexdigest()
    request=urllib.request.Request(pref['endpoint']+'/v1/missions?'+urllib.parse.urlencode(dict(candidate=result['ids'][0],sha256=sha)),method='PUT',data=payload,headers={'Content-Type':'application/json','Content-Length':str(len(payload)),'X-RoLaMGAS-Metadata':meta,'User-Agent':'RoLaMGAS-mission/1'})
    with urllib.request.urlopen(request,timeout=300,context=tls_context() if pref['endpoint'].startswith('https:') else None) as response:result=json.loads(response.read(100000))
    return dict(state='shared',message='Complete mission shared to the repository.',**result)

def share_tour(study,cache):
    from system_mission_transfer import read,build
    from mission_search import normalize,routes_for
    study=Path(study);q=read(study/'source_candidate.json');config=read(study/'source_config.json')
    if q.get('propulsion_mode')=='electric':
        from electric_community import record
        source=record(q,config,dict(id=q['sequence'],bodies=q['bodies'],dsm_legs=[]))
    else:
        c=normalize(config);route=next(r for r in routes_for(c) if r['id']==q['sequence']);source=public_record(q,c,route)
    if source is None:raise ValueError('Source cruise does not meet public pass/yellow rules')
    result=publish(source,build(study,cache,public=True),kind='moon_tour',label='')
    from ephemeris import atomic_json
    atomic_json(study/'community_sharing.json',result);return result
