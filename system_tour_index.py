"""Tour ownership uses exact candidate IDs, never nearby dates or xenon mass."""
from pathlib import Path
import json,time,hashlib,re


def read(path,default=None):
    try:return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError,ValueError):return default


class TourIndex:
    def __init__(self,runs):self.runs=Path(runs);self.updated=0.;self.by_id={};self.revision=''
    def refresh(self):
        if time.monotonic()-self.updated<2.:return
        rows={}
        for path in self.runs.glob('*/system_ops/*/*/status.json'):
            candidate=path.parents[1].name;job=path.parent.name;run=path.parents[3].name
            if not re.fullmatch('[a-f0-9]{12}',candidate) or not re.fullmatch('[a-f0-9]{12}',job):continue
            status=read(path,{});report=read(path.parent/'report.json',{});request=read(path.parent/'request.json',{})
            q=read(path.parent/'source_candidate.json',{})
            if q.get('id')!=candidate:continue
            item=dict(run=run,candidate=candidate,job=job,state=status.get('state','unknown'),started_unix=status.get('started_unix',request.get('created_unix',0)),flybys=report.get('count',0),focus_moon=report.get('focus_moon'),ends_in_atmosphere=bool(report.get('disposal',{}).get('completed')),final_inclination_deg=report.get('final_inclination_deg'),validated=bool(report.get('complete') and report.get('numerical_validation_passed') and report.get('passes_moon_altitude_floor') is not False and (report.get('passes_planet_floor') is not False or (report.get('disposal',{}).get('completed') and report.get('passes_intentional_entry_check') is True)) and report.get('count',0)>0),capture_apoapsis_km=(report.get('options') or {}).get('capture_apoapsis_km'),propulsion_mode=q.get('propulsion_mode','chemical'),launch_c3_km2_s2=q.get('launch_c3_km2_s2'),propellant_kg=q.get('propellant_kg'),arrival_inclination_deg=q.get('arrival_inclination_deg'),sequence=q.get('sequence'),bodies=q.get('bodies'),dates_jd_tdb=q.get('dates_jd_tdb'))
            item['modified_unix']=max(f.stat().st_mtime for f in (path,path.parent/'report.json',path.parent/'request.json') if f.is_file())
            rows.setdefault(candidate,[]).append(item)
        for items in rows.values():items.sort(key=lambda x:x['started_unix'],reverse=True)
        self.by_id=rows;self.revision=hashlib.sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest()[:12];self.updated=time.monotonic()
    def summary(self,identifier):
        self.refresh();items=self.by_id.get(identifier,[])
        good=[r for r in items if r['validated']];running=[r for r in items if r['state'] in ('running','starting','stopping')]
        best=max(good,key=lambda r:r['flybys']) if good else None
        return dict(total=len(items),validated=len(good),running=len(running),capture_only=sum(r['state']=='finished' and not r['flybys'] for r in items),failed=sum(r['state']=='failed' for r in items),best=best,latest=items[0] if items else None)
    def related(self,q):
        self.refresh();result=[];dates=q.get('dates_jd_tdb') or []
        if not dates:return result
        for identifier,items in self.by_id.items():
            if identifier==q.get('id'):continue
            good=[r for r in items if r['validated'] and r['bodies']==q.get('bodies') and r.get('dates_jd_tdb') and len(r['dates_jd_tdb'])==len(dates) and all(abs(a-b)<1 for a,b in zip(r['dates_jd_tdb'],dates))]
            if good:result.append(max(good,key=lambda r:r['flybys']))
        return sorted(result,key=lambda r:r['flybys'],reverse=True)[:8]
