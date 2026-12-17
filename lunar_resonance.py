"""DSM-assisted Earth returns with a Moon encounter at launch or on return.

Start from an actual EdvEJ departure, including its burn. Shoot forward to
the burn from the finite escape or from launch, then solve to the moving
SOI entry (or Earth for early departures). Convert to normal lunar controls.
Only the existing independent replay and candidate screens can accept them.
"""
from functools import lru_cache
import json
import math

import numpy as np
from numpy.linalg import norm
from scipy.optimize import least_squares

from app_paths import RESOURCE_ROOT
from dynamics import kepler, lambert
from ephemeris import DAY
from lunar_departure import EARTH_MU, EARTH_RADIUS, MOON_MU, MOON_RADIUS, lunar_patch
from lunar_earth_pair import paired_patch
from moon_flyby_bridge import unit

INVALID = (ValueError, ArithmeticError, RuntimeError, AssertionError)
SEQUENCES = ('EModvEJ', 'EdvMoEJ', 'EdvEMoJ')


def order(route):
    return route['id'].replace('dV', 'dv')


@lru_cache(maxsize=1)
def references():
    """Keep the source DSM impulse and first-leg winding, with no image data."""
    archive = json.loads((RESOURCE_ROOT/'community_seed_catalog.json').read_text(encoding='utf8'))
    result = []
    for r in archive['candidates']:
        if r['sequence'] != 'EdvEJ' or r['classification'] != 'pass':
            continue
        launch, encounter, _ = r['dates_jd_tdb']
        burn = r['dsm_controls'][0]
        if 690 <= encounter-launch <= 820 and .35 <= burn['fraction'] <= .65:
            result.append({k:r[k] for k in ('dates_jd_tdb','branches','metrics','dsm_controls')})
    return sorted(result, key=lambda r:r['metrics']['total_dsm_kms'])


def frame(state):
    pole = unit(np.cross(state[:3],state[3:]))
    tangent = unit(state[3:])
    return np.array([np.cross(tangent,pole),tangent,pole])


def return_angles(local, beta, center, altitude, outbound):
    """For a Moon-first return, solve the local hyperbola in reverse time."""
    from system_ops import hyperbola
    sign = 1 if outbound else -1
    sphere = norm(center[:3])*(MOON_MU/EARTH_MU)**.4
    h = hyperbola(sign*local,beta,MOON_RADIUS+altitude,sphere,MOON_MU,
                  np.cross(center[:3],center[3:]))
    radial = unit(h['peri_state'][:3])
    tangent = sign*h['peri_state'][3:]
    lon = math.atan2(radial[1],radial[0])
    east = np.array([-math.sin(lon),math.cos(lon),0.])
    return [lon,math.asin(radial[2]),math.atan2(tangent@np.cross(radial,east),tangent@east)]


def shoot(source,route,c,solar,moon,cancel):
    """Yield fitted return controls, retaining just one solar DSM near aphelion."""
    from lunar_dsm import leg
    from lunar_departure import DepartureProblem
    t0,t1,t2 = source['dates_jd_tdb']
    branches = source['branches']
    ctl = source['dsm_controls'][0]
    earth = lambda t:solar('Earth',t)
    e0,e1 = earth(t0),earth(t1)
    arc,_ = leg(t0,e0,t1,e1,branches[0],'Earth',0,np.r_[ctl['fraction'],ctl['departure_offset_kms']])
    departure = arc['v']-e0[3:]
    incoming = arc['arrival_velocity']-e1[3:]
    outgoing = lambert(e1[:3],solar('Jupiter',t2)[:3],t2-t1,branches[1])[0]-e1[3:]
    paired = route['lunar_mode']=='paired_return'
    outbound = route.get('earth_first',False)
    epoch = t1 if paired else t0
    direction = (outgoing if outbound else -incoming) if paired else departure
    altitude = c['lunar_flyby_altitude_km']
    parking = c['lunar_parking_altitude_km']
    floor = c['minimum_altitude_km'].get('Earth',200.)+2.
    ref = dict(bodies=route['bodies'],dates_jd_tdb=[t0,t1,t2],branches=branches,
               launch_c3_km2_s2=source['metrics']['launch_c3_km2_s2'])
    phase = max(np.arange(-17.,17.,.25),key=lambda d:unit(moon(epoch+d)[:3])@direction)
    fraction = ctl['fraction']

    def initial(beta):
        if not paired:
            model = DepartureProblem(ref,solar,moon,parking,altitude)
            return np.r_[phase,model.initial(phase-4,beta)[1:5],0.,0.,fraction]
        center = moon(epoch+phase)
        radial = unit(center[:3])
        other = -incoming if outbound else outgoing
        turn = math.acos(np.clip(-unit(other)@radial,-1.,1.))
        energy = direction@direction
        # Impact parameter on the Earth hyperbola at lunar distance.
        rp = max(EARTH_RADIUS+floor+800,EARTH_MU/energy*(1/max(.01,math.sin(turn/2))-1))
        transverse = rp*math.sqrt(energy+2*EARTH_MU/rp)/norm(center[:3])
        speed = math.sqrt(max(.1,energy+2*EARTH_MU/norm(center[:3])-transverse**2))
        velocity = speed*radial+transverse*unit(other-radial*(other@radial))
        local = (velocity if outbound else -velocity)-center[3:]
        return np.r_[phase,math.atan2(local[1],local[0]),math.asin(local[2]/norm(local)),
                     math.log(norm(local)),beta,0.,0.,fraction,0.,0.,0.]

    def trial(x):
        dt,lon,lat,logv,beta,shift,arr,f = x[:8]
        t = epoch+dt
        end = t2+arr
        local = math.exp(logv)*np.array([math.cos(lon)*math.cos(lat),math.sin(lon)*math.cos(lat),math.sin(lat)])
        if paired:
            angles = return_angles(local,beta,moon(t),altitude,outbound)
            p = paired_patch(t,angles,norm(local),altitude,earth,moon,outbound)
            start = launch = t0+shift
            origin = earth(start)
            excess = frame(origin).T@(frame(e0)@departure+x[8:])
            v0 = origin[3:]+excess
            energy = excess@excess
            finish = p['inbound']['date']
            target = p['inbound']['heliocentric_state']
            exit_time = p['outbound']['date']
            exit_state = p['outbound']['heliocentric_state']
            gap = p['pair_gap_hours']
        else:
            p = lunar_patch(t,local,beta,altitude,earth,moon)
            launch = p['launch_date']
            start = p['escape_date']
            origin = p['escape_state']
            v0 = origin[3:]
            energy = p['launch_c3_km2_s2']
            exit_time = finish = t1+shift
            exit_state = target = earth(finish)
            gap = (t-launch)*24
        mid = start+f*(finish-start)
        point,before = kepler(origin[:3],v0,(mid-start)*DAY)
        after,v2 = lambert(point,target[:3],finish-mid,[0,True])
        v3,_ = lambert(exit_state[:3],solar('Jupiter',end)[:3],end-exit_time,branches[1])
        if paired:
            constraints = [*(v3-exit_state[3:]),*(v2-target[3:]),max(0.,floor-p['earth_altitude_km'])/1000]
            primary = [dt-(1 if outbound else -1),*angles,logv,shift,arr]
        else:
            u,z = v2-target[3:], v3-target[3:]
            turn = math.acos(np.clip(unit(u)@unit(z),-1.,1.))
            limit = 2*math.asin(1/(1+(EARTH_RADIUS+floor)*max(norm(u),norm(z))**2/EARTH_MU))
            constraints = [(p['parking_radius_km']-EARTH_RADIUS-parking)/2500,norm(u)-norm(z),max(0.,turn-limit)*10]
            primary = [dt-4,*x[1:7]]
        lo,hi = c['launch_jd']
        constraints += [max(0.,energy-c['max_c3']+.002,c['effective_min_c3']-energy)/10,
                        max(0.,gap-c['lunar_earth_max_gap_hours']+.02)/24,
                        max(0.,lo-launch,launch-hi)/10,max(0.,end-launch-365.25*c['max_years'])/10]
        return constraints,after-before,energy,primary,(origin[:3],target[:3],finish-start,v0)

    def residual(x):
        if cancel():raise InterruptedError('Earth return search stopped')
        try:
            constraints,dv,energy,_,_ = trial(x)
            return np.r_[constraints,weight*dv,weight*energy*.002]
        except INVALID:
            return np.full(15 if paired else 11,1e4)

    low = [-22,-10,-1.55,-2,-15,-24,-120 if paired else -44,.35]
    high = [22,10,1.55,3,15,24,120 if paired else 44,.65]
    if paired:
        low += [-3,-2,-1]
        high += [3,2,1]
    for beta in (0.,math.pi,math.pi/2,-math.pi/2,-.8,.8):
        try:
            x = initial(beta)
            for weight,count in [(.18 if paired else .065,95),(.00005 if paired else .000002,44)]:
                if residual(x)[0]==1e4:break
                fit = least_squares(residual,x,bounds=(low,high),x_scale='jac',max_nfev=min(c['max_nfev'],count),diff_step=1e-6,gtol=1e-11)
                x = fit.x
            constraints,dv,energy,primary,(r0,r1,days,v0) = trial(x)
            if max(map(abs,constraints))>1e-4 or norm(dv)>min(c['max_dsm_kms'],c['max_single_dsm_kms'])+.001:
                continue
            offset = v0-lambert(r0,r1,days,branches[0])[0]
            if max(abs(offset))>c['dsm_velocity_box_kms']:continue
            yield np.r_[primary,x[7],offset]
        except INVALID:
            continue


def replay_control(route,c,ep,reference,controls,moon):
    """Check a new set of controls exactly like an imported solution."""
    from lunar_departure import DepartureProblem
    from lunar_earth_pair import PairProblem
    from lunar_event_windows import dates
    from lunar_transfer import materialize
    paired = route['lunar_mode']=='paired_return'
    outbound = route.get('earth_first',False)
    altitude,parking = c['lunar_flyby_altitude_km'],c['lunar_parking_altitude_km']
    if paired:
        model = PairProblem(reference,ep.state,moon,altitude,c,dsm_legs=[0],earth_first=outbound)
    else:
        model = DepartureProblem(reference,ep.state,moon,parking,altitude,constraints=c,dsm_legs=[0])
    trial = model.trial(controls)
    metrics = dict(launch_c3_km2_s2=float((trial if paired else trial['patch'])['launch_c3_km2_s2']),
                   total_dsm_kms=trial['dsms'][0]['magnitude_kms'],arrival_vinf_kms=trial['arrival_vinf_kms'])
    solution = dict(model_kind='lunar_earth_pair' if paired else 'early_departure',
                    reference=reference,controls=list(controls),dsm_legs=[0],
                    moon_altitude_km=altitude,parking_altitude_km=parking)
    record = dict(schema_version=1,sequence=route['id'],metrics=metrics,
                  body_ids=['399','399','301','599'] if outbound else ['399','301','399','599'],
                  dates_jd_tdb=dates(model,trial),lunar_solution=solution)
    return materialize(record,c,route,ep)


def search(c,route,ep,cancel,progress):
    """Replay relevant seeds first, then try fresh EdvEJ launch seasons."""
    from relative_ephemeris import cached_vectors
    from horizons_targets import register_target
    from lunar_transfer import materialize
    from guided_search import branch_key
    from ephemeris import calendar
    seq = order(route)
    if seq not in SEQUENCES or c.get('lunar_refinement') or c.get('lunar_event_windows'):
        return
    register_target(dict(name='Moon',id='301',command='301',kind='natural_satellite',parent_body='Earth'))
    lo,hi = c['launch_jd']
    paired = route['lunar_mode']=='paired_return'
    outbound = route.get('earth_first',False)
    def permitted(branches):
        return all(branch_key(b) in map(branch_key,options) for b,options in zip(branches,route['branch_options']))
    def in_window(times):
        major = [times[0],times[1 if outbound else 2],times[-1]]
        window = c.get('arrival_window_jd')
        return (lo<=times[0]<=hi and (not window or window[0]<=times[-1]<=window[1])
                and times[-1]-times[0]<=c['max_years']*365.25
                and all(a<=dt<=b for dt,(a,b) in zip(np.diff(major),route['leg_days'])))
    def vectors(t,span):
        relative = cached_vectors(c['cache'],'Moon',t-span,t+span,.125,
                                   lambda msg,**kw:progress(msg),cancel,399)
        return lambda jd:relative.state('Moon',jd)
    catalog = RESOURCE_ROOT/'departure_seeds/lunar_earth_loops.json'
    seen = set()
    if catalog.is_file():
        for r in json.loads(catalog.read_text(encoding='utf8')):
            if cancel():raise InterruptedError('Earth return replay stopped')
            if r['sequence']!=seq or not in_window(r['dates_jd_tdb']):continue
            metrics = r['metrics']
            if not c['effective_min_c3']<=metrics['launch_c3_km2_s2']<=c['max_c3']:continue
            if metrics['total_dsm_kms']>min(c['max_single_dsm_kms'],c['max_dsm_kms']):continue
            if metrics['arrival_vinf_kms']>c['max_arrival_vinf_kms']:continue
            sol = r['lunar_solution']
            if not permitted(sol['reference']['branches']):continue
            if sol['moon_altitude_km']+1e-5<c['lunar_flyby_altitude_km']:continue
            if not paired and abs(sol['parking_altitude_km']-c['lunar_parking_altitude_km'])>.1:continue
            t = r['dates_jd_tdb'][2 if outbound else 1]
            progress(seq+' · Replaying Earth and Moon encounters for '+calendar(t)[:10])
            try:
                vectors(t,8.01)
                q = materialize(dict(r,sequence=route['id']),c,route,ep)
            except INVALID:
                continue
            if q['status'].startswith('passes'):
                seen.add(int(q['dates_jd_tdb'][0]/120))
                yield q
    if seen and not c.get('guided_search'):return
    tries = 0
    for source in references():
        if cancel():raise InterruptedError('Earth return search stopped')
        launch,earth,jupiter = source['dates_jd_tdb']
        key = int(launch/120)
        if key in seen or not lo-24<=launch<=hi+24 or not permitted(source['branches']):continue
        if jupiter-launch>365.25*c['max_years']+145:continue
        if source['metrics']['launch_c3_km2_s2']>c['max_c3']+8:continue
        if tries >= (10 if c.get('guided_search') else 5):break
        tries += 1
        seen.add(key)
        progress(seq+' · Retiming the EdvEJ burn and Moon crossing for '+calendar(launch)[:10])
        ref = dict(bodies=route['bodies'],dates_jd_tdb=source['dates_jd_tdb'],branches=source['branches'],
                   launch_c3_km2_s2=source['metrics']['launch_c3_km2_s2'])
        try:
            moon = vectors(earth if paired else launch,31)
            for x in shoot(source,route,c,ep.state,moon,cancel):
                try:
                    q = replay_control(route,c,ep,ref,x,moon)
                except INVALID:
                    continue
                if q['status'].startswith('passes') and in_window(q['dates_jd_tdb']):
                    yield q
                    break
        except INVALID:
            continue
