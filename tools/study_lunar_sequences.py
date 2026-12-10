"""Run main-search Mo route experiments with a bounded number of reference starts."""
import argparse,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ephemeris import atomic_json
from mission_search import normalize,routes_for,prepare
from lunar_search import run


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--sequences',nargs='+',required=True);p.add_argument('--target',required=True)
    p.add_argument('--first-launch',default='2030-01-01');p.add_argument('--last-launch',default='2045-12-31')
    p.add_argument('--max-c3',type=float,default=90);p.add_argument('--max-years',type=float,default=15)
    p.add_argument('--references',type=int,default=1);p.add_argument('--geometries',type=int,default=20)
    p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    raw=dict(target=args.target,sequences=args.sequences,launch_start=args.first_launch,launch_end=args.last_launch,
        min_c3=0,max_c3=args.max_c3,max_years=args.max_years,cache=str(Path('cache').resolve()),
        samples_per_sequence=1200,refinements_per_sequence=24,branch_families=8,max_nfev=200,workers=2)
    atomic_json(args.output/'request.json',raw);c=normalize(raw);routes=routes_for(c);prepare(c,routes)
    run(c,routes,args.output,managed=True,reference_limit=args.references,geometry_limit=args.geometries)
    data=json.loads((args.output/'results.json').read_text(encoding='utf-8'))
    print(json.dumps([dict(id=q['id'],sequence=q['sequence'],status=q['status'],c3=q['launch_c3_km2_s2'],years=q['duration_years']) for q in data['candidates']+data['near_misses']],indent=2))
