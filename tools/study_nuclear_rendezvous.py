"""Independent NEP launch-window search, with braking and a capture-burn budget.

Example:
  python tools/study_nuclear_rendezvous.py --target Pluto --launch 2030-01-01
      --years 14 --c3 30 --backend gpu --output studies/nep_pluto

Only independently connected arcs receive trajectory.xyzv. Capture is estimated
and not applied; a failed local search does not prove a mission impossible.
"""
from pathlib import Path
import argparse,json,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from electric_search import normalize_search,run_search
from horizons_targets import resolve,pluto_identity


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--target',default='Pluto');p.add_argument('--launch',default='2030-01-01');p.add_argument('--launch-end')
    p.add_argument('--years',type=float,default=14);p.add_argument('--c3',type=float,default=30)
    p.add_argument('--mass',type=float,default=10000);p.add_argument('--xenon',type=float,default=5000)
    p.add_argument('--arrival-vinf',type=float,default=.5);p.add_argument('--capture-mps',type=float,default=500)
    p.add_argument('--altitude',type=float,default=1000);p.add_argument('--attempts',type=int,default=4)
    p.add_argument('--iterations',type=int,default=90);p.add_argument('--backend',choices=['auto','gpu','cpu'],default='auto')
    p.add_argument('--direct-years',type=float,help='Isolate one direct NEP braking guess, e.g. 12')
    p.add_argument('--cache',type=Path,default=Path('cache'));p.add_argument('--output',required=True,type=Path)
    a=p.parse_args();target=pluto_identity() if a.target.lower()=='pluto' else resolve(a.target,a.launch)
    if target.get('ambiguous'):raise ValueError('Ambiguous Horizons identity; use a resolved designation')
    search=dict(target_object=target,launch_start=a.launch,launch_end=a.launch_end or a.launch,launch_c3=a.c3,
        wet_mass_kg=a.mass,xenon_mass_kg=a.xenon,reference_vehicle='nep_explorer',spacecraft_mode='fixed_hardware',
        arrival_goal='capture',max_capture_dv_kms=a.capture_mps/1000,arrival_altitude_km=a.altitude,
        max_arrival_vinf_kms=a.arrival_vinf,max_flight_years=a.years,max_attempts=a.attempts,
        compute_backend=a.backend,search_iterations=a.iterations,polish_iterations=40,objective='vinf',steering_terms=8)
    if a.direct_years:search['seed_id']=f"nep_direct_{target['id']}_{a.direct_years:g}y"
    options=dict(vehicle_preset='nep_explorer',segment_days=45,step_days=.5,maxiter=100)
    rows=run_search(search,options,a.output,a.cache,lambda **data:print(json.dumps(data),flush=True))
    print(json.dumps(dict(connected=len(rows),candidates=rows),indent=2))


if __name__=='__main__':main()
