"""Independent Earth/Mars/Ceres finite-thrust reconstruction of Fig.2-1.

Source: NASA/JPL Exploration of Ceres Habitability decadal study (2020).
Reported dates, masses, 27.5 kW array and two NEXT engines are retained.
Thrust directions, fixed Isp/efficiency/bus load and 1000 km final hyperbola are
model assumptions. Full low-thrust source control history is not published.
"""
from pathlib import Path
import argparse,json,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from dynamics import lambert
from ephemeris import Ephemerides,jd,atomic_json
from horizons_targets import register_target
from electric_propulsion import normalize_options,node_from_asymptotes,solve_plan,unit

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--iterations',type=int,default=100);a=parser.parse_args();out=Path('research/ceres_sep');target=json.loads((out/'target.json').read_text());register_target(target)
    dates=[jd(d) for d in ['2030-12-20','2031-08-13','2037-04-07']];bodies=['Earth','Mars',target['name']]
    ep=Ephemerides('cache',bodies,dates[0]-20,dates[-1]+60,1.);s=[ep.state(b,t) for b,t in zip(bodies,dates)];arcs=[lambert(x[:3],y[:3],b-a,(0,True)) for x,y,a,b in zip(s,s[1:],dates,dates[1:])]
    dep=unit(arcs[0][0]-s[0][3:])*3.67;incoming=unit(arcs[0][1]-s[1][3:])*4.85;outgoing=unit(arcs[1][0]-s[1][3:])*4.85
    nodes=[node_from_asymptotes('Earth',dates[0],None,dep,ep,300.,'departure'),node_from_asymptotes('Mars',dates[1],incoming,outgoing,ep,500.,'flyby'),node_from_asymptotes(bodies[-1],dates[-1],unit(arcs[-1][1]-s[-1][3:])*.05,None,ep,1000.,'arrival')]
    vehicle=dict(initial_mass_kg=4663.5,minimum_mass_kg=3343.5,thrust_limit_n=.472,isp_s=4190.,efficiency=.65,array_power_1au_w=27500.,array_power_cap_w=14500.,bus_power_w=500.,minimum_ep_power_w=500.,duty_cycle=.9,minimum_solar_radius_au=.8)
    options=normalize_options(dict(vehicle_preset='flagship',vehicle=vehicle,compute_backend='gpu',segment_days=60,step_days=.25,maxiter=a.iterations,position_tolerance_km=10.,velocity_tolerance_mps=.5));options['target_object']=target
    plan=dict(name='Ceres Habitability 2030 Mars-assist SEP reconstruction attempt',sequence='EdvMdvX',nodes=nodes,source_note=__doc__)
    atomic_json(out/'source_reference.json',dict(sources=['https://science.nasa.gov/wp-content/uploads/2023/11/exploration-of-ceres-habitability.pdf'],dates=['2030-12-20','2031-08-13','2037-04-07'],reported_c3=13.4,reported_mars_altitude_km=500,reported_mars_vinf_kms=4.85,reported_arrival_vinf_kms=0.,reported_masses_kg=[4663.5,4594.4,3391.0],reported_xenon_allocation_kg=1320,reported_solar_array_w=27500,assumptions='Isp 4190 s, efficiency 0.65, bus 500 W, 90% duty, 14.5 kW thruster input cap; 0.05 km/s finite approach instead of captured orbit. No chemical landing or return included.'))
    report=solve_plan(plan,options,out,ep,lambda **kw:print(json.dumps(kw),flush=True));print('CONNECTED',report['feasible'],flush=True)
    if report['feasible']:
        seed=dict(id='ceres_habitability_2030',name=plan['name'].replace(' attempt',''),sequence=plan['sequence'],vehicle_preset='flagship',recommended_vehicle=options['vehicle'],source_vehicle=options['vehicle'],target_object=target,events=[dict(body=n['body'],jd_tdb=n['periapsis_jd_tdb']) for n in nodes],warm_plan=dict(nodes=nodes,warm_controls=[json.loads((out/f'leg_{i+1:02d}_controls.json').read_text()) for i in range(2)]),launch_c3_km2_s2=13.4689,notes=plan['source_note'],sources=['https://science.nasa.gov/wp-content/uploads/2023/11/exploration-of-ceres-habitability.pdf'])
        atomic_json(out/'connected_seed.json',seed)

if __name__=='__main__':main()
