"""Remove integration-grid defects using adaptive finite-thrust endpoint solves.

No impulsive correction: change two existing, unsaturated thrust intervals by
small bounded amounts, then independently replay all original physical targets.
"""
from pathlib import Path
from dataclasses import replace
import sys,json,math,itertools,numpy as np
from scipy.integrate import solve_ivp
from scipy.optimize import least_squares
ROOT=Path(sys.argv[1]).resolve();sys.path.insert(0,str(ROOT))
from ephemeris import AU,DAY,MU_SUN,atomic_json
from dynamics import kepler
from low_thrust import ElectricVehicle,initial_state,_rhs
from electric_propulsion import solve_plan,prepare_ephemerides
source=ROOT/'studies/electric_chains'/sys.argv[2];out=ROOT/'studies/electric_chains'/sys.argv[3];out.mkdir(exist_ok=True)
plan=json.loads((source/'plan.json').read_text());options=json.loads((source/'options.json').read_text());v=ElectricVehicle(**options['vehicle']);nodes=plan['nodes']
warm=[json.loads((source/f'leg_{i+1:02d}_controls.json').read_text()) for i in range(3)];a,b=nodes[-2:];mass=json.loads((source/'leg_02_report.json').read_text())['final_mass_kg'];cur=replace(v,initial_mass_kg=mass,array_age_days=a['exit_jd_tdb']-nodes[0]['periapsis_jd_tdb']);p=cur.vector();mu=MU_SUN*DAY**2/AU**3
edges=np.array(warm[-1]['edges_days']);controls=np.array(warm[-1]['controls']);end=options['cutoff_jd_tdb']-a['exit_jd_tdb'];norms=np.linalg.norm(controls,axis=1)
eligible=[i for i in range(len(controls)) if edges[i]>=2-1e-7 and edges[i+1]<=end+1e-7 and norms[i]<.99]
if len(eligible)<2:raise RuntimeError('Need two permitted unsaturated control intervals')
selected=max(itertools.combinations(eligible,2),key=lambda q:(edges[q[1]]-edges[q[0]])*min(1-norms[q[0]],1-norms[q[1]]));print('Adaptive correction intervals',selected,'norms',norms[list(selected)],flush=True)
target=np.array(b['entry_state_km_kms']);last=max(i for i in range(len(controls)) if edges[i+1]<=end+1e-7)
def endpoint(delta):
    u=controls.copy();u[list(selected)]+=np.array(delta).reshape(2,3);y=initial_state(a['exit_state_km_kms'],cur)
    for j in range(last+1):
        fit=solve_ivp(lambda t,s:_rhs(t,s,u[j],p,mu),(edges[j],edges[j+1]),y,method='DOP853',rtol=2e-12,atol=np.array([1e-13]*3+[1e-14]*3+[1e-13,1e-11]),max_step=.5)
        if not fit.success:raise RuntimeError(fit.message)
        y=fit.y[:,-1]
    rr,vv=kepler(y[:3]*AU,y[3:6]*AU/DAY,(edges[-1]-edges[last+1])*DAY)
    return np.r_[rr,vv],u
def residual(delta):
    state,_=endpoint(delta);return np.r_[(state[:3]-target[:3])/1000,(state[3:]-target[3:])/1e-4]
def jac(delta):
    cols=[];h=1e-6
    for k in range(6):
        plus=delta.copy();minus=delta.copy();plus[k]+=h;minus[k]-=h;cols.append((residual(plus)-residual(minus))/(2*h))
    return np.array(cols).T
before=residual(np.zeros(6));fit=least_squares(residual,np.zeros(6),jac=jac,bounds=(-.005,.005),max_nfev=25,ftol=1e-12,xtol=1e-13,gtol=1e-11,x_scale='jac')
state,new=endpoint(fit.x)
if np.max(np.linalg.norm(new,axis=1))>1+1e-9:raise RuntimeError('Adaptive correction would exceed thrust limit')
warm[-1]['controls']=new.tolist();plan['warm_controls']=warm
atomic_json(out/'adaptive_polish.json',dict(method='Adaptive DOP853 during thrust; exact solar Kepler coast; independent complete DOP853 replay follows',control_intervals=list(selected),control_changes=fit.x.reshape(2,3).tolist(),before_scaled_error=before.tolist(),position_error_km=float(np.linalg.norm(state[:3]-target[:3])),velocity_error_mps=float(np.linalg.norm(state[3:]-target[3:])*1000),new_impulsive_burns=0,optimizer_message=fit.message))
print('Adaptive correction residual km',np.linalg.norm(state[:3]-target[:3]),flush=True)
ep=prepare_ephemerides(ROOT/'cache',['Earth','Uranus'],nodes[0]['periapsis_jd_tdb']-20,nodes[-1]['periapsis_jd_tdb']+180)
def progress(**data):atomic_json(out/'status.json',dict(state='running',**data));print(json.dumps(data),flush=True)
report=solve_plan(plan,options,out,ep,progress);print('FINAL',report['feasible'],report['propellant_kg'],report['integrated_thrust_delta_v_kms'],flush=True)
