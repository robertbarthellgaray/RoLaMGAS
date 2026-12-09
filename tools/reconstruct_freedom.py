"""Freedom-inspired finite-thrust Earth/Mars study, not an official NASA ephemeris.

Public NASA figures specify architecture and approximate years, not a complete
state history. Dates, xenon, bus load, shutdown day, efficiency/Isp are assumptions.
Only independently replayed connected arcs receive a trajectory file.
"""
from pathlib import Path
import argparse,json,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from ephemeris import Ephemerides,jd,atomic_json
from dynamics import lambert
from electric_propulsion import normalize_options,node_from_asymptotes,solve_plan

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--launch',default='2028-12-20');p.add_argument('--arrival',default='2029-11-10');p.add_argument('--c3',type=float);p.add_argument('--backend',default='gpu',choices=['cpu','gpu','auto']);p.add_argument('--iterations',type=int,default=90);p.add_argument('--cache',type=Path,default=Path('cache'));p.add_argument('--output',type=Path,default=Path('research/freedom_2028'));a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True)
    t0,t1=jd(a.launch),jd(a.arrival);ep=Ephemerides(a.cache,['Earth','Mars'],t0-60,t1+60,1.)
    s0,s1=ep.state('Earth',t0),ep.state('Mars',t1);va,vb=lambert(s0[:3],s1[:3],t1-t0,(0,True));departure=va-s0[3:]
    c3=a.c3 if a.c3 is not None else float(departure@departure)*.98
    departure*=np.sqrt(c3/(departure@departure))
    nodes=[node_from_asymptotes('Earth',t0,None,departure,ep,300.,'departure'),node_from_asymptotes('Mars',t1,vb-s1[3:],None,ep,500.,'arrival')]
    options=normalize_options(dict(vehicle_preset='freedom',compute_backend=a.backend,segment_days=20.,step_days=.125,maxiter=a.iterations,coast_days=2.,position_tolerance_km=10.,velocity_tolerance_mps=.5))
    assumptions=dict(sources=['https://www.nasa.gov/mission/space-reactor-1-freedom/','https://www.nasa.gov/general/nasa-locks-in-sr1-freedom-mission-architecture/'],source_values=dict(wet_mass_kg=12000,reactor_electrical_w=20000,solar_ppe_w=48000,thruster_module_w=12000),
        inferred_values=dict(launch=a.launch,first_mars_flyby=a.arrival,c3=c3,xenon_allowance_kg=1000,isp_s=2600,efficiency=.6,reactor_start_day=30,reactor_shutdown_day=120,number_active_thrusters=3),
        limitations='Public architecture study only. No official NASA departure vectors, thrust history, precise flyby dates, fuel budget or shutdown epoch are published here. This models the first Mars flyby; SkyFall separation/entry, later Mars encounters and reactor restart are not claimed reconstructed.')
    atomic_json(a.output/'source_assumptions.json',assumptions)
    plan=dict(name='SR-1 Freedom-inspired 2028 Mars transfer (assumed schedule)',sequence='EdvM',nodes=nodes,source_note=assumptions['limitations'])
    report=solve_plan(plan,options,a.output,ep,lambda **kw:print(json.dumps(kw),flush=True))
    print(json.dumps(dict(feasible=report['feasible'],c3=report['launch_c3_km2_s2'],fuel_kg=report['propellant_kg'],electric_dv_kms=report['integrated_thrust_delta_v_kms'],arrival_vinf_kms=report['arrival_vinf_kms'])),flush=True)
    if report['feasible']:
        warm=dict(nodes=nodes,warm_controls=[json.loads((a.output/'leg_01_controls.json').read_text())])
        seed=dict(id='freedom_mars_2028_study',name=plan['name'],sequence='EdvM',vehicle_preset='freedom',recommended_vehicle=options['vehicle'],source_vehicle=options['vehicle'],events=[dict(body=n['body'],jd_tdb=n['periapsis_jd_tdb']) for n in nodes],warm_plan=warm,launch_c3_km2_s2=c3,notes=assumptions['limitations'],sources=assumptions['sources'])
        atomic_json(a.output/'connected_seed.json',seed)

if __name__=='__main__':main()
