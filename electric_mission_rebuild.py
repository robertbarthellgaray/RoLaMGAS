"""Rebuild electric mission-inspired cruise seeds with Horizons reference vectors.

python electric_mission_rebuild.py --mission psyche --cache <folder> --output <folder>
The flight spacecraft is an initial guess, not a substituted solver result.
Only independently connected output is exportable. Capture/asteroid gravity,
staging, flown throttle schedules and exact spacecraft engineering are excluded.
"""
import bootstrap  # noqa: F401
from pathlib import Path
from dataclasses import asdict
import argparse,json,math,time
import numpy as np
from scipy.optimize import minimize_scalar
from ephemeris import Ephemerides,fetch,jd,calendar,atomic_json,DAY,JD0,MU_SUN
from horizons_targets import register_target,resolve
from electric_propulsion import prepare_ephemerides,node_from_osculating,node_from_peri,node_from_asymptotes,normalize_options,allowed_thrust_windows,solve_plan,preset_options,unit
from low_thrust import ElectricVehicle,grid,thrust_capacity

MISSIONS={
 'dawn':dict(name='Dawn-inspired Earth–Mars–Vesta cruise',spacecraft='-203',launch='2007-09-27T11:34:00',mars='2009-02-17',arrival='2011-07-16',target='4 Vesta',radius=262.7,
    vehicle=dict(initial_mass_kg=1217.7,minimum_mass_kg=792.7,thrust_limit_n=.091,isp_s=3100.,array_power_1au_w=10000.,array_power_cap_w=3000.,bus_power_w=500.,minimum_ep_power_w=200.,minimum_solar_radius_au=.8),
    sources=['https://science.nasa.gov/mission/dawn/objectives/','https://science.nasa.gov/mission/dawn/technology/spacecraft/','https://www.jpl.nasa.gov/missions/dawn/']),
 'psyche':dict(name='Psyche-inspired Earth–Mars–Psyche cruise',spacecraft='-255',launch='2023-10-13T14:19:00',mars='2026-05-15',arrival='2029-08-01',target='16 Psyche',radius=112.5,
    vehicle=dict(initial_mass_kg=2747.,minimum_mass_kg=1662.,thrust_limit_n=.24,isp_s=1800.,array_power_1au_w=21000.,array_power_cap_w=5000.,bus_power_w=500.,minimum_ep_power_w=200.,minimum_solar_radius_au=.8),
    sources=['https://science.nasa.gov/mission/psyche/spacecraft/','https://www.nasa.gov/missions/psyche-mission/nasas-psyche-mission-aces-mars-flyby-targets-metal-rich-asteroid/','https://www.nasa.gov/wp-content/uploads/2023/11/lsp-heo-nac-briefing-2023-final.pdf']),
}


def cached(cache,body,start,end,step):
    try:return Ephemerides(cache,[body],start,end,step,mercury_fine=False)
    except ValueError:fetch(cache,body,start,end,step);return Ephemerides(cache,[body],start,end,step,mercury_fine=False)


def build(mission,cache,output,backend='auto',maxiter=24):
    output=Path(output);output.mkdir(parents=True,exist_ok=True);cache=Path(cache);cache.mkdir(parents=True,exist_ok=True)
    started=time.monotonic()
    def progress(**data):
        atomic_json(output/'status.json',dict(state='running',elapsed_seconds=time.monotonic()-started,**data));print(json.dumps(data),flush=True)
    if mission=='bepicolombo':
        from electric_seeds import preset_plan
        options=preset_options(dict(compute_backend=backend,maxiter=maxiter),'bepicolombo_full_cruise')
        plan,ep,options=preset_plan('bepicolombo_full_cruise',cache,options,progress)
        report=solve_plan(plan,options,output,ep,progress)
        return report
    spec=MISSIONS[mission];launch=jd(spec['launch']);date=jd(spec['mars']);arrival=jd(spec['arrival'])
    target=dict(name=spec['target'].split(' ',1)[1],id='2000004' if mission=='dawn' else '2000016',command='2000004' if mission=='dawn' else '2000016',kind='horizons_object',source='JPL Horizons precomputed mission-target identity',effective_radius_km=spec['radius'])
    if mission=='psyche':target=resolve('16')
    register_target(target)
    spacecraft=spec['name'].split('-')[0]+' JPL reference'
    register_target(dict(name=spacecraft,id=spec['spacecraft'],command=spec['spacecraft'],kind='horizons_object'))
    progress(message='Loading geometric JPL spacecraft/planet reference vectors')
    ep=prepare_ephemerides(cache,['Earth','Mars',target['name']],launch-20,arrival+30,progress)
    sc=cached(cache,spacecraft,launch+2,arrival+1,1.)
    near=cached(cache,spacecraft,date-2,date+2,1/288)
    fit=minimize_scalar(lambda t:np.linalg.norm(near.state(spacecraft,t)[:3]-ep.state('Mars',t)[:3]),bounds=(date-1,date+1),method='bounded',options=dict(xatol=1e-9))
    earth_date=launch+2
    first=node_from_osculating('Earth',earth_date,sc.state(spacecraft,earth_date)-ep.state('Earth',earth_date),ep,'departure')
    if first['altitude_km']<200:
        radius=6378.1363+200.;first=node_from_peri('Earth',first['periapsis_jd_tdb'],unit(first['peri_r_km'])*radius,
            unit(first['peri_v_kms'])*math.sqrt(first['vinf_kms']**2+2*398600.435507/radius),ep,'departure')
    second=node_from_osculating('Mars',float(fit.x),near.state(spacecraft,float(fit.x))-ep.state('Mars',float(fit.x)),ep,'flyby')
    relative=sc.state(spacecraft,arrival)-ep.state(target['name'],arrival)
    incoming=unit(relative[3:])*max(.05,float(np.linalg.norm(relative[3:])))
    final=node_from_asymptotes(target['name'],arrival,incoming,None,ep,1000.,'arrival')
    nodes=[first,second,final];vehicle=ElectricVehicle(**spec['vehicle'])
    options=normalize_options(dict(vehicle_preset='probe',vehicle=asdict(vehicle),target_object=target,method='fixed',segment_days=25,coast_days=2,compute_backend=backend,maxiter=maxiter))
    warm=[];spline=sc.splines[spacecraft];full_length=arrival-launch
    for i,(left,right) in enumerate(zip(nodes,nodes[1:])):
        duration=right['entry_jd_tdb']-left['exit_jd_tdb'];windows=allowed_thrust_windows(options,left,right,i);edges,active=grid(duration,windows,25.)
        commands=[]
        for a,b,enabled in zip(edges[:-1],edges[1:],active):
            if not enabled:commands.append([0.,0.,0.]);continue
            t=left['exit_jd_tdb']+(a+b)/2;seconds=(t-JD0)*DAY;y=sc.state(spacecraft,t);r=y[:3]
            acceleration=spline(seconds,2)+MU_SUN*r/np.linalg.norm(r)**3
            mass=vehicle.initial_mass_kg-.65*(vehicle.initial_mass_kg-vehicle.minimum_mass_kg)*(t-launch)/full_length
            force=float(thrust_capacity(np.linalg.norm(r)/149597870.7,t-launch,vehicle.vector()))
            u=acceleration*1000*mass/max(1e-9,force);u/=max(1.,np.linalg.norm(u)/.98);commands.append(u.tolist())
        warm.append(dict(edges_days=edges.tolist(),controls=commands))
    plan=dict(name=spec['name'],sequence='EdvMdvX',nodes=nodes,warm_controls=warm,target_object=target,
        source_note='JPL spacecraft ephemeris initializes nodes and controls; the finite-thrust integrator independently solves/replays the cruise. Terminal target is a 1000 km geometric approach, not real asteroid capture. Psyche arrival day is an assumed day within the published August 2029 month. Hardware power cap, duty cycle and efficiency are surrogate assumptions.',sources=spec['sources'])
    saved=output/'mission_seed.json'
    if saved.is_file():
        previous=json.loads(saved.read_text(encoding='utf-8'))
        old=previous.get('warm_plan',{})
        if len(old.get('warm_controls',[]))==len(nodes)-1 and [n['body'] for n in old.get('nodes',[])]==[n['body'] for n in nodes]:
            plan['warm_controls']=old['warm_controls'];progress(message='Resuming the previous optimized controls; every arc will be replayed')
    atomic_json(output/'reference_plan.json',plan)
    report=solve_plan(plan,options,output,ep,progress)
    controls=[json.loads((output/f'leg_{i+1:02d}_controls.json').read_text(encoding='utf-8')) for i in range(2)]
    seed=dict(id=mission+'_historical_sep',name=spec['name']+(' · connected surrogate' if report['feasible'] else ' · starting guess, not yet connected'),sequence=plan['sequence'],vehicle_preset='probe',
        recommended_vehicle=asdict(vehicle),source_vehicle=asdict(vehicle),recommended_method='fixed',target_object=target,
        events=[dict(body=n['body'],jd_tdb=n['periapsis_jd_tdb']) for n in nodes],launch_c3_km2_s2=report['launch_c3_km2_s2'],
        warm_plan=dict(nodes=nodes,warm_controls=controls),sources=spec['sources'],notes=plan['source_note'],
        validation_status='connected_within_reduced_model' if report['feasible'] else 'initial_guess_only',reference_result={k:report[k] for k in ('feasible','propellant_kg','arrival_vinf_kms','launch_c3_km2_s2')})
    atomic_json(output/'mission_seed.json',seed)
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--mission',choices=['bepicolombo',*MISSIONS],required=True);p.add_argument('--cache',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--backend',choices=['auto','cpu','gpu'],default='auto');p.add_argument('--maxiter',type=int,default=24)
    args=p.parse_args()
    try:report=build(args.mission,args.cache,args.output,args.backend,args.maxiter)
    except (ValueError,RuntimeError,OSError) as exc:
        args.output.mkdir(parents=True,exist_ok=True)
        atomic_json(args.output/'status.json',dict(state='failed',feasible=False,message=str(exc)))
        raise SystemExit(str(exc))
    print(json.dumps(dict(feasible=report['feasible'],propellant_kg=report['propellant_kg'],arrival_vinf_kms=report['arrival_vinf_kms'])),flush=True)


if __name__=='__main__':main()
