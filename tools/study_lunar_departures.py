"""Independent finite lunar-departure studies; local outputs, no auto-upload.

python tools/study_lunar_departures.py --output research/lunar_trials --starts 12
"""
import argparse,json,math,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from ephemeris import BODIES,Ephemerides,atomic_json,jd,calendar
from horizons_targets import register_target
from relative_ephemeris import cached_vectors
from lunar_departure import DepartureProblem
from dynamics import lambert


def serial(v):
    if isinstance(v,np.ndarray):return v.tolist()
    if isinstance(v,np.generic):return v.item()
    if isinstance(v,dict):return {k:serial(x) for k,x in v.items()}
    if isinstance(v,list):return [serial(x) for x in v]
    return v


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True);parser.add_argument('--cache',type=Path,default=Path('cache'))
    parser.add_argument('--starts',type=int,default=12);parser.add_argument('--iterations',type=int,default=140)
    parser.add_argument('--only',choices=['EMoV','EMoVEEJ','EMoJ']);parser.add_argument('--offline',action='store_true')
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    rows=json.loads(Path('docs/data/community_seed_catalog.json').read_text(encoding='utf-8'))['candidates']
    lo,hi=jd('2037-10-20'),jd('2037-11-20')
    chain=min((q for q in rows if q['sequence']=='EVEEJ' and lo<q['dates_jd_tdb'][0]<hi and q['classification']=='pass'),key=lambda q:q['metrics']['launch_c3_km2_s2'])
    jupiter=min((q for q in rows if q['sequence']=='EJ' and jd('2040-12-01')<q['dates_jd_tdb'][0]<jd('2041-01-31') and q['classification']=='pass'),key=lambda q:q['metrics']['launch_c3_km2_s2'])
    names={str(v[0]):k for k,v in BODIES.items()}
    studies=[('EMoV',chain,2),('EMoVEEJ',chain,5),('EMoJ',jupiter,2)]
    if args.only:studies=[s for s in studies if s[0]==args.only]
    for label,source,nodes in studies:
        ref=dict(bodies=[names[x] for x in source['body_ids'][:nodes]],dates_jd_tdb=source['dates_jd_tdb'][:nodes],
            branches=source['branches'][:nodes-1],launch_c3_km2_s2=source['metrics']['launch_c3_km2_s2'])
        start=ref['dates_jd_tdb'][0];a=start-30;b=start+34
        register_target(dict(name='Moon',id='301',command='301',kind='natural_satellite',parent_body='Earth'))
        if args.offline:relative=Ephemerides(args.cache/'system_relative/399',['Moon'],a,b,.125,center_id=399)
        else:relative=cached_vectors(args.cache,'Moon',a,b,.125,lambda msg,**kw:print(msg,flush=True),lambda:False,399)
        solar=Ephemerides(args.cache,list(set(ref['bodies'])),a-10,ref['dates_jd_tdb'][-1]+200,1.)
        moon=lambda t:relative.state('Moon',t)
        retime=[18.,40.,60.,100.] if nodes>2 else [60.]
        model=DepartureProblem(ref,solar.state,moon,retime_days=retime)
        launch=solar.state('Earth',start);guess,_=lambert(launch[:3],solar.state(ref['bodies'][1],ref['dates_jd_tdb'][1])[:3],ref['dates_jd_tdb'][1]-start,ref['branches'][0])
        axis=(guess-launch[3:]);axis/=np.linalg.norm(axis)
        phases=sorted(np.linspace(-24.,24.,17),key=lambda d:-moon(model.epoch+d)[:3]@axis/np.linalg.norm(moon(model.epoch+d)[:3]))
        attempts=[];best=None;began=time.monotonic()
        seeds=[(phase,beta) for phase in phases[:5] for beta in [0.,math.pi,math.pi/2,3*math.pi/2]]
        for index,(phase,beta) in enumerate(seeds[:args.starts]):
            path=args.output/f'{label}_{index:02d}.json'
            if path.exists():q=json.loads(path.read_text(encoding='utf-8'))
            else:
                try:
                    q=serial(model.solve(model.initial(float(phase),beta),args.iterations))
                    q.update(sequence=label,source_id=source['id'],reference_launch_c3_km2_s2=ref['launch_c3_km2_s2'],
                        model='Earth/Moon/Sun finite two-body patches; downstream planet encounters use asymptotic flyby screens; not n-body validated.')
                except Exception as error:q=dict(feasible=False,error=str(error),sequence=label,source_id=source['id'])
                atomic_json(path,q)
            attempts.append(q)
            if q.get('feasible') and (best is None or q['patch']['launch_c3_km2_s2']<best['patch']['launch_c3_km2_s2']):best=q;atomic_json(args.output/(label+'_best.json'),best)
            brief=dict(sequence=label,attempt=index+1,feasible=q.get('feasible'),launch_c3=q.get('patch',{}).get('launch_c3_km2_s2'),gap_mps=q.get('maximum_velocity_gap_mps'),parking_error_km=q.get('parking_radius_error_km'),error=q.get('error'),elapsed=round(time.monotonic()-began,1))
            print(json.dumps(brief),flush=True)
            atomic_json(args.output/(label+'_summary.json'),dict(reference=ref,source_id=source['id'],attempts=len(attempts),passing=sum(q.get('feasible',False) for q in attempts),best=best))


if __name__=='__main__':main()
