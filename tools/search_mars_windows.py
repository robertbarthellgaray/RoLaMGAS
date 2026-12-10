"""Local GPU screening of EMJ/EMEJ, in separate two-year launch windows.

Final flyby/energy checks use the regular CPU model. No automatic uploads.
Each job is checkpointed; rerunning resumes completed jobs.
"""
import argparse,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import mission_search as search
from ephemeris import atomic_json,calendar
from search_options import export_options
from community import public_record


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--start',type=int,default=2030)
    parser.add_argument('--end',type=int,default=2049)
    parser.add_argument('--samples',type=int,default=8000)
    parser.add_argument('--starts',type=int,default=8)
    parser.add_argument('--iterations',type=int,default=90)
    parser.add_argument('--cache',type=Path,default=Path('cache'))
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    accepted={};jobs=[]
    for year in range(args.start,args.end+1,2):
        base=dict(target='Jupiter',sequences=['EMJ','EMEJ'],launch_start=f'{year}-01-01',launch_end=f'{min(year+1,args.end)}-12-31',
            min_c3=0,max_c3=90,max_years=9,max_arrival_vinf_kms=15,vinf_tolerance_mps=1,
            max_dsm_kms=0,powered_flybys=False,chemical_backend='gpu',samples_per_sequence=args.samples,
            refinements_per_sequence=args.starts,max_nfev=args.iterations,branch_families=2,cost_refinements=1,
            cache=str(args.cache.resolve()),workers=1,seed=12092026)
        c=search.normalize(base);routes=search.routes_for(c)
        bounds={('Earth','Mars'):[90,450],('Mars','Earth'):[180,1100],('Mars','Jupiter'):[250,1800],('Earth','Jupiter'):[350,1500]}
        base['route_overrides']={r['id']:dict(leg_days=[bounds[(a,b)] for a,b in zip(r['bodies'],r['bodies'][1:])]) for r in routes}
        c=search.normalize(base);routes=search.routes_for(c);search._WORKER_EP=search.get_ephemerides(c,routes)
        for job in search.planned_jobs(c,routes):
            path=args.output/f'{year}-{job[6]}.json'
            result=json.loads(path.read_text()) if path.exists() else search.job_search(job)
            atomic_json(path,result)
            for q in result['accepted']:
                q=dict(q,status='passes_configured_patched_conic_screen');record=public_record(q,c,next(r for r in routes if r['id']==q['sequence']));key=str(search.scientific_candidate_key(q))
                if record is None:continue
                q['id']=record['id']
                if key in accepted:continue
                document=export_options(c)['document'];document.update(trajectory=record,display_name=f'Mars-assist study · {q["sequence"]} · {year}')
                atomic_json(args.output/(q['id']+'-import.json'),document)
                label='Mars-assist '+q['sequence']+' · '+calendar(q['dates_jd_tdb'][0])[:10]
                accepted[key]=dict(id=q['id'],name=label,sequence=q['sequence'],record=record)
            info=dict(window=year,job=result['job_id'],sequence=result['sequence'],passing=len(result['accepted']))
            jobs.append(info);atomic_json(args.output/'summary.json',dict(jobs=jobs,missions=list(accepted.values())))
            print(json.dumps(dict(info,total=len(accepted))),flush=True)


if __name__=='__main__':main()
