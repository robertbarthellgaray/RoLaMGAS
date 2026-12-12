"""Continue an already selected moon flyby without replacing its state/history."""
from pathlib import Path
import hashlib,json,math
import numpy as np
from scipy.interpolate import CubicHermiteSpline
from scipy.optimize import minimize_scalar
from ephemeris import BODIES,DAY,MU_SUN,jd,atomic_json,Ephemerides,fetch,calendar
from dynamics import lambert,kepler


def run(request,output,progress,cancel):
    from moon_continuation import extend
    from moon_targeting import write_states
    source=Path(request['selected_moon_folder']);output=Path(output)
    original=json.loads((source/'moon_report.json').read_text(encoding='utf-8'))
    if original.get('target_mode')=='impact':raise ValueError('An impact branch has no onward flyby. Select an approach branch first.')
    if not original.get('numerical_validation_passed'):raise ValueError('Selected moon branch has not passed its numerical checks')
    fingerprint=hashlib.sha256((source/'trajectory.xyzv').read_bytes()).hexdigest()
    if fingerprint!=request['selected_moon_sha256']:raise ValueError('Selected moon trajectory changed before onward search')
    def check():
        if cancel():raise InterruptedError('Onward search stopped; selected moon trajectory preserved')
    def note(message):check();progress(message)
    continuation=output/'source_continuation';report=extend(source,continuation,request['cache'],12.,note)
    check();rows=np.loadtxt(continuation/'trajectory.xyzv',comments='#')
    spans=[s for s in report['force_segments'] if s['center']=='Sun' and s['start_jd_tdb']>=original['target_epoch_jd_tdb']]
    if not spans:raise ValueError('The selected moon branch does not escape its parent within one year; a planet-centered tour is required.')
    # The full incoming trajectory and the moon flyby are immutable. Only an
    # explicit post-escape impulse may change the onward heliocentric coast.
    burn=spans[0]['start_jd_tdb']+1./DAY
    times=(rows[:,0]-burn)*DAY;curve=CubicHermiteSpline(times,rows[:,1:4],rows[:,4:7],extrapolate=False)
    state=np.r_[curve(0),curve(0,1)];arrival=jd(request['arrival_date']);window=request['arrival_window_days']
    if arrival-window<=burn+.1:raise ValueError('Next arrival must be after the actual outbound SOI crossing')
    target=request.get('target_object');name=target['name'] if target else request['body']
    if target:
        from horizons_targets import register_target
        register_target(target)
    try:ep=Ephemerides(request['cache'],[name],arrival-window-2,arrival+window+2,1.,mercury_fine=False)
    except ValueError:
        progress('Downloading onward target vectors…');fetch(request['cache'],name,arrival-window-2,arrival+window+2,1.)
        ep=Ephemerides(request['cache'],[name],arrival-window-2,arrival+window+2,1.,mercury_fine=False)
    separation=BODIES[name][2]+BODIES[name][3] if name in BODIES else 10000.
    energy=float(state[3:]@state[3:]/2-MU_SUN/np.linalg.norm(state[:3]))
    period=2*math.pi*math.sqrt((-MU_SUN/(2*energy))**3/MU_SUN)/DAY if energy<0 else math.inf
    prograde=bool(np.cross(state[:3],state[3:])[2]>=0)
    def trial(t):
        check();center=ep.state(name,t);choices=[]
        for rev in range(min(3,int((t-burn)/period)+1)+1 if math.isfinite(period) else 1):
            for low in ((True,) if rev==0 else (True,False)):
                branch=(rev,low,prograde)
                try:
                    v0,v1=lambert(state[:3],center[:3],t-burn,branch)
                    relative=v1-center[3:];normal=np.cross(relative,[0.,0.,1.])
                    if np.linalg.norm(normal)<1e-10:normal=np.cross(relative,[0.,1.,0.])
                    aim=center[:3]+separation*normal/np.linalg.norm(normal)
                    v0,v1=lambert(state[:3],aim,t-burn,branch)
                    choices.append((float(np.linalg.norm(v0-state[3:])*1000),v0,v1,aim,branch))
                except (ValueError,RuntimeError,OverflowError):continue
        if not choices:raise ValueError('No onward Lambert branch connected for this arrival date')
        return min(choices,key=lambda c:c[0])
    best=(arrival,trial(arrival))
    if window>0:
        for t in np.linspace(arrival-window,arrival+window,17):
            candidate=trial(float(t))
            if candidate[0]<best[1][0]:best=(float(t),candidate)
        step=window/8;lo=max(arrival-window,best[0]-step);hi=min(arrival+window,best[0]+step)
        if hi>lo:
            fit=minimize_scalar(lambda t:trial(t)[0],bounds=(lo,hi),method='bounded',options=dict(xatol=1e-7,maxiter=40))
            if fit.fun<best[1][0]:best=(float(fit.x),trial(float(fit.x)))
    date,(cost,v0,v1,aim,branch)=best
    if cost>request['max_added_mps']+1e-6:raise ValueError(f'Preserving the selected moon flyby requires {cost:.1f} m/s after escape; cap is {request["max_added_mps"]:.1f} m/s. Increase the cap or deselect the branch to jointly retarget the moon and onward leg.')
    progress('Independently checking the onward solar arc…')
    from scipy.integrate import solve_ivp
    seconds=(date-burn)*DAY
    def rhs(t,y):return np.r_[y[3:],-MU_SUN*y[:3]/np.linalg.norm(y[:3])**3]
    replay=solve_ivp(rhs,[0,seconds],np.r_[state[:3],v0],method='DOP853',rtol=2e-12,atol=np.r_[np.full(3,1e-6),np.full(3,1e-12)])
    error=float(np.linalg.norm(replay.y[:3,-1]-aim))
    if not replay.success or error>.1:raise ValueError('Onward independent replay failed')
    before=burn-.5/DAY;after=burn+.5/DAY
    prefix=rows[rows[:,0]<before]
    prefix=np.vstack([prefix,np.r_[before,curve((before-burn)*DAY),curve((before-burn)*DAY,1)]])
    dates=np.unique(np.r_[after,np.arange(after,date,2.),date])
    states=np.array([np.r_[*kepler(state[:3],v0,(t-burn)*DAY)] for t in dates])
    full=np.vstack([prefix,np.c_[dates,states]])
    write_states(output/'trajectory.xyzv',full);write_states(output/'trajectory.csv',full,True)
    metadata=dict(source_candidate_id=request.get('source_candidate_id'),selected_moon_branch_preserved=True,
        source_moon_trajectory_sha256=fingerprint,moon_body=original['moon_body'],moon_encounter_jd_tdb=original['target_epoch_jd_tdb'],
        next_target=name,next_arrival=date,target_date=calendar(date),target_offset_km=separation,
        burn_date=burn,burn_vector_kms=(v0-state[3:]).tolist(),correction_mps=cost,
        lambert_branch=list(branch),
        next_arrival_vinf_kms=float(np.linalg.norm(v1-ep.state(name,date)[3:])),
        audit=dict(passed=True,maximum_dop853_endpoint_error_km=error),numerical_validation_passed=True,
        note='Selected moon flyby and upstream history are preserved. Parent/moon gravity is propagated through outbound SOI; one charged solar impulse targets the next finite-offset approach. No destination capture or surface-safety model is implied.')
    atomic_json(output/'bridge_report.json',metadata)
    return dict(correction_mps=cost,moon=original['moon_body'],target=name,date=calendar(date),audit=metadata['audit'])
