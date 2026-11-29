"""Reproducible bounded arrival-speed study using RoLaMGAS and its JPL cache.

No network uploads, no changes to source candidates, and no n-body claims.
Run with the RoLaMGAS virtual-environment Python. See --help.
"""
from pathlib import Path
import argparse, copy, json, os, sys, time
import numpy as np

ROOT=Path(os.environ.get('ROLAMGAS_SOURCE_ROOT',str(Path(__file__).resolve().parents[1]) if Path(__file__).parent.name=='tools' else r'D:\Import Actual\Traj\RoLaMGAS\.build\release-0.2.7'))
os.environ['ROLAMGAS_DATA_DIR']=str(Path(os.environ['LOCALAPPDATA'])/'RoLaMGAS')
sys.path.insert(0,str(ROOT))
from mission_search import get_ephemerides
from dynamics import Model, kepler
from ephemeris import AU, DAY, MU_SUN, calendar, Ephemerides
from community import record_variables
from cost_refinement import refine
from scipy.optimize import minimize
from functools import lru_cache

IDS=['6dc2ed0b9198e10b7c525cc3d695e5f621227b8e1d2a770564c4c55c6a4a3862',
     'd96fa7c4da048e3482b9c305c6a4096b6afb0fdcd575b173162ca816d6cfc7c2']

def elements(r,v):
    r=np.asarray(r);v=np.asarray(v);R=np.linalg.norm(r);h=np.cross(r,v)
    evec=np.cross(v,h)/MU_SUN-r/R;e=np.linalg.norm(evec)
    a=1/(2/R-v@v/MU_SUN)
    return dict(a_au=float(a/AU),e=float(e),q_au=float(a*(1-e)/AU),Q_au=float(a*(1+e)/AU),
                inclination_deg=float(np.degrees(np.arccos(np.clip(h[2]/np.linalg.norm(h),-1,1)))),
                period_years=float(2*np.pi*np.sqrt(a**3/MU_SUN)/DAY/365.25) if a>0 else None)

def diagnose(q):
    comet=np.asarray(q['events'][-1]['planet_state_km_kms']);r=comet[:3];vc=comet[3:]
    v=np.asarray(q['arrival_velocities_kms'][-1]);h=np.cross(r,vc);hp=np.cross(r,v)
    er=r/np.linalg.norm(r);en=h/np.linalg.norm(h);et=np.cross(en,er);dv=v-vc
    return dict(sequence=q['sequence'],launch=q['launch_date'],arrival=q['arrival_date'],
        c3=q['launch_c3_km2_s2'],dsm_kms=q['total_dsm_kms'],arrival_vinf_kms=q['arrival_vinf_kms'],
        cruise_plus_rendezvous_kms=q['total_dsm_kms']+q['arrival_vinf_kms'],years=q['duration_years'],
        spacecraft=elements(r,v),comet=elements(r,vc),
        relative_plane_deg=float(np.degrees(np.arccos(np.clip(h@hp/np.linalg.norm(h)/np.linalg.norm(hp),-1,1)))),
        relative_velocity_comet_RTN_kms=[float(dv@u) for u in (er,et,en)],
        max_flyby_mismatch_mps=q['max_vinf_mismatch_mps'],minimum_turn_margin_deg=q['min_turn_margin_deg'],
        flybys=[dict(body=f['body'],date=f['date'],altitude_km=f['conservative_equal_speed_altitude_km'],
                     speed_mismatch_mps=f['speed_mismatch_mps']) for f in q['flybys']])

def find_manifest(record):
    runs=Path(os.environ['LOCALAPPDATA'])/'RoLaMGAS'/'runs'
    for folder in sorted(runs.glob('20261127_*'),reverse=True):
        manifest=folder/'run_manifest.json'
        if not manifest.exists():continue
        m=json.loads(manifest.read_text(encoding='utf-8'))
        if not any(r['id']==record['sequence'] for r in m.get('routes',[])):continue
        for file in (folder/'candidates').glob('*.json'):
            if len(file.stem)!=12:continue
            q=json.loads(file.read_text(encoding='utf-8'))
            if q.get('sequence')==record['sequence'] and np.allclose(q['dates_jd_tdb'],record['dates_jd_tdb'],rtol=0,atol=1e-8):
                return m,next(r for r in m['routes'] if r['id']==record['sequence']),str(file)
    raise RuntimeError('Cannot locate original run for '+record['id'])

def rendezvous_refine(model,x,branches,iterations):
    """Minimize cruise impulses + ideal terminal velocity match, with hard caps.

    The final impulse cancels the full heliocentric relative velocity at 67P;
    finite comet gravity, close navigation, outgassing and finite burns are absent.
    Track every feasible iterate because SLSQP can finish outside a tight cap.
    """
    best=None;c=model.config
    @lru_cache(maxsize=4096)
    def evaluate(values):
        nonlocal best
        try:
            q=model.evaluate(np.asarray(values),branches)
            if model.accepted(q) and q['max_vinf_mismatch_mps']<.01:
                cost=q['total_dsm_kms']+q['arrival_vinf_kms']
                if best is None or cost<best[0]:best=(cost,q)
            return q
        except (ValueError,RuntimeError,AssertionError,OverflowError,ZeroDivisionError,FloatingPointError):return None
    def get(z):return evaluate(tuple(float(v) for v in z))
    def cost(z):
        q=get(z)
        return q['total_dsm_kms']+q['arrival_vinf_kms'] if q else 1e6
    def eq(z):
        q=get(z)
        return np.array([f['vinf_in_kms']-f['vinf_out_kms'] for f in q['flybys']]) if q else np.ones(model.n-2)*100
    def limits(z):
        q=get(z)
        if not q:return np.full(model.n-2+6,-1e3)
        return np.array([(f['turn_margin_deg']-.02)/10 for f in q['flybys']]+[
            c['max_dsm_kms']-q['total_dsm_kms'],c['max_single_dsm_kms']-q['max_single_dsm_kms'],
            c['max_years']-q['duration_years'],c['max_arrival_vinf_kms']-q['arrival_vinf_kms'],
            (q['launch_c3_km2_s2']-model.c3_minimum)/10,(model.c3_maximum-q['launch_c3_km2_s2'])/10])
    get(x)
    fit=minimize(cost,x,method='SLSQP',bounds=[(0,1)]*model.dimension,
        constraints=[dict(type='eq',fun=eq),dict(type='ineq',fun=limits)],
        options=dict(maxiter=iterations,ftol=1e-10,eps=1e-6))
    get(fit.x)
    if best is None:return None
    result=dict(best[1]);result['study_optimizer']=dict(objective='cruise DSM plus terminal relative-velocity cancellation',
        success=bool(fit.success),message=str(fit.message),iterations=int(fit.nit),evaluations=evaluate.cache_info().misses)
    return result

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--records',type=Path,default=Path(__file__).parent/'comet_upload_20261127'/'verified_online.json')
    parser.add_argument('--out',type=Path,default=ROOT/'studies'/'67p_rendezvous_20261128')
    parser.add_argument('--windows',type=float,nargs='*',default=[30,180,365])
    parser.add_argument('--iterations',type=int,default=160)
    parser.add_argument('--diagnose-only',action='store_true')
    parser.add_argument('--terminal-dsm',action='store_true',help='Add a charged final-leg DSM and minimize DSM + rendezvous burn')
    parser.add_argument('--extra-assist-dsm',action='store_true',help='Also test a paid DSM before the final Earth assist')
    parser.add_argument('--inputs',type=Path,help='Saved study inputs; avoids scanning the original runs')
    parser.add_argument('--cache',type=Path,help='Override the JPL vector cache location')
    args=parser.parse_args();args.out.mkdir(parents=True,exist_ok=True)
    input_path=args.inputs or args.out/'inputs.json'
    saved_inputs=json.loads(input_path.read_text(encoding='utf-8')) if input_path.exists() else {}
    records={r['id']:r for r in json.loads(args.records.read_text(encoding='utf-8'))} if not saved_inputs else {k:v['record'] for k,v in saved_inputs.items()}
    summaries=[]
    for rid in IDS:
        record=records[rid]
        if rid in saved_inputs:
            item=saved_inputs[rid];manifest=dict(config=item['config']);route=item['route'];source=item['source']
        else:
            manifest,route,source=find_manifest(record)
            saved_inputs[rid]=dict(record=record,config=manifest['config'],route=route,source=source)
            input_path.write_text(json.dumps(saved_inputs,indent=2),encoding='utf-8')
        config=copy.deepcopy(manifest['config'])
        if args.cache:config['cache']=str(args.cache)
        ep=get_ephemerides(config,[route]);model=Model(route,config,ep)
        x,branches=record_variables(record,model);q=model.evaluate(x,branches)
        assert abs(q['arrival_vinf_kms']-record['metrics']['arrival_vinf_kms'])<1e-5
        assert model.accepted(q),'Original failed fresh evaluation'
        q['id']=rid[:12]
        before=diagnose(q);print(json.dumps(dict(id=rid,source=source,limits={k:config[k] for k in ('min_c3','max_c3','max_dsm_kms','max_single_dsm_kms','max_years')},before=before)),flush=True)
        entry=dict(id=rid,source=source,before=before,trials=[])
        (args.out/(rid[:12]+'_original.json')).write_text(json.dumps(q,indent=2),encoding='utf-8')
        best=q
        if not args.diagnose_only:
            for half in args.windows:
                c=copy.deepcopy(config);dates=np.array(record['dates_jd_tdb'])
                windows=[[float(t-min(half,.4*min(np.diff(dates[max(0,i-1):min(len(dates),i+2)])))),
                          float(t+min(half,.4*min(np.diff(dates[max(0,i-1):min(len(dates),i+2)]))))] for i,t in enumerate(dates)]
                c['event_windows_jd']=windows;c['launch_jd']=windows[0];c['arrival_window_jd']=None;c['prefer_outbound_encounters']=False
                # Keep original limits; only explore encounter dates, not larger burns/C3.
                try:
                    wider=Ephemerides(c['cache'],route['bodies'],windows[0][0],windows[-1][1],c['max_ephemeris_step_days'])
                    mod=Model(route,c,wider);seed=copy.deepcopy(record)
                    if best is not q:
                        seed['dates_jd_tdb']=best['dates_jd_tdb']
                        seed['dsm_controls']=[dict(leg_index=leg,fraction=.1+.8*best['x'][mod.n+4*j],departure_offset_kms=((np.array(best['x'][mod.n+4*j+1:mod.n+4*j+4])*2-1)*c['dsm_velocity_box_kms']).tolist()) for j,leg in enumerate(mod.dsm_legs)]
                    xx,bb=record_variables(seed,mod)
                    print(f"REFINE {rid[:12]} +/-{half:g} days",flush=True);start=time.perf_counter()
                    result=refine(mod,xx,bb,'arrival',args.iterations)
                    accepted=bool(result is not None and mod.accepted(result))
                    trial=dict(half_window_days=half,elapsed_seconds=time.perf_counter()-start,accepted=accepted)
                    if result is not None:
                        trial.update(diagnostics=diagnose(result),optimizer=result.get('cost_refinement'))
                        result['id']=rid[:12]+'_arrival_'+str(int(half))
                        (args.out/(result['id']+'.json')).write_text(json.dumps(result,indent=2),encoding='utf-8')
                        if accepted and result['arrival_vinf_kms']<best['arrival_vinf_kms']:best=result
                    entry['trials'].append(trial);print(json.dumps(trial),flush=True)
                except (ValueError,RuntimeError) as exc:
                    entry['trials'].append(dict(half_window_days=half,error=str(exc)));print(f'SKIP: {exc}',flush=True)
                (args.out/'progress.json').write_text(json.dumps(summaries+[entry],indent=2),encoding='utf-8')
        if args.terminal_dsm:
            dates=np.array(record['dates_jd_tdb']);half=365.
            c=copy.deepcopy(config);c['event_windows_jd']=[[float(t-min(half,.4*min(np.diff(dates[max(0,i-1):min(len(dates),i+2)])))),float(t+min(half,.4*min(np.diff(dates[max(0,i-1):min(len(dates),i+2)]))))] for i,t in enumerate(dates)]
            c['launch_jd']=c['event_windows_jd'][0];c['arrival_window_jd']=None;c['prefer_outbound_encounters']=False
            rr=copy.deepcopy(route);rr['id']=route['id'][:-1]+'dvX';rr['dsm_legs']=sorted(set(rr.get('dsm_legs',[])+[len(dates)-2]))
            wider=Ephemerides(c['cache'],rr['bodies'],c['event_windows_jd'][0][0],c['event_windows_jd'][-1][1],c['max_ephemeris_step_days']);mod=Model(rr,c,wider)
            entry['terminal_dsm_trials']=[];terminal_best=None
            for fraction in (.2,.5,.8):
                seed=copy.deepcopy(record);seed['sequence']=rr['id'];seed['dsm_controls'].append(dict(leg_index=len(dates)-2,fraction=fraction,departure_offset_kms=[0.,0.,0.]))
                xx,bb=record_variables(seed,mod);print(f'TERMINAL DSM {rid[:12]} fraction {fraction}',flush=True);start=time.perf_counter()
                result=rendezvous_refine(mod,xx,bb,max(args.iterations,300))
                trial=dict(fraction=fraction,elapsed_seconds=time.perf_counter()-start,accepted=result is not None)
                if result is not None:
                    trial.update(diagnostics=diagnose(result),optimizer=result['study_optimizer']);result['id']=rid[:12]+'_terminal_'+str(fraction)
                    (args.out/(result['id']+'.json')).write_text(json.dumps(result,indent=2),encoding='utf-8')
                    if terminal_best is None or result['total_dsm_kms']+result['arrival_vinf_kms']<terminal_best['total_dsm_kms']+terminal_best['arrival_vinf_kms']:terminal_best=result
                entry['terminal_dsm_trials'].append(trial);print(json.dumps(trial),flush=True)
                (args.out/'progress.json').write_text(json.dumps(summaries+[entry],indent=2),encoding='utf-8')
            if terminal_best is not None:
                entry['best_terminal_dsm']=diagnose(terminal_best)
                (args.out/(rid[:12]+'_terminal_best.json')).write_text(json.dumps(terminal_best,indent=2),encoding='utf-8')
            if args.extra_assist_dsm and len(dates)>3 and terminal_best is not None:
                extra=len(dates)-3;rr2=copy.deepcopy(rr);rr2['dsm_legs']=sorted(set(rr['dsm_legs']+[extra]));rr2['id']='EVEdvEdvX'
                mod2=Model(rr2,c,wider);entry['extra_assist_dsm_trials']=[];extra_best=None
                for fraction in (.3,.6,.85):
                    seed=copy.deepcopy(record);seed['sequence']=rr2['id'];seed['dates_jd_tdb']=terminal_best['dates_jd_tdb']
                    seed['dsm_controls']=[dict(leg_index=extra,fraction=fraction,departure_offset_kms=[0.,0.,0.])]
                    for j,leg in enumerate(rr['dsm_legs']):
                        k=mod.n+4*j
                        seed['dsm_controls'].append(dict(leg_index=leg,fraction=.1+.8*terminal_best['x'][k],departure_offset_kms=((np.asarray(terminal_best['x'][k+1:k+4])*2-1)*c['dsm_velocity_box_kms']).tolist()))
                    xx,bb=record_variables(seed,mod2);print(f'EXTRA ASSIST DSM {rid[:12]} fraction {fraction}',flush=True);start=time.perf_counter()
                    result=rendezvous_refine(mod2,xx,bb,500);trial=dict(fraction=fraction,elapsed_seconds=time.perf_counter()-start,accepted=result is not None)
                    if result is not None:
                        result['id']=rid[:12]+'_extra_'+str(fraction);trial.update(diagnostics=diagnose(result),optimizer=result['study_optimizer'])
                        (args.out/(result['id']+'.json')).write_text(json.dumps(result,indent=2),encoding='utf-8')
                        if extra_best is None or result['total_dsm_kms']+result['arrival_vinf_kms']<extra_best['total_dsm_kms']+extra_best['arrival_vinf_kms']:extra_best=result
                    entry['extra_assist_dsm_trials'].append(trial);print(json.dumps(trial),flush=True)
                if extra_best is not None:
                    entry['best_extra_assist_dsm']=diagnose(extra_best)
                    (args.out/(rid[:12]+'_extra_best.json')).write_text(json.dumps(extra_best,indent=2),encoding='utf-8')
        entry['best']=diagnose(best)
        (args.out/(rid[:12]+'_best.json')).write_text(json.dumps(best,indent=2),encoding='utf-8')
        summaries.append(entry)
    (args.out/'summary.json').write_text(json.dumps(summaries,indent=2),encoding='utf-8')
    print('Saved '+str(args.out),flush=True)

if __name__=='__main__':main()
