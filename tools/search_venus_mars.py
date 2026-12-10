"""Offline GPU discovery of Venus+Mars and Clipper-like outer-planet routes.

Uses the regular chemical solver and its physical flyby screening. Results
and app-importable JSON files stay local; no community uploads are performed.
Example: python tools/search_venus_mars.py --target Jupiter --start 2030 --end 2035
"""
import argparse,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ephemeris import atomic_json
import mission_search as search
from search_options import export_options
from study_resonant_transfers import physical_record


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--target',choices=['Jupiter','Saturn'],default='Jupiter')
    p.add_argument('--start',type=int,default=2030);p.add_argument('--end',type=int,default=2035)
    p.add_argument('--samples',type=int,default=30000);p.add_argument('--starts',type=int,default=40)
    p.add_argument('--iterations',type=int,default=180);p.add_argument('--families',type=int,default=4)
    p.add_argument('--cache',type=Path,default=Path('cache'));p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True)
    sequences=['EVMEJ','EMVEJ','EMEJ'] if a.target=='Jupiter' else ['EVMEJS','EMVEJS','EVMES','EMES','EMEJS']
    limits={('Earth','Venus'):[80,240],('Earth','Mars'):[100,320],('Venus','Mars'):[100,600],
        ('Mars','Venus'):[120,650],('Mars','Earth'):[180,1000],('Venus','Earth'):[80,500],
        ('Earth','Jupiter'):[400,1500],('Earth','Saturn'):[650,2400],('Jupiter','Saturn'):[400,1500]}
    base=dict(target=a.target,sequences=sequences,launch_start=f'{a.start}-01-01',launch_end=f'{a.end}-12-31',
        min_c3=0,max_c3=60,max_venus_c3=30,max_years=12,max_arrival_vinf_kms=20,
        vinf_tolerance_mps=1,max_dsm_kms=0,powered_flybys=False,chemical_backend='gpu',
        samples_per_sequence=a.samples,refinements_per_sequence=a.starts,max_nfev=a.iterations,
        branch_families=a.families,cost_refinements=1,cache=str(a.cache.resolve()),workers=1,seed=9026)
    c=search.normalize(base);routes=search.routes_for(c)
    base['route_overrides']={r['id']:dict(leg_days=[limits.get((x,y),[100,1800]) for x,y in zip(r['bodies'],r['bodies'][1:])]) for r in routes}
    c=search.normalize(base);routes=search.routes_for(c)
    search._WORKER_EP=search.get_ephemerides(c,routes)
    accepted={};completed=[]
    for job in search.planned_jobs(c,routes):
        file=a.output/(job[6]+'.json')
        result=json.loads(file.read_text()) if file.exists() else search.job_search(job)
        atomic_json(file,result);completed.append(dict(job=result['job_id'],sequence=result['sequence'],passing=len(result['accepted'])))
        for q in result['accepted']:
            record=physical_record(q,c);key=search.scientific_candidate_key(q)
            if str(key) in accepted:continue
            document=export_options(c)['document'];document.update(trajectory=record,display_name=f"Venus/Mars study · {q['sequence']}")
            atomic_json(a.output/(q['id']+'-import.json'),document);accepted[str(key)]=q
        atomic_json(a.output/'summary.json',dict(settings=base,jobs=completed,candidates=list(accepted.values())))
        print(json.dumps(dict(job=result['job_id'],sequence=result['sequence'],passing=len(result['accepted']),total=len(accepted))),flush=True)


if __name__=='__main__':main()
