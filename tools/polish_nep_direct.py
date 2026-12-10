"""Optional CasADi/IPOPT initialization for a direct NEP braking trajectory.

python tools/polish_nep_direct.py --target Pluto --launch 2030-06-01 --years 12
    --output research/nep_pluto_collocation

Requires casadi (research dependency only). Independent DOP853 replay is the
acceptance authority. No optimizer transcription states become a trajectory.
"""
from pathlib import Path
import argparse,json,sys,time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
import casadi as ca
from scipy.interpolate import CubicHermiteSpline
from ephemeris import AU,DAY,MU_SUN,atomic_json,jd
from horizons_targets import pluto_identity,resolve
from electric_propulsion import prepare_ephemerides,normalize_options,solve_plan
from electric_search import normalize_search,arrival_speed_limit
from electric_nep_seeds import seeds,materialize
from low_thrust import ElectricVehicle


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--target',default='Pluto');p.add_argument('--launch',default='2030-06-01')
    p.add_argument('--years',type=float,default=12);p.add_argument('--c3',type=float,default=30)
    p.add_argument('--segments',type=int,default=100);p.add_argument('--iterations',type=int,default=500)
    p.add_argument('--mass',type=float,default=10000);p.add_argument('--xenon',type=float,default=5000)
    p.add_argument('--warm-plan',type=Path,help='Previous finite-thrust plan; controls are only an initial guess')
    p.add_argument('--cache',type=Path,default=Path('cache'));p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();out=a.output;out.mkdir(parents=True,exist_ok=True)
    descriptor=pluto_identity() if a.target.lower()=='pluto' else resolve(a.target,a.launch)
    options=normalize_options(dict(vehicle_preset='nep_explorer',vehicle=dict(initial_mass_kg=a.mass,minimum_mass_kg=a.mass-a.xenon),method='fixed',segment_days=45,step_days=.25,maxiter=70,compute_backend='gpu'))
    search=normalize_search(dict(target_object=descriptor,launch_start=a.launch,launch_end=a.launch,max_flight_years=a.years,launch_c3=a.c3,arrival_goal='capture',max_arrival_vinf_kms=.5))
    options['target_object']=search['target_object'];launch=jd(a.launch)
    seed=next(s for s in seeds(search,options) if s['id'].endswith(f'_{a.years:g}y'))
    ep=prepare_ephemerides(a.cache,['Earth',search['target']],launch-30,launch+a.years*365.25+220)
    value=materialize(seed,launch,ep,options,search);nodes=value['warm_plan']['nodes']
    plan=dict(name=f"NEP {search['target']} · {a.years:g}-year braking study",sequence='EX',nodes=nodes,source_seed_id=seed['id'],
        source_note=f'Hypothetical {a.mass:g}-kg / 100-kWe propulsion study, {a.xenon:g}-kg xenon allowance; reactor, shielding, radiators and other hardware must fit in the remaining dry mass. Not a flight-qualified power-system design. Chemical circularization is estimated separately.')
    v=ElectricVehicle(**options['vehicle']);duration=nodes[-1]['entry_jd_tdb']-nodes[0]['exit_jd_tdb']
    edges=np.r_[0.,np.linspace(2.,duration-2,a.segments+1),duration];count=len(edges)-1
    start=np.array(nodes[0]['exit_state_km_kms']);end=np.array(nodes[-1]['entry_state_km_kms'])
    y=ca.SX.sym('y',7);u=ca.SX.sym('u',3);dt=ca.SX.sym('dt');r=ca.sqrt(ca.dot(y[:3],y[:3]))
    power=min(v.constant_power_w,v.array_power_cap_w)-v.bus_power_w
    force=v.duty_cycle*min(v.thrust_limit_n,2*v.efficiency*power/(9.80665*v.isp_s))
    norm=ca.sqrt(ca.dot(u,u)+1e-24)
    rhs=ca.Function('rhs',[y,u],[ca.vertcat(y[3:6],-MU_SUN*DAY**2/AU**3*y[:3]/r**3+force*u/(y[6]*v.initial_mass_kg)*DAY**2/(1000*AU),-force*norm/(9.80665*v.isp_s)*DAY/v.initial_mass_kg)])
    yy=y;h=dt/96
    for _ in range(96):
        k1=rhs(yy,u);k2=rhs(yy+h*k1/2,u);k3=rhs(yy+h*k2/2,u);k4=rhs(yy+h*k3,u);yy=yy+h*(k1+2*k2+2*k3+k4)/6
    step=ca.Function('step',[y,u,dt],[yy])
    op=ca.Opti();X=op.variable(7,count+1);U=op.variable(3,count)
    initial=np.r_[start[:3]/AU,start[3:]*DAY/AU,1.];target=np.r_[end[:3]/AU,end[3:]*DAY/AU]
    op.subject_to(X[:,0]==initial);op.subject_to(X[:6,-1]==target)
    op.subject_to(op.bounded(v.minimum_mass_kg/v.initial_mass_kg,X[6,:],1.))
    op.subject_to(U[:,0]==0);op.subject_to(U[:,-1]==0)
    for k in range(count):
        op.subject_to(X[:,k+1]==step(X[:,k],U[:,k],float(edges[k+1]-edges[k])))
        op.subject_to(ca.sumsqr(U[:,k])<=1.)
        op.subject_to(ca.sumsqr(X[:3,k])>=v.minimum_solar_radius_au**2)
    path=CubicHermiteSpline([0.,duration*DAY],np.array([start[:3],end[:3]]),np.array([start[3:],end[3:]]))
    states=np.vstack([path(edges*DAY).T/AU,path(edges*DAY,1).T*DAY/AU,np.linspace(1.,.7,count+1)])
    warm=json.loads(a.warm_plan.read_text())['warm_controls'][0] if a.warm_plan else value['warm_plan']['warm_controls'][0]
    controls=np.array(warm['controls']);old_edges=np.array(warm['edges_days']);mid=(edges[:-1]+edges[1:])/2
    indices=np.clip(np.searchsorted(old_edges,mid)-1,0,len(controls)-1);commands=controls[indices];commands[[0,-1]]=0
    op.set_initial(X,states);op.set_initial(U,commands.T)
    op.minimize(100*(1-X[6,-1])+1e-8*ca.sumsqr(U[:,1:]-U[:,:-1]))
    op.solver('ipopt',dict(expand=False,print_time=False),dict(max_iter=a.iterations,tol=1e-10,acceptable_tol=1e-8,print_level=0,mu_strategy='adaptive',linear_solver='mumps'))
    last=[0.]
    def update(iteration):
        if time.monotonic()-last[0]<5:return
        last[0]=time.monotonic()
        try:
            g=np.asarray(op.debug.value(op.g)).ravel();lo=np.asarray(op.debug.value(op.lbg)).ravel();hi=np.asarray(op.debug.value(op.ubg)).ravel()
            row=dict(state='running',iteration=iteration,max_constraint_error=float(np.max(np.maximum(lo-g,g-hi))),xenon_kg=float(v.initial_mass_kg*(1-op.debug.value(X[6,-1]))))
            print(json.dumps(row),flush=True);atomic_json(out/'status.json',row)
        except RuntimeError:pass
    op.callback(update);success=True
    try:sol=op.solve()
    except RuntimeError as error:success=False;sol=op.debug;print(str(error),flush=True)
    commands=np.asarray(sol.value(U)).T
    atomic_json(out/'nlp_summary.json',dict(optimizer_success=success,stats=op.stats(),segments=count))
    plan['warm_controls']=[dict(edges_days=edges.tolist(),controls=commands.tolist())]
    # Always save the planned controls, but only the common independent replay
    # is allowed to write a joined CSV/XYZV and a passing report.
    atomic_json(out/'plan.json',plan);atomic_json(out/'options.json',options)
    if not success:
        atomic_json(out/'status.json',dict(state='finished',feasible=False,message='Optional initialization did not converge within the iteration limit; saved planned controls are diagnostics. No trajectory exported.'))
        return
    report=solve_plan(plan,options,out,ep,lambda **kw:print(json.dumps(kw),flush=True))
    print(json.dumps(dict(feasible=report['feasible'],xenon_kg=report['propellant_kg'],capture=report['capture_estimate']),indent=2))


if __name__=='__main__':main()
