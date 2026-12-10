"""Local inspector worker for finite lunar departure experiments."""
import argparse,csv,json,math,time,traceback
from pathlib import Path
import numpy as np
from ephemeris import BODIES,Ephemerides,atomic_json,fetch,calendar
from horizons_targets import register_target
from relative_ephemeris import cached_vectors
from dynamics import lambert
from lunar_departure import DepartureProblem,audit_departure,direct_departure_comparison,departure_samples
from app_paths import RESOURCE_ROOT


def serial(value):
    if isinstance(value,np.ndarray):return value.tolist()
    if isinstance(value,np.generic):return value.item()
    if isinstance(value,dict):return {k:serial(v) for k,v in value.items()}
    if isinstance(value,list):return [serial(v) for v in value]
    return value


def run(request,output,progress,cancel):
    source=json.loads(Path(request['candidate_file']).read_text(encoding='utf-8'))
    if source['bodies'][0]!='Earth' or any(b not in BODIES for b in source['bodies']):
        raise ValueError('This lunar departure prototype requires an Earth launch and major-planet encounters.')
    if source.get('dsms') or source.get('propulsion_mode')=='electric':
        raise ValueError('Select a chemical route without DSMs for this lunar-departure prototype.')
    reference={k:source[k] for k in ['bodies','dates_jd_tdb','branches','launch_c3_km2_s2']}
    start=reference['dates_jd_tdb'][0];a=start-36;b=start+40;cache=Path(request['cache'])
    register_target(dict(name='Moon',id='301',command='301',kind='natural_satellite',parent_body='Earth'))
    progress('Loading Earth-relative JPL Moon vectors at 3-hour spacing…')
    relative=cached_vectors(cache,'Moon',a,b,.125,progress,cancel,399)
    for body in set(reference['bodies']):
        if cancel():raise InterruptedError()
        try:Ephemerides(cache,[body],a-5,reference['dates_jd_tdb'][-1]+110,1.)
        except ValueError:
            progress('Preparing JPL '+body+' vectors…');fetch(cache,body,a-5,reference['dates_jd_tdb'][-1]+110,1.)
    solar=Ephemerides(cache,list(set(reference['bodies'])),a-5,reference['dates_jd_tdb'][-1]+110,1.)
    moon=lambda t:relative.state('Moon',t)
    retime=[min(100.,18.+25*i) for i in range(len(reference['bodies'])-1)]
    model=DepartureProblem(reference,solar.state,moon,parking_altitude=request['parking_altitude_km'],
        moon_altitude=request['moon_altitude_km'],retime_days=retime,cancel=cancel)
    first=solar.state('Earth',start);velocity,_=lambert(first[:3],solar.state(reference['bodies'][1],reference['dates_jd_tdb'][1])[:3],reference['dates_jd_tdb'][1]-start,reference['branches'][0])
    axis=velocity-first[3:];axis/=np.linalg.norm(axis)
    phases=sorted(np.linspace(-24.,24.,17),key=lambda d:-moon(model.epoch+d)[:3]@axis/np.linalg.norm(moon(model.epoch+d)[:3]))
    seeds=[model.initial(float(phase),angle) for phase in phases[:5] for angle in [0.,math.pi,math.pi/2,3*math.pi/2]]
    library=RESOURCE_ROOT/'departure_seeds/lunar_departure_studies.json'
    if library.exists():
        for item in json.loads(library.read_text(encoding='utf-8')).get('missions',[]):
            ref=item['reference']
            if ref['bodies']==reference['bodies'] and max(abs(np.asarray(ref['dates_jd_tdb'])-reference['dates_jd_tdb']))<1e-5:
                seeds.insert(0,np.asarray(item['controls']))
    best=None
    for i,seed in enumerate(seeds):
        if cancel():raise InterruptedError()
        progress(f'Testing moving-Moon geometry {i+1}/{len(seeds)}…',attempt=i+1,attempts=len(seeds),best_launch_c3=None if best is None else best['patch']['launch_c3_km2_s2'])
        try:
            q=model.solve(seed,200)
            if not q['feasible'] or (best and q['patch']['launch_c3_km2_s2']>=best['patch']['launch_c3_km2_s2']):continue
            audit=audit_departure(q,lambda t:solar.state('Earth',t),moon,solar.state)
            if not audit['passed']:continue
            q['numerical_audit']=audit;best=q
            atomic_json(output/'best_so_far.json',serial(q))
        except (ValueError,RuntimeError,OverflowError):continue
    if best is None:raise ValueError('No connected lunar departure found in this window. The original candidate is unchanged.')
    if cancel():raise InterruptedError()
    progress('Comparing a direct Earth departure with identical launch/first-arrival dates…')
    comparison=direct_departure_comparison(best,solar.state,best['patch']['parking_radius_km'],reference['branches'][0])
    best.update(sequence='EMo'+source['sequence'][1:],source_candidate=source['id'],same_date_first_destination_comparison=comparison,
        note='Finite Earth/Moon departure, Sun-only cruise; later planetary assists use asymptotic screens. Not n-body validated. This study is separate from the original candidate and its export.')
    atomic_json(output/'lunar_departure_report.json',serial(best))
    rows=departure_samples(best,lambda t:solar.state('Earth',t),moon)
    with (output/'departure_study.csv').open('w',newline='',encoding='utf-8') as f:
        writer=csv.writer(f);writer.writerow(['JD_TDB','X_km','Y_km','Z_km','VX_km_s','VY_km_s','VZ_km_s']);writer.writerows(rows)
    p=best['patch'];events=[('Earth launch',p['launch_date']),('Moon SOI entry',p['entry_date']),('Moon closest approach',p['epoch']),('Moon SOI exit',p['exit_date']),('Earth SOI exit',p['escape_date'])]+[(arc['body']+' encounter',arc['end_jd']) for arc in best['arcs']]
    with (output/'events.csv').open('w',newline='',encoding='utf-8') as f:
        writer=csv.writer(f);writer.writerow(['event','calendar_TDB','JD_TDB']);writer.writerows((name,calendar(t),t) for name,t in events)
    return dict(sequence=best['sequence'],launch=calendar(p['launch_date']),moon=calendar(p['epoch']),arrival=calendar(best['dates'][-1]),
        launch_c3=p['launch_c3_km2_s2'],escape_c3=p['escape_c3_km2_s2'],maximum_gap_mps=best['maximum_velocity_gap_mps'],comparison=comparison)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--request',type=Path,required=True);args=parser.parse_args()
    output=args.request.parent;began=time.time()
    def progress(message,**kw):atomic_json(output/'status.json',dict(state='running',message=message,elapsed_seconds=time.time()-began,**kw))
    try:
        report=run(json.loads(args.request.read_text(encoding='utf-8')),output,progress,lambda:(output/'stop.request').exists())
        atomic_json(output/'status.json',dict(state='finished',message='Lunar departure connected; independent two-body replay passed.',report=report))
    except InterruptedError:atomic_json(output/'status.json',dict(state='cancelled',message='Lunar study stopped. Original candidate unchanged; any best_so_far.json is retained.'))
    except Exception as exc:traceback.print_exc();atomic_json(output/'status.json',dict(state='failed',message=str(exc)));raise


if __name__=='__main__':main()
