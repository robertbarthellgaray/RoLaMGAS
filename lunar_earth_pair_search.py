"""Main-search adapter for JUICE-style coupled MoE returns."""
import hashlib,json,math,time
from pathlib import Path
import numpy as np
from app_paths import RESOURCE_ROOT
from ephemeris import DAY,AU,atomic_json,calendar
from dynamics import lambert,flyby,kepler
from horizons_targets import register_target
from relative_ephemeris import cached_vectors
from lunar_earth_pair import PairProblem,audit_pair,pair_samples
from lunar_departure import EARTH_MU,EARTH_RADIUS,MOON_MU,MOON_RADIUS
from lunar_departure_worker import serial
from moon_flyby_bridge import unit


def candidate(q,route,c,solar,moon):
    from integrate_export import rotate
    from trajectory_policy import c3_ceiling
    p=q['patch'];dates=[q['launch_date'],p['epoch'],p['earth_periapsis_jd_tdb'],*q['dates']]
    bodies=['Earth','Moon','Earth',*route['bodies'][2:]]
    states=[solar('Earth',dates[0]),solar('Earth',dates[1])+moon(dates[1]),solar('Earth',dates[2])]
    states += [solar(b,t) for b,t in zip(route['bodies'][2:],q['dates'])]
    lunar_speed=math.exp(q['controls'][4]);lunar_turn=math.degrees(2*math.asin(1/(1+(MOON_RADIUS+c['lunar_flyby_altitude_km'])*lunar_speed**2/MOON_MU)))
    moonfly=dict(body='Moon',event_index=1,julian_date_tdb=dates[1],date=calendar(dates[1]),vinf_in_kms=lunar_speed,vinf_out_kms=lunar_speed,
        speed_mismatch_mps=0.,turn_angle_deg=lunar_turn,max_turn_deg=lunar_turn,turn_margin_deg=0.,minimum_altitude_km=c['lunar_flyby_altitude_km'],
        conservative_equal_speed_periapsis_km=MOON_RADIUS+c['lunar_flyby_altitude_km'],conservative_equal_speed_altitude_km=c['lunar_flyby_altitude_km'],
        passes_speed_tolerance=True,passes_turn_screen=True,speed_matched_to_1_mm_s=True)
    peri=np.asarray(p['earth_periapsis_state']);radius=np.linalg.norm(peri[:3]);energy=peri[3:]@peri[3:]-2*EARTH_MU/radius
    speed=math.sqrt(energy);axis=unit(np.cross(peri[:3],peri[3:]));tangent=unit(peri[3:]);alpha=math.asin(1/(1+radius*energy/EARTH_MU))
    earthfly=flyby('Earth',rotate(tangent,axis,-alpha)*speed,rotate(tangent,axis,alpha)*speed,c['minimum_altitude_km'].get('Earth',200),c['vinf_tolerance_mps'])
    earthfly.update(event_index=2,julian_date_tdb=dates[2],date=calendar(dates[2]),finite_periapsis=True)
    flies=[moonfly,earthfly];arcs=q['arcs']
    for i in range(2,len(arcs)):
        body=route['bodies'][i];state=solar(body,arcs[i]['start_jd'])
        f=flyby(body,np.asarray(arcs[i-1]['arrival_velocity'])-state[3:],np.asarray(arcs[i]['v'])-state[3:],c['minimum_altitude_km'].get(body,200),c['vinf_tolerance_mps'])
        f.update(event_index=i+1,julian_date_tdb=arcs[i]['start_jd'],date=calendar(arcs[i]['start_jd']));flies.append(f)
    from lunar_dsm import cruise_arcs
    dsms=[dict(b,leg_index=0 if b['leg_index']==0 else b['leg_index']+1) for b in q.get('dsms',[])];total=sum(b['magnitude_kms'] for b in dsms);peak=max((b['magnitude_kms'] for b in dsms),default=0.)
    c3=q['launch_c3_km2_s2'];duration=(dates[-1]-dates[0])/365.25;ceiling=c3_ceiling(route['bodies'],c)
    window=c.get('arrival_window_jd');violation=bool(window and not window[0]<=dates[-1]<=window[1])
    passed=(q['feasible'] and 0<p['pair_gap_hours']<=c['lunar_earth_max_gap_hours']+1e-7 and c['launch_jd'][0]<=dates[0]<=c['launch_jd'][1]
        and c['effective_min_c3']<=c3<=ceiling and duration<=c['max_years'] and q['arrival_vinf_kms']<=c['max_arrival_vinf_kms']
        and not violation and all(f['passes_turn_screen'] and f['passes_speed_tolerance'] for f in flies))
    passed=passed and total<=c['max_dsm_kms']+1e-9 and peak<=c['max_single_dsm_kms']+1e-9
    identifier=hashlib.sha256(json.dumps(serial(dict(sequence=route['id'],dates=dates,controls=q['controls'])),sort_keys=True).encode()).hexdigest()[:12]
    return serial(dict(id=identifier,sequence=route['id'],status='passes_screening' if passed else 'feasible_outside_limits',
        bodies=bodies,dates_jd_tdb=dates,branches=q['reference']['branches'],lunar_departure=q,lunar_mode='paired_return',
        lunar_pair_gap_hours=p['pair_gap_hours'],launch_date=calendar(dates[0]),arrival_date=calendar(dates[-1]),duration_years=duration,
        launch_c3_km2_s2=c3,launch_vinf_kms=math.sqrt(c3),launch_vinf_vector_kms=q['launch_vinf_vector_kms'],
        launch_c3_definition='Sun-centered Lambert launch velocity relative to Earth before the solar loop; finite launch escape not yet targeted.',
        arrival_vinf_kms=q['arrival_vinf_kms'],arrival_vinf_vector_kms=np.asarray(arcs[-1]['arrival_velocity'])-states[-1][3:],
        requested_min_c3=c['min_c3'],effective_min_c3=c['effective_min_c3'],effective_max_c3=ceiling,arrival_date_violation=violation,
        total_dsm_kms=total,cruise_dsm_kms=total,powered_flyby_delta_v_kms=0.,max_single_dsm_kms=peak,max_powered_flyby_kms=0.,
        modeled_maneuver_total_kms=total,maneuver_budget_complete=True,budget_complete=True,unresolved_flyby_count=0,
        total_unresolved_vinf_mismatch_mps=sum(f['speed_mismatch_mps'] for f in flies),max_vinf_mismatch_mps=max(f['speed_mismatch_mps'] for f in flies),
        min_turn_margin_deg=min(f['turn_margin_deg'] for f in flies),periapsis_violation=any(not f['passes_turn_screen'] for f in flies),
        powered_geometry_valid=None,dsms=dsms,event_burns=[],flybys=flies,segments=cruise_arcs(q),outer_approaches=[],discovered_unix=time.time(),nbody_validated=False,
        events=[dict(body=b,julian_date_tdb=t,date=calendar(t),planet_state_km_kms=s) for b,t,s in zip(bodies,dates,states)],
        lunar_note=f"Coupled lunar–Earth return: Moon then Earth in {p['pair_gap_hours']:.3f} hours. Initial solar-loop launch uses the standard Lambert C3 estimate. Subsequent planetary assists are asymptotic screens; finite export preserves the paired encounter and lists later patch corrections."))


def card_data(q,ep,cancel=None):
    from live_gallery import RenderPreempted
    paths=[];arcs=q['lunar_departure']['arcs']
    for i,arc in enumerate([p for a in arcs for p in a.get('pieces',[a])]):
        if cancel and cancel():raise RenderPreempted()
        paths.append([(kepler(np.asarray(arc['r']),np.asarray(arc['v']),float(t))[0]/AU).tolist() for t in np.linspace(0,(arc['end_jd']-arc['start_jd'])*DAY,180)])
        if abs(arc['end_jd']-arcs[0]['end_jd'])<1e-9:paths.append((np.asarray(q['lunar_departure_preview'])[:,1:4]/AU).tolist())
    times=np.linspace(q['dates_jd_tdb'][0],q['dates_jd_tdb'][-1],250)
    orbits=[dict(body=b,points=[(ep.state(b,t)[:3]/AU).tolist() for t in times]) for b in dict.fromkeys(q['bodies']) if b!='Moon']
    return dict(q,paths=paths,planet_paths=orbits)


def search_route(c,route,ep,output,cancel,progress,accept):
    from lunar_search import reference_pool
    from mission_search import run,normalize,resolve_route,load_database,prepare
    from lunar_event_windows import references
    from extensive_search import lunar_sources,lunar_controls
    pool=references(c,route,ep.state) if c.get('lunar_event_windows') else reference_pool(c,route,lunar_sources(output))
    if not pool:
        progress('Finding a returning-Earth '+route['base_sequence']+' starter for the paired Moon–Earth encounter…')
        base=resolve_route(route['base_sequence'],load_database());raw=dict(c,sequences=[base['id']],min_c3=0,max_c3=c['max_c3']+4,local_refinement=None)
        for key in ('effective_min_c3','launch_jd','event_windows_jd','arrival_window_jd'):raw.pop(key,None)
        config=normalize(raw,output);child=output/('paired_source_'+route['base_sequence']);prepare(config,[base],stop_file=output/'stop.request')
        run(config,[base],child,managed=True,stop_file=output/'stop.request')
        data=json.loads((child/'results.json').read_text(encoding='utf-8'))
        pool=[{k:q[k] for k in ('bodies','dates_jd_tdb','branches','launch_c3_km2_s2')} for q in data['candidates'][:8]]
    for ref_index,reference in enumerate(pool):
        if cancel():raise InterruptedError('Lunar–Earth pair search stopped')
        register_target(dict(name='Moon',id='301',command='301',kind='natural_satellite',parent_body='Earth'))
        epoch=reference['dates_jd_tdb'][1]
        relative=cached_vectors(c['cache'],'Moon',epoch-35,epoch+35,.125,lambda msg,**kw:progress(msg),cancel,399)
        moon=lambda t:relative.state('Moon',t)
        model=PairProblem(reference,ep.state,moon,c['lunar_flyby_altitude_km'],c,cancel,dsm_legs=route['dsm_legs'])
        origin=ep.state('Earth',reference['dates_jd_tdb'][0]);earth=ep.state('Earth',epoch)
        _,v=lambert(origin[:3],earth[:3],epoch-reference['dates_jd_tdb'][0],reference['branches'][0]);axis=unit(v-earth[3:])
        offsets=sorted(np.linspace(-24,24,17),key=lambda dt:moon(model.epoch+dt)[:3]@axis/np.linalg.norm(moon(model.epoch+dt)[:3]))[:5]
        best=c.get('lunar_refinement',{}).get('candidate') if c.get('lunar_refinement') else None
        guesses=[]
        for d in offsets:
            for b in [0.,math.pi/2,math.pi,3*math.pi/2]:
                try:guesses.append(model.initial(d,b))
                except (ValueError,RuntimeError,OverflowError,ZeroDivisionError):continue
        guesses=lunar_controls(output,reference,route['dsm_legs'],paired=True)+guesses
        library=RESOURCE_ROOT/'departure_seeds/lunar_departure_studies.json'
        if library.exists():
            items=json.loads(library.read_text(encoding='utf-8')).get('missions',[])
            warm=[np.asarray(item['controls'],float) for item in items if item.get('model_kind')=='lunar_earth_pair' and item['reference']==reference and item.get('dsm_legs',[])==route['dsm_legs']]
            guesses=warm+guesses
        if best:guesses=[np.asarray(best['lunar_departure']['controls'],float)]+guesses[:4]
        for i,seed in enumerate(guesses):
            progress(f'{route["id"]}: paired Moon→Earth return, starter {ref_index+1}/{len(pool)}, geometry {i+1}/{len(guesses)}; maximum separation {c["lunar_earth_max_gap_hours"]:g} h…')
            attempt=dict(sequence=route['id'],reference=reference,model_kind='lunar_earth_pair',initial_controls=np.asarray(seed).tolist(),started_unix=time.time())
            def log(**details):
                with (output/'lunar_optimizer_attempts.jsonl').open('a',encoding='utf-8') as f:f.write(json.dumps(serial(dict(attempt,finished_unix=time.time(),**details)),allow_nan=False)+'\n')
            try:
                result=model.solve(seed,min(1200 if (output/'extensive_seed_results.json').is_file() else 250,c['max_nfev']))
                log(outcome='connected' if result['feasible'] else 'not_connected',controls=result['controls'],maximum_velocity_gap_mps=result['maximum_velocity_gap_mps'],pair_gap_hours=result['patch']['pair_gap_hours'])
                if not result['feasible']:continue
                audit=audit_pair(result,ep.state,moon,c)
                if not audit['passed']:continue
                result['numerical_audit']=audit;q=candidate(result,route,c,ep.state,moon)
                if c.get('lunar_refinement') and max(abs(a-b) for a,b in zip(q['dates_jd_tdb'],c['lunar_refinement']['candidate']['dates_jd_tdb']))>c['lunar_refinement']['days']:continue
                if best and best['status'].startswith('passes') and not q['status'].startswith('passes'):continue
                if best and q['status']==best['status'] and q['launch_c3_km2_s2']>=best['launch_c3_km2_s2']:continue
                q['lunar_departure_preview']=pair_samples(result,ep.state,moon).tolist()
                accept(q,best);best=q
            except (ValueError,RuntimeError,OverflowError,ZeroDivisionError) as exc:log(outcome='error',message=str(exc));continue
