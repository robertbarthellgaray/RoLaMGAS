"""Coupled UOP research with CasADi/IPOPT and independent forward replay.

Usage: python tools/study_uop_electric.py PROJECT STUDY_NAME
Optional: --seed-file FILE, --resume-nlp FILE, --check-model-only.
Install optional research dependency with: python -m pip install casadi==3.8.2

The GUI replays the validated stored controls using its shipped scipy solver;
CasADi is only needed to repeat this global optimization. Not a flight throttle
map, a thermal/attitude model, a chemical capture, or an n-body validation.

Reference: https://ntrs.nasa.gov/citations/20260004996
Numerical framework: https://web.casadi.org/docs/
"""
from pathlib import Path
import sys,json,math,time
import numpy as np
try:import casadi as ca
except ImportError:raise SystemExit('Install the optional research solver: python -m pip install casadi==3.8.2')
if len(sys.argv)<3 or '--help' in sys.argv:
    print(__doc__);sys.exit(0 if '--help' in sys.argv else 2)
ROOT=Path(sys.argv[1]).resolve();sys.path.insert(0,str(ROOT))
from ephemeris import AU,DAY,MU_SUN,BODIES,atomic_json
from dynamics import kepler
from electric_propulsion import study_presets,prepare_ephemerides,candidate_plan,normalize_options,solve_plan
from electric_multiple_shooting import encode_nodes,decode_nodes
from low_thrust import ElectricVehicle,_propagate,initial_state

out=ROOT/'studies/electric_chains'/sys.argv[2];out.mkdir(exist_ok=True)
preset=next(q for q in study_presets() if q['id']=='uop_sep_2035');events=preset['events'];launch=events[0]['jd_tdb'];cutoff=preset['cutoff_jd_tdb']
if '--seed-file' in sys.argv:preset=dict(preset,impulsive_seed=json.loads(Path(sys.argv[sys.argv.index('--seed-file')+1]).read_text()))
ep=prepare_ephemerides(ROOT/'cache',['Earth','Uranus'],launch-20,events[-1]['jd_tdb']+180)
options=normalize_options(dict(vehicle_preset='uop',method='fixed',cutoff_jd_tdb=cutoff,segment_days=25,step_days=.125,maxiter=180))
plan=candidate_plan(preset['impulsive_seed'],ep,options);reference=plan['nodes'];z0,lo,hi,slices=encode_nodes(reference,ep);vehicle=ElectricVehicle(**options['vehicle'])
op=ca.Opti();z=op.variable(len(z0));op.subject_to(op.bounded(lo,z,hi));op.set_initial(z,z0)
# Restrict the terminal speed to the physically relevant reference neighborhood.
op.subject_to(op.bounded(3.,z[slices[-1].start],12.))
def unit(a):return a/ca.sqrt(ca.dot(a,a))
nodes=[]
for i,n in enumerate(reference):
    vals=z[slices[i]];body=n['body'];mu=BODIES[body][1];radius=BODIES[body][2];date=n['periapsis_jd_tdb']
    if i==0:lon,lat,phi=vals[0],vals[1],vals[2];speed=n['vinf_kms'];rp=radius+n['altitude_km']
    elif i==len(reference)-1:speed,lon,lat,phi=vals[0],vals[1],vals[2],vals[3];rp=radius+n['altitude_km']
    else:speed,lon,lat,alt,phi=vals[0],vals[1],vals[2],vals[3],vals[4];rp=radius+ca.exp(alt)
    a=ca.vertcat(ca.cos(lat)*ca.cos(lon),ca.cos(lat)*ca.sin(lon),ca.sin(lat));q=ca.vertcat(ca.sin(lon),-ca.cos(lon),0);w=ca.cross(a,q);side=ca.cos(phi)*q+ca.sin(phi)*w
    alpha=ca.asin(1/(1+rp*speed**2/mu));p=(-1 if i==0 else 1)*ca.sin(alpha)*a+ca.cos(alpha)*side;t=ca.cos(alpha)*a+(1 if i==0 else -1)*ca.sin(alpha)*side
    soi=n['soi_radius_km'];aa=mu/speed**2;ecc=1+rp/aa;H=ca.acosh((soi/aa+1)/ecc);tau=ca.sqrt(aa**3/mu)*(ecc*ca.sinh(H)-H)/DAY
    # JPL state interpolation in a short window around the physical patch.
    # The independently reconstructed nodes use the original ephemeris object.
    left=max(launch-19,date-(400 if body=='Uranus' else 90));right=min(events[-1]['jd_tdb']+179,date+(180 if body=='Uranus' else 90));grid=np.arange(left,right,1.);grid=np.r_[grid,right]
    states=np.array([ep.state(body,float(j)) for j in grid]);interp=[]
    for k in range(6):interp.append(ca.interpolant(f'ep_{i}_{k}','bspline',[grid-launch],states[:,k]))
    entry=ca.vertcat(*[f(date-launch-tau) for f in interp]);exit=ca.vertcat(*[f(date-launch+tau) for f in interp])
    rate=ca.sqrt(mu/aa**3)/(ecc*ca.cosh(H)-1)
    for sign,key in [(-1,'entry'),(1,'exit')]:
        rr=aa*(ecc-ca.cosh(H))*p+sign*aa*ca.sqrt(ecc**2-1)*ca.sinh(H)*t
        vv=aa*rate*(-sign*ca.sinh(H)*p+ca.sqrt(ecc**2-1)*ca.cosh(H)*t)
        if key=='entry':entry+=ca.vertcat(rr,vv)
        else:exit+=ca.vertcat(rr,vv)
    nodes.append(dict(entry=ca.vertcat(entry[:3]/AU,entry[3:]*DAY/AU),exit=ca.vertcat(exit[:3]/AU,exit[3:]*DAY/AU),start=date-launch+tau,end=date-launch-tau))

# Analytic derivatives through a reusable RK4 map; all commands are constrained.
y=ca.SX.sym('y',7);u=ca.SX.sym('u',4);dt=ca.SX.sym('dt');r=ca.sqrt(ca.dot(y[:3],y[:3]));v=vehicle
available=ca.fmax(0,ca.fmin(v.array_power_1au_w/r**2+v.constant_power_w,v.array_power_cap_w)-v.bus_power_w)
taper=ca.fmin(1,ca.fmax(0,(available-v.minimum_ep_power_w)/v.power_taper_w));fraction=taper*taper*(3-2*taper)
force=fraction*v.duty_cycle*ca.fmin(v.thrust_limit_n,2*v.efficiency*available/(9.80665*v.isp_s))
norm=u[3]
rhs=ca.Function('rhs',[y,u],[ca.vertcat(y[3:6],-MU_SUN*DAY**2/AU**3*y[:3]/r**3+force*u[:3]/(y[6]*v.initial_mass_kg)*DAY**2/(1000*AU),-force*norm/(9.80665*v.isp_s)*DAY/v.initial_mass_kg)])
h=dt/32;xx=y
for k in range(32):
    a=rhs(xx,u);b=rhs(xx+h*a/2,u);c=rhs(xx+h*b/2,u);d=rhs(xx+h*c,u);xx=xx+h*(a+2*b+2*c+d)/6
step=ca.Function('step',[y,u,dt],[xx])
# Check the independently written symbolic dynamics and finite-patch formulas
# against the existing numeric implementation before starting optimization.
node_checks=[]
for i,n in enumerate(reference):
    for key,state_key in [('entry','entry_state_km_kms'),('exit','exit_state_km_kms')]:
        actual=np.asarray(ca.Function('node_check',[z],[nodes[i][key]])(z0)).reshape(-1)
        expected=np.r_[np.array(n[state_key][:3])/AU,np.array(n[state_key][3:])*DAY/AU]
        node_checks.append(float(np.linalg.norm((actual-expected)[:3])*AU))
        velocity_error=float(np.linalg.norm((actual-expected)[3:])*AU/DAY*1000)
        print('PATCH CHECK',i,key,'position km',node_checks[-1],'velocity m/s',velocity_error,flush=True)
        if node_checks[-1]>1. or velocity_error>.05:raise AssertionError('Symbolic finite patch disagrees with numeric JPL patch beyond interpolation allowance')
test_state=initial_state(reference[0]['exit_state_km_kms'],vehicle);test_command=np.array([.2,-.3,.1]);test_dt=16.
numeric,_,_=_propagate(test_state,np.array([0.,test_dt]),test_command.reshape(1,3),vehicle.vector(),test_dt/32,MU_SUN*DAY**2/AU**3)
symbolic=np.asarray(step(test_state[:7],np.r_[test_command,np.linalg.norm(test_command)],test_dt)).reshape(-1)
if np.max(np.abs(symbolic-numeric[:7]))>1e-10:raise AssertionError('Symbolic dynamics disagree with independent numeric RHS')
kernel_errors=[float(np.max(np.abs(symbolic-numeric[:7])))]
for radius_au in [.8,1.,2.,4.6,4.8,5.]:
    state=test_state.copy();state[:3]*=radius_au/np.linalg.norm(state[:3])
    numeric,_,_=_propagate(state,np.array([0.,4.]),test_command.reshape(1,3),vehicle.vector(),.125,MU_SUN*DAY**2/AU**3)
    symbolic=np.asarray(step(state[:7],np.r_[test_command,np.linalg.norm(test_command)],4.)).reshape(-1)
    error=float(np.max(np.abs(symbolic-numeric[:7])));kernel_errors.append(error)
    if error>1e-10:raise AssertionError('Symbolic power-limited dynamics disagree at '+str(radius_au)+' AU')
atomic_json(out/'model_crosscheck.json',dict(maximum_symbolic_patch_position_error_km=max(node_checks),maximum_symbolic_rk4_state_error=max(kernel_errors),tested_solar_radii_au=[.8,1.,2.,4.6,4.8,5.],description='Independent CasADi expressions checked against numeric patch and thrust kernels, including power cap, taper and power-off regions'))
if '--check-model-only' in sys.argv:
    print(json.dumps(json.loads((out/'model_crosscheck.json').read_text()),indent=2));sys.exit(0)
segments=preset['impulsive_seed']['segments'];phases=[];previous_mass=1.;lastmass=None
for i,(a,b) in enumerate(zip(nodes,nodes[1:])):
    tstart=a['start'];tend=b['end'];final=ca.fmin(tend-2,cutoff-launch);n=[16,42,6][i]
    knots=[tstart]+[tstart+2+(final-tstart-2)*j/n for j in range(n+1)]
    if i<2:knots.append(tend)
    else:knots.extend([final+(tend-final)*j/45 for j in range(1,46)])
    count=len(knots)-1;X=op.variable(7,count+1);U=op.variable(3,n);Q=op.variable(n)
    op.subject_to(X[:6,0]==a['exit']);op.subject_to(X[6,0]==previous_mass)
    op.subject_to(X[:6,-1]==b['entry'])
    op.subject_to(op.bounded(v.minimum_mass_kg/v.initial_mass_kg,X[6,:],1.))
    op.subject_to(op.bounded(-100,X[:3,:],100));op.subject_to(op.bounded(-1,X[3:6,:],1))
    for j in range(count):
        command=ca.vertcat(U[:,j-1],Q[j-1]) if 1<=j<=n else ca.DM.zeros(4)
        op.subject_to(X[:,j+1]==step(X[:,j],command,knots[j+1]-knots[j]))
        op.subject_to(ca.dot(X[:3,j],X[:3,j])>=.8**2)
    for j in range(n):op.subject_to(ca.dot(U[:,j],U[:,j])<=Q[j]**2)
    op.subject_to(op.bounded(0,Q,1));op.set_initial(Q,.3)
    op.subject_to(op.bounded(-1,U,1));op.set_initial(U,0.)
    # Preserve the intended revolution family using the physical impulsive seed.
    times=np.array([float(ca.Function('knots',[z],[ca.vertcat(*knots)])(z0)[j]) for j in range(len(knots))])+launch
    guesses=[]
    for t in times:
        s=next((s for s in reversed(segments) if s['start_jd']<=t),segments[0]);rr,vv=kepler(np.array(s['r']),np.array(s['v']),(t-s['start_jd'])*DAY)
        mass=1-.15*min(1,max(0,(t-launch)/(cutoff-launch)))
        guesses.append(np.r_[rr/AU,vv*DAY/AU,mass])
    op.set_initial(X,np.array(guesses).T)
    seed=plan.get('warm_controls',[None]*3)[i]
    if seed:
        mid=(times[1:n+1]+times[2:n+2])/2-reference[i]['exit_jd_tdb'];old_edges=np.array(seed['edges_days']);old_u=np.array(seed['controls']);idx=np.clip(np.searchsorted(old_edges,mid,side='right')-1,0,len(old_u)-1);initial_u=old_u[idx]
        op.set_initial(U,initial_u.T);op.set_initial(Q,np.minimum(.99,np.linalg.norm(initial_u,axis=1)+.02))
    previous_mass=X[6,-1];lastmass=previous_mass;phases.append(dict(X=X,U=U,Q=Q,knots=knots,n=n))
op.minimize(100*(1-lastmass))
if '--resume-nlp' in sys.argv:
    stored=json.loads(Path(sys.argv[sys.argv.index('--resume-nlp')+1]).read_text());values=np.array(stored['values'])
    if len(values)!=op.nx:raise ValueError('Checkpoint does not match this transcription')
    op.set_initial(op.x,values)
op.solver('ipopt',dict(expand=False,print_time=False),dict(max_iter=1200,tol=1e-9,acceptable_tol=1e-7,print_level=4,mu_strategy='adaptive',linear_solver='mumps'))
last_notice=0.;best_violation=float('inf')
def callback(iteration):
    global last_notice,best_violation
    if time.monotonic()-last_notice<5:return
    last_notice=time.monotonic()
    try:
        gg=np.asarray(op.debug.value(op.g)).reshape(-1);lower=np.asarray(op.debug.value(op.lbg)).reshape(-1);upper=np.asarray(op.debug.value(op.ubg)).reshape(-1)
        violation=float(np.max(np.maximum(lower-gg,gg-upper)))
        status=dict(state='running',method='Sparse analytic-derivative simultaneous shooting',iteration=iteration,maximum_constraint_violation=violation,xenon_kg=float(v.initial_mass_kg*(1-op.debug.value(lastmass))))
        atomic_json(out/'status.json',status);print(json.dumps(status),flush=True)
        atomic_json(out/'nlp_checkpoint.json',dict(values=np.asarray(op.debug.value(op.x)).reshape(-1).tolist(),**status))
        if violation<best_violation:
            best_violation=violation;atomic_json(out/'nlp_best_checkpoint.json',dict(values=np.asarray(op.debug.value(op.x)).reshape(-1).tolist(),**status))
    except Exception:pass
op.callback(callback)
print('SOLVING REFERENCE',op.nx,'variables',op.ng,'constraints',flush=True)
success=True
try:sol=op.solve()
except RuntimeError as error:
    success=False;print(str(error),flush=True);sol=op.debug
zz=np.asarray(sol.value(z)).reshape(-1);physical=decode_nodes(zz,reference,slices,ep);warms=[]
for ph,a in zip(phases,physical):
    knots=np.array([float(sol.value(t)) for t in ph['knots']]);commands=np.zeros((len(knots)-1,3));commands[1:ph['n']+1]=np.asarray(sol.value(ph['U'])).T
    warms.append(dict(edges_days=(knots-knots[0]).tolist(),controls=commands.tolist()))
atomic_json(out/'nlp_result.json',dict(optimizer_success=success,stats=op.stats(),variables=zz.tolist(),xenon_kg=float(v.initial_mass_kg*(1-sol.value(lastmass)))))
plan.update(nodes=physical,warm_controls=warms,name='UOP 2035 reference-mass coupled electric study',sequence='EdvEdvEdvU')
# Reconstruct times from exact JPL finite nodes. Small interpolation differences
# are corrected in the common solver; no free transcription states are exported.
for i,w in enumerate(warms):
    exact=physical[i+1]['entry_jd_tdb']-physical[i]['exit_jd_tdb'];old=w['edges_days'][-1];w['edges_days']=[t*exact/old for t in w['edges_days']]
def progress(**kw):atomic_json(out/'status.json',dict(state='running',**kw));print(json.dumps(kw),flush=True)
print('INDEPENDENT REFERENCE REPLAY',flush=True)
report=solve_plan(plan,options,out,ep,progress)
if not report['feasible'] and len(report['legs'])==3 and all(r['feasible'] for r in report['legs'][:2]) and report['legs'][-1].get('hardware_constraints_satisfied') and report['legs'][-1]['position_error_km']<1000:
    import subprocess
    helper=Path(__file__).with_name('polish_uop_electric.py')
    if helper.is_file():
        print('Applying adaptive endpoint correction to existing thrust controls; no new impulses.',flush=True)
        subprocess.run([sys.executable,str(helper),str(ROOT),sys.argv[2],sys.argv[2]+'/adaptive_polished'],check=True)
