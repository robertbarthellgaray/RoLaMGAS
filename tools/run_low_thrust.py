"""Run a local finite-thrust arc from an explicit JSON configuration.

python tools/run_low_thrust.py --config studies/low_thrust_prototype/example_config.json --output studies/my_sep_arc
Input states are geometric Sun-centered ECLIPJ2000, km and km/s; epoch is JD TDB.
No network, community sharing, AI, or instantaneous gap-closing burns are used.
"""
from pathlib import Path
import argparse,json,sys
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from low_thrust import ElectricVehicle,solve_arc
from ephemeris import atomic_json

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--config',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    c=json.loads(a.config.read_text(encoding='utf-8-sig'));out=a.output.resolve();out.mkdir(parents=True,exist_ok=True)
    if c.get('frame')!='Sun/ECLIPJ2000 geometric km km/s TDB':raise ValueError('Explicit geometric Sun/ECLIPJ2000 frame declaration required')
    if not np.isfinite(c['start_jd_tdb']):raise ValueError('Finite start JD required')
    r=solve_arc(c['start_state_km_kms'],c['target_state_km_kms'],c['duration_days'],ElectricVehicle(**c['vehicle']),
       windows=c.get('thrust_windows_days'),progress=lambda d:print(json.dumps(d),flush=True),**c.get('solver',{}))
    atomic_json(out/'input.json',c);atomic_json(out/'report.json',r['report'])
    atomic_json(out/'controls.json',dict(edges_days=r['edges'].tolist(),controls=r['controls'].tolist()))
    np.savetxt(out/'trajectory.csv',np.column_stack([c['start_jd_tdb']+r['times_days'],r['states_km_kms_kg']]),delimiter=',',comments='',
       header='jd_tdb,x_km,y_km,z_km,vx_kms,vy_kms,vz_kms,mass_kg,integrated_thrust_delta_v_kms')
    print(json.dumps(r['report'],indent=2),flush=True)
    print('Saved',out,flush=True)
    return 0 if r['report']['feasible'] else 2

if __name__=='__main__':sys.exit(main())
