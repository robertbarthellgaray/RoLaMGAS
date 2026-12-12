"""Standalone GUI worker for a finite moon assist followed by another target."""
import argparse,json,math,subprocess,time,traceback
from pathlib import Path
import numpy as np
from ephemeris import BODIES,Ephemerides,jd,atomic_json,fetch,calendar
from horizons_targets import register_target
from moon_targets import parent_parameters,register_parent,target_options
from moon_flyby_bridge import BridgeSystem,unit,solve_bridge,sample_bridge
from moon_targeting import finite_source,write_states
from app_paths import worker_command,RESOURCE_ROOT

def run(request,output,progress,cancel):
    if request.get('selected_moon_folder'):
        from moon_onward import run as onward
        return onward(request,output,progress,cancel)
    q=json.loads(Path(request['candidate_file']).read_text(encoding='utf-8'));parent_name=request['parent'];register_parent(parent_name)
    moon=next(m for m in target_options(parent_name) if m['id']==request['moon_id']);register_target(dict(name=moon['name'],id=moon['id'],command=moon['id'],kind='natural_satellite',parent_body=parent_name))
    target=request.get('target_object');target_name=target['name'] if target else request['body']
    if target:register_target(target)
    baseline=Path(request['baseline_folder'])
    report_path=baseline/'integration_report.json'
    if not report_path.exists():
        baseline.mkdir(parents=True,exist_ok=True);progress('Building the continuous finite-radius source cruise…')
        with (baseline/'bridge_source.log').open('w',encoding='utf-8') as log:
            process=subprocess.Popen(worker_command('integrate_export','--candidate',request['candidate_file'],'--config',request['config_file'],'--output',str(baseline),'--refine-patches','--patch-epoch-shift-days','2'),stdout=log,stderr=log,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            try:
                while process.poll() is None:
                    if cancel():raise InterruptedError('Moon bridge cancelled')
                    time.sleep(.3)
            finally:
                if process.poll() is None:process.terminate();process.wait(timeout=10)
            if process.returncode:raise ValueError('Finite source export failed; inspect bridge_source.log')
    baseline_report=json.loads(report_path.read_text(encoding='utf-8'));segment,source_rows,_=finite_source(baseline/'trajectory.xyzv',baseline_report)
    encounter=jd(request['moon_date']) if request.get('moon_date') else q['dates_jd_tdb'][-1];arrival=jd(request['arrival_date']);window=request['arrival_window_days'];cache=request['cache'];mu,radius=parent_parameters(parent_name)[1:3]
    def prepare(body,start,end,step=1.,center=10):
        try:return Ephemerides(cache,[body],start,end,step,mercury_fine=False,center_id=center)
        except ValueError:
            progress('Downloading JPL '+body+' vectors for this bridge…');fetch(cache,body,start,end,step,center_id=center)
            return Ephemerides(cache,[body],start,end,step,mercury_fine=False,center_id=center)
    pe=prepare(parent_name,segment['start_jd']-2,encounter+365);me=prepare(moon['name'],encounter-3,encounter+3,min(.02,moon.get('step_days',.02)*4),int(parent_parameters(parent_name)[0]));te=prepare(target_name,arrival-window-2,arrival+window+2)
    parent=lambda t:pe.state(parent_name,t);satellite=lambda t:me.state(moon['name'],t);destination=lambda t:te.state(target_name,t)
    system=BridgeSystem(mu,radius,moon['gm'],moon['radius_km']);relative=unit(q['arrival_vinf_vector_kms'])*math.sqrt(q['arrival_vinf_kms']**2+2*mu/np.linalg.norm(satellite(encounter)[:3]))-satellite(encounter)[3:];vhat=unit(relative);basis=unit(np.cross(vhat,[0.,0.,1.]));other=np.cross(vhat,basis);best=None
    seed_file=RESOURCE_ROOT/'departure_seeds/moon_bridge_studies.json';seeds=json.loads(seed_file.read_text(encoding='utf-8')).get('missions',[]) if seed_file.exists() else []
    matched=next((m for m in seeds if m['parent']==parent_name and m['moon_id']==moon['id'] and str(m['target_object']['id'])==str((target or {}).get('id')) and abs(m['encounter_jd_tdb']-encounter)<30 and abs(m['arrival_jd_tdb']-arrival)<365),None)
    offset=np.asarray((matched or {}).get('target_approach_offset_km',[10000.,0.,0.]),float)
    if target_name in BODIES:offset=unit(offset)*(BODIES[target_name][2]+BODIES[target_name][3])
    def destination(t):
        y=te.state(target_name,t).copy();y[:3]+=offset;return y
    for trial in range(6):
        if cancel():raise InterruptedError('Moon bridge cancelled')
        beta=2*math.pi*trial/6;rhat=basis*math.cos(beta)+other*math.sin(beta);lon=math.atan2(rhat[1],rhat[0]);lat=math.asin(rhat[2]);east=np.array([-math.sin(lon),math.cos(lon),0.]);north=np.cross(rhat,east)
        guess=[0.,lon,lat,math.atan2(vhat@north,vhat@east),np.linalg.norm(relative),0.,.15]
        if trial==0 and matched:
            guess=list(matched['controls']);guess[0]=matched['encounter_jd_tdb']-encounter;guess[5]=matched['arrival_jd_tdb']-arrival
        progress(f'Targeting {moon["name"]} → {target_name}; orientation {trial+1}/6…')
        try:
            result=solve_bridge(segment,encounter,arrival,request['altitude_km'],parent,satellite,destination,system,guess,arrival_window_days=window,correction_limit_kms=request['max_added_mps']/1000,progress=lambda **k:progress('Matching incoming and outgoing SOI velocities…',**k),cancel=cancel)
            score=np.linalg.norm(result['boundary_velocity_residual_kms'])
            if best is None or score<best[0]:best=(score,result)
            if result['feasible']:break
        except (ValueError,RuntimeError) as exc:progress('Orientation did not connect: '+str(exc))
    if best is None or not best[1]['feasible']:raise ValueError('No continuous moon-to-target bridge found within these dates and correction cap. Earlier trajectory is unchanged.')
    result=best[1];progress('Independently integrating and sampling the connected moon bridge…');rows,audit=sample_bridge(result,source_rows,parent,satellite,system)
    if not audit['passed']:raise ValueError('Independent finite bridge replay failed')
    write_states(output/'trajectory.xyzv',rows);write_states(output/'trajectory.csv',rows,True)
    result.update(audit=audit,source_candidate_id=q['id'],parent_body=parent_name,moon_body=moon['name'],next_target=target_name,moon_altitude_km=request['altitude_km'],target_date=calendar(result['next_arrival']),source_onboard_dv_kms=baseline_report.get('total_onboard_delta_v_kms'),source_cruise_preserved_until_jd_tdb=result['burn_date'],target_approach_offset_km=offset.tolist(),note='Earlier source cruise preserved to the explicit correction; inbound planet and moon geometry is re-targeted. The next target has a finite-offset approach. Use a separate capture study for orbit insertion; small-body surface clearance is not modeled.')
    result=json.loads(json.dumps(result,default=lambda x:x.tolist() if isinstance(x,np.ndarray) else x.item()));atomic_json(output/'bridge_report.json',result)
    return dict(correction_mps=result['correction_kms']*1000,moon=moon['name'],target=target_name,date=result['target_date'],audit=audit)

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--request',required=True,type=Path);args=parser.parse_args();output=args.request.parent;request=json.loads(args.request.read_text(encoding='utf-8'));started=time.time()
    def progress(message,**kw):atomic_json(output/'status.json',dict(state='running',message=message,elapsed_seconds=time.time()-started,**kw))
    try:
        report=run(request,output,progress,lambda:(output/'stop.request').exists());atomic_json(output/'status.json',dict(state='finished',kind='moon_flyby_bridge',message='Moon assist and onward cruise connected; CSV/XYZV ready.',report=report))
    except InterruptedError:atomic_json(output/'status.json',dict(state='cancelled',message='Moon bridge cancelled; earlier cruise unchanged.'))
    except Exception as exc:traceback.print_exc();atomic_json(output/'status.json',dict(state='failed',message=str(exc)));raise

if __name__=='__main__':main()
