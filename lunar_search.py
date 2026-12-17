"""Main chemical-search adapter for E-Mo planetary routes.

Mo is a finite Earth/Moon departure stage, never a Sun-only Lambert waypoint.
Search results retain that stage verbatim for inspection and later export work.
"""
import hashlib,json,math,time
from pathlib import Path
import numpy as np
from app_paths import RESOURCE_ROOT
from ephemeris import BODIES,DAY,AU,MU_SUN,atomic_json,calendar
from horizons_targets import register_target
from relative_ephemeris import cached_vectors
from dynamics import lambert,flyby,kepler
from lunar_departure import DepartureProblem,audit_departure,departure_samples,MOON_RADIUS
from lunar_departure_worker import serial


def reference_pool(config,route,extra=()):
    """Distinct launch-month/branch starters from bundled and local records."""
    if config.get('lunar_event_windows'):
        # Returning-Earth starters are built against the prepared ephemerides
        # in the pair adapter. Early departures use the same explicit dates.
        from lunar_event_windows import references
        from mission_search import get_ephemerides
        return references(config,route,get_ephemerides(config,[route]).state)
    local=config.get('lunar_refinement')
    if local:return [local['candidate']['lunar_departure']['reference']]
    from mission_search import HERE
    base=route['base_sequence'];pool=[];seen=set()
    for old in extra:
        ref=old.get('reference') or {}
        if ref.get('bodies')==route['bodies'] and (old.get('model_kind')=='lunar_earth_pair')==(route.get('lunar_mode')=='paired_return') and config['launch_jd'][0]-35<=ref['dates_jd_tdb'][0]<=config['launch_jd'][1]+35:
            pool.append(ref)
    studies=RESOURCE_ROOT/'departure_seeds/lunar_departure_studies.json'
    if studies.exists():
        for item in json.loads(studies.read_text(encoding='utf-8')).get('missions',[]):
            ref=item['reference'];dates=ref['dates_jd_tdb']
            if ref['bodies']==route['bodies'] and config['launch_jd'][0]-35<=dates[0]<=config['launch_jd'][1]+35 and item.get('launch_c3_km2_s2',ref['launch_c3_km2_s2'])<=config['max_c3']+4.:
                pool.append(ref)
    paths=[RESOURCE_ROOT/'community_seed_catalog.json',RESOURCE_ROOT/'docs/data/community_seed_catalog.json']
    for path in paths:
        if not path.exists():continue
        data=json.loads(path.read_text(encoding='utf-8'));records=data.get('candidates',[]) if isinstance(data,dict) else data
        for r in records:
            if r.get('sequence')!=base or r.get('classification')=='red':continue
            metrics=r.get('metrics',{});dates=r.get('dates_jd_tdb',[])
            if not dates or not config['launch_jd'][0]-35<=dates[0]<=config['launch_jd'][1]+35:continue
            energy=metrics.get('launch_c3_km2_s2',math.inf)
            if energy>config['max_c3']+4.:continue
            pool.append(dict(bodies=route['bodies'],dates_jd_tdb=dates,branches=r['branches'],launch_c3_km2_s2=energy))
    for root in sorted((HERE/'runs').glob('*'),key=lambda p:p.stat().st_mtime,reverse=True)[:40]:
        for path in list((root/'candidates').glob('*.json'))[:500]:
            if path.name.endswith(('.card.json','.preview_requested.json','.plot_error.json','.render_pending.json')):continue
            try:r=json.loads(path.read_text(encoding='utf-8'))
            except (ValueError,OSError):continue
            if r.get('sequence')!=base or r.get('dsms') or r.get('lunar_departure') or not r.get('status','').startswith('passes'):continue
            dates=r['dates_jd_tdb'];energy=r['launch_c3_km2_s2']
            if config['launch_jd'][0]-35<=dates[0]<=config['launch_jd'][1]+35 and energy<=config['max_c3']+4.:
                pool.append({k:r[k] for k in ('bodies','dates_jd_tdb','branches','launch_c3_km2_s2')})
    # On a retry, start with the smallest previous gap rather than the
    # lowest-energy unsolved family.
    priority = [old.get('reference') for old in extra] if config.get('guided_search') else []
    pool.sort(key=lambda r:(priority.index(r) if r in priority else len(priority),r['launch_c3_km2_s2']))
    result=[]
    for r in pool:
        if config.get('guided_search'):
            from guided_search import branch_key
            if len(r['branches'])!=len(route['branch_options']) or any(branch_key(b) not in map(branch_key,options)
                    for b,options in zip(r['branches'],route['branch_options'])):continue
        key=(calendar(r['dates_jd_tdb'][0])[:7],json.dumps(r['branches']))
        if key not in seen:seen.add(key);result.append(r)
    return result[:max(4,min(64 if extra else 24,config['refinements_per_sequence']))]


def candidate(result,route,config,solar,moon):
    from trajectory_policy import c3_ceiling
    p=result['patch'];major=route['bodies'];dates=[p['launch_date'],p['epoch'],*result['dates']]
    bodies=['Earth','Moon',*major[1:]];states=[solar('Earth',dates[0]),solar('Earth',dates[1])+moon(dates[1])]
    states += [solar(b,t) for b,t in zip(major[1:],result['dates'])]
    flies=[dict(body='Moon',event_index=1,julian_date_tdb=p['epoch'],date=calendar(p['epoch']),
        vinf_in_kms=p['moon']['incoming_vinf_kms'],vinf_out_kms=p['moon']['outgoing_vinf_kms'],speed_mismatch_mps=0.,
        turn_angle_deg=p['moon']['turn_deg'],max_turn_deg=p['moon']['turn_deg'],turn_margin_deg=0.,
        minimum_altitude_km=p['moon_altitude_km'],conservative_equal_speed_periapsis_km=MOON_RADIUS+p['moon_altitude_km'],
        conservative_equal_speed_altitude_km=p['moon_altitude_km'],passes_turn_screen=True,passes_speed_tolerance=True,speed_matched_to_1_mm_s=True)]
    arcs=result['arcs']
    for i in range(1,len(arcs)):
        body=major[i];center=solar(body,arcs[i]['start_jd'])
        f=flyby(body,np.asarray(arcs[i-1]['arrival_velocity'])-center[3:],np.asarray(arcs[i]['v'])-center[3:],
            config['minimum_altitude_km'].get(body,200.),config['vinf_tolerance_mps'])
        f.update(event_index=i+1,julian_date_tdb=arcs[i]['start_jd'],date=calendar(arcs[i]['start_jd']));flies.append(f)
    from lunar_dsm import cruise_arcs
    dsms=[dict(b,leg_index=b['leg_index']+1) for b in result.get('dsms',[])];total=sum(b['magnitude_kms'] for b in dsms);peak=max((b['magnitude_kms'] for b in dsms),default=0.)
    energy=p['launch_c3_km2_s2'];duration=(dates[-1]-dates[0])/365.25
    ceiling=c3_ceiling(route['bodies'],config)
    passed=(result['feasible'] and config['launch_jd'][0]<=dates[0]<=config['launch_jd'][1] and config['effective_min_c3']<=energy<=ceiling
        and duration<=config['max_years'] and result['arrival_vinf_kms']<=config['max_arrival_vinf_kms']
        and all(f['passes_turn_screen'] and f['passes_speed_tolerance'] for f in flies))
    window=config.get('arrival_window_jd');arrival_violation=bool(window and not window[0]<=dates[-1]<=window[1])
    passed=passed and 0<(p['epoch']-p['launch_date'])*24<=config['lunar_earth_max_gap_hours']+1e-7 and not arrival_violation and total<=config['max_dsm_kms']+1e-9 and peak<=config['max_single_dsm_kms']+1e-9
    identity=dict(sequence=route['id'],dates=dates,controls=result['controls'])
    identifier=hashlib.sha256(json.dumps(serial(identity),sort_keys=True).encode()).hexdigest()[:12]
    return serial(dict(id=identifier,sequence=route['id'],bodies=bodies,dates_jd_tdb=dates,branches=result.get('branches',[]),
        lunar_departure=result,status='passes_screening' if passed else 'feasible_outside_limits',
        launch_date=calendar(dates[0]),arrival_date=calendar(dates[-1]),duration_years=duration,
        launch_c3_km2_s2=energy,launch_vinf_kms=math.sqrt(max(0.,energy)),
        launch_c3_definition='Earth-centered parking-departure orbital energy before the lunar assist; kmÂ²/sÂ²',
        arrival_vinf_kms=result['arrival_vinf_kms'],arrival_vinf_vector_kms=np.asarray(arcs[-1]['arrival_velocity'])-states[-1][3:],
        arrival_date_violation=arrival_violation,launch_vinf_vector_kms=None,
        requested_min_c3=config['min_c3'],effective_min_c3=config['effective_min_c3'],effective_max_c3=ceiling,
        total_dsm_kms=total,cruise_dsm_kms=total,powered_flyby_delta_v_kms=0.,max_single_dsm_kms=peak,max_powered_flyby_kms=0.,
        modeled_maneuver_total_kms=total,maneuver_budget_complete=True,budget_complete=True,unresolved_flyby_count=0,
        total_unresolved_vinf_mismatch_mps=sum(f['speed_mismatch_mps'] for f in flies),
        max_vinf_mismatch_mps=max(f['speed_mismatch_mps'] for f in flies),min_turn_margin_deg=min(f['turn_margin_deg'] for f in flies),
        periapsis_violation=any(not f['passes_turn_screen'] for f in flies),powered_geometry_valid=None,
        dsms=dsms,event_burns=[],flybys=flies,segments=cruise_arcs(result),outer_approaches=[],
        events=[dict(body=b,julian_date_tdb=t,date=calendar(t),planet_state_km_kms=s) for b,t,s in zip(bodies,dates,states)],
        discovered_unix=time.time(),nbody_validated=False,
        lunar_note='Finite unpowered lunar departure; later planetary assists use asymptotic screens. No hidden SOI burns. Finite export preserves this lunar section; later planetary patches report their additional corrections.'))


def card_data(q,ep,cancel=None):
    from live_gallery import RenderPreempted
    if q['lunar_departure'].get('model_kind')=='lunar_earth_pair':
        from lunar_earth_pair_search import card_data as paired_card
        return paired_card(q,ep,cancel)
    result=q['lunar_departure'];p=result['patch']
    register_target(dict(name='Moon',id='301',command='301',kind='natural_satellite',parent_body='Earth'))
    # The exact departure samples are persisted with the candidate. No download
    # or reconstruction of a different Moon geometry occurs during rendering.
    rows=np.asarray(q['lunar_departure_preview'],float)
    paths=[(rows[:,1:4]/AU).tolist()]
    from lunar_dsm import cruise_arcs
    for arc in [p for a in result['arcs'][1:] for p in a.get('pieces',[a])]:
        if cancel and cancel():raise RenderPreempted('Preview superseded')
        paths.append([(kepler(np.asarray(arc['r']),np.asarray(arc['v']),float(t))[0]/AU).tolist()
            for t in np.linspace(0,(arc['end_jd']-arc['start_jd'])*DAY,160)])
    times=np.linspace(q['dates_jd_tdb'][0],q['dates_jd_tdb'][-1],250)
    orbits=[dict(body=b,points=[(ep.state(b,t)[:3]/AU).tolist() for t in times]) for b in dict.fromkeys(q['bodies']) if b in BODIES]
    return dict(q,paths=paths,planet_paths=orbits)


def run(config,routes,output,resume=False,stop_file=None,managed=False,reference_limit=None,geometry_limit=None,database_gate=None):
    from mission_search import run as chemical_run,get_ephemerides
    from live_gallery import LiveGallery
    output=Path(output);output.mkdir(parents=True,exist_ok=True);began=time.monotonic()
    if (output/'results.json').exists() and not resume:raise ValueError('Saved lunar search already exists; choose another output or use resume.')
    stop_file=Path(stop_file or output/'stop.request');cancel=stop_file.exists
    atomic_json(output/'run_manifest.json',dict(config=config,routes=routes,source='Main interplanetary finite Moon-departure search'))
    ep=get_ephemerides(config,routes);saved=[];near=[];completed=0
    if config.get('guided_search') and not config.get('lunar_refinement'):
        from guided_search import recall
        starters=recall(output,{r['id'] for r in routes if r.get('lunar_departure')})
        if starters:atomic_json(output/'guided_lunar_sources.json',starters)
    if config.get('lunar_refinement'):
        baseline=config['lunar_refinement']['candidate'];(saved if baseline['status'].startswith('passes') else near).append(baseline)
    if resume and (output/'results.json').exists():
        old=json.loads((output/'results.json').read_text(encoding='utf-8'));saved=old.get('candidates',[]);near=old.get('near_misses',[])
    normal=[r for r in routes if not r.get('lunar_departure')]
    if normal:
        child=output/'chemical_routes'
        if (output/'extensive_seed_results.json').is_file():
            import shutil
            child.mkdir(exist_ok=True);shutil.copy2(output/'extensive_seed_results.json',child/'extensive_seed_results.json')
        chemical_run(config,normal,child,stop_file=stop_file,managed=managed)
        old=json.loads((child/'results.json').read_text(encoding='utf-8'));saved.extend(old['candidates']);near.extend(old['near_misses'])
    live=LiveGallery(output,ep,deferred=managed,config=config)
    def publish(message,final=False):
        summary=dict(candidates=saved,near_misses=near,distinct_accepted=len(saved),raw_accepted=len(saved),completed_jobs=completed,
            model='Finite Earth/Moon departure and Sun-only cruise; subsequent planetary assists screened asymptotically',nbody_validated=False)
        atomic_json(output/'results.json',summary)
        live.update(summary,dict(state='stopped' if cancel() else 'finished' if final else 'running',completed_jobs=completed,
            compute_stage=message,elapsed_seconds=time.monotonic()-began),final=final)
    publish('Preparing lunar departure route startersâ€¦')
    from community import download_candidates,CommunitySync
    lunar_routes=[r for r in routes if r.get('lunar_departure')]
    online=download_candidates(config,lunar_routes,ep,stop_file=stop_file)
    for group,key in ((saved,'accepted'),(near,'near_misses')):
        known={q['id'] for q in saved+near}
        group.extend(q for q in online[key] if q['id'] not in known)
    publish('Verified saved lunar routes; preparing local search.')
    if database_gate is not None:
        matches=[q for q in saved if q.get('community_source')]
        report=dict(passing_matches=len(matches),online_matches=sum(q['community_source']['library']=='online' for q in matches),
            bundled_matches=sum(q['community_source']['library']=='bundled' for q in matches),online_status=online['online_status'],
            downloaded_records=online['downloaded_records'],all_user_limits_revalidated=True)
        atomic_json(output/'database_first.json',report)
        proceed=database_gate(report);report['cpu_search_started']=bool(proceed);atomic_json(output/'database_first.json',report)
        if not proceed:
            publish('Using independently verified repository Moon routes; local optimizer skipped.',final=True)
            return output/'index.html'
    sharing=CommunitySync(config,lunar_routes)
    try:
        for route in [r for r in routes if r.get('lunar_departure')]:
            if cancel():break
            from lunar_resonance import search as search_loops
            connected = False
            for q in search_loops(config,route,ep,cancel,publish):
                connected = True
                if not any(old['id']==q['id'] for old in saved):
                    saved.append(q)
                    sharing.offer(q)
                    publish(route['id']+' · Verified the solar DSM and both Earth/Moon boundaries')
            if connected:
                completed+=1
                continue
            if route.get('lunar_mode')=='paired_return':
                from lunar_earth_pair_search import search_route
                def accept_pair(q,old):
                    if old:
                        for group in (saved,near):group[:]=[row for row in group if row['id']!=old['id']]
                    (saved if q['status'].startswith('passes') else near).append(q)
                    sharing.offer(q)
                    publish(route['id']+': connected paired lunar–Earth return found.')
                search_route(config,route,ep,output,cancel,publish,accept_pair)
                completed+=1
                continue
            from extensive_search import lunar_sources,lunar_controls
            pool=reference_pool(config,route,lunar_sources(output))
            from guided_search import lunar_starters
            starters=lunar_starters(pool,config,route,ep,output,cancel,publish,
                lambda:any(q['sequence']==route['id'] for q in saved),reference_limit)
            for ref_number,ref_total,reference in starters:
                if cancel():break
                start=reference['dates_jd_tdb'][0]
                register_target(dict(name='Moon',id='301',command='301',kind='natural_satellite',parent_body='Earth'))
                def progress(message,**kw):publish(message)
                relative=cached_vectors(config['cache'],'Moon',start-36,start+40,.125,progress,cancel,399)
                moon=lambda t:relative.state('Moon',t)
                from trajectory_policy import c3_ceiling
                constraints=dict(config,max_c3=c3_ceiling(route['bodies'],config))
                model=DepartureProblem(reference,ep.state,moon,parking_altitude=config['lunar_parking_altitude_km'],moon_altitude=config['lunar_flyby_altitude_km'],
                    retime_days=[min(100.,18+25*i) for i in range(len(reference['bodies'])-1)],cancel=cancel,constraints=constraints,dsm_legs=route['dsm_legs'])
                y=ep.state('Earth',start);va,_=lambert(y[:3],ep.state(reference['bodies'][1],reference['dates_jd_tdb'][1])[:3],reference['dates_jd_tdb'][1]-start,reference['branches'][0])
                axis=va-y[3:];axis/=np.linalg.norm(axis)
                phases=sorted(np.linspace(-24.,24.,17),key=lambda d:-moon(model.epoch+d)[:3]@axis/np.linalg.norm(moon(model.epoch+d)[:3]))
                seeds=[model.initial(float(phase),beta) for phase in phases[:5] for beta in [0.,math.pi,math.pi/2,3*math.pi/2]]
                seeds=lunar_controls(output,reference,route['dsm_legs'])+seeds
                library=RESOURCE_ROOT/'departure_seeds/lunar_departure_studies.json'
                if library.exists():
                    from lunar_seed_library import warm_controls
                    seeds=warm_controls(json.loads(library.read_text(encoding='utf-8')).get('missions',[]),reference,dsm_legs=route['dsm_legs'])+seeds
                if config.get('lunar_refinement'):seeds=[np.asarray(config['lunar_refinement']['candidate']['lunar_departure']['controls'],float)]+seeds[:4]
                if geometry_limit is not None:seeds=seeds[:geometry_limit]
                best=next((q for q in saved+near if q.get('lunar_departure') and q['sequence']==route['id'] and
                    abs(q['lunar_departure']['patch']['epoch']-q['lunar_departure']['controls'][0]-4-reference['dates_jd_tdb'][0])<1e-7),None)
                from guided_search import lunar_trials
                for trial,seed,repair,seed_index in lunar_trials(model,route,seeds,publish):
                    if cancel():break
                    if repair:publish(f'{route["id"]}: starter {ref_number}/{ref_total}, lunar geometry {seed_index+1}/{len(seeds)}; matching finite SOI velocitiesâ€¦')
                    attempt=dict(sequence=route['id'],reference=trial.reference,initial_controls=np.asarray(seed).tolist(),started_unix=time.time())
                    def log_attempt(**values):
                        with (output/'lunar_optimizer_attempts.jsonl').open('a',encoding='utf-8') as stream:
                            stream.write(json.dumps(serial(dict(attempt,finished_unix=time.time(),**values)),allow_nan=False)+'\n')
                    try:
                        result=trial.solve(seed,min(1200 if (output/'extensive_seed_results.json').is_file() else 250,config['max_nfev']))
                        log_attempt(outcome='connected' if result['feasible'] else 'not_connected',controls=result['controls'],
                            launch_c3_km2_s2=result['patch']['launch_c3_km2_s2'],maximum_velocity_gap_mps=result['maximum_velocity_gap_mps'],parking_radius_error_km=result['parking_radius_error_km'])
                        if not result['feasible']:
                            if repair:repair(result['controls'])
                            continue
                        result['numerical_audit']=audit_departure(result,lambda t:ep.state('Earth',t),moon,ep.state)
                        if not result['numerical_audit']['passed']:continue
                        result['branches']=reference['branches']
                        result['reference']=trial.reference
                        q=candidate(result,route,config,ep.state,moon)
                        if q['launch_c3_km2_s2']<0:continue
                        if config.get('lunar_refinement') and max(abs(a-b) for a,b in zip(q['dates_jd_tdb'],config['lunar_refinement']['candidate']['dates_jd_tdb']))>config['lunar_refinement']['days']:continue
                        if best is not None:
                            if best['status'].startswith('passes') and not q['status'].startswith('passes'):continue
                            if q['status']==best['status'] and q['launch_c3_km2_s2']>=best['launch_c3_km2_s2']:continue
                        q['lunar_departure_preview']=departure_samples(result,lambda t:ep.state('Earth',t),moon).tolist()
                        if best is not None:
                            for group in (saved,near):group[:]=[row for row in group if row['id']!=best['id']]
                        best=q;(saved if q['status'].startswith('passes') else near).append(q)
                        sharing.offer(q)
                        publish(f'{route["id"]}: connected lunar route found; continuing other geometriesâ€¦')
                    except (ValueError,RuntimeError,OverflowError,ZeroDivisionError) as exc:
                        log_attempt(outcome='error',message=str(exc));continue
                completed+=1
    finally:
        sharing.close(wait_seconds=15.)
        publish('Lunar search stopped; saved candidates retained.' if cancel() else 'Lunar search complete.',final=True)
        if not managed:
            cards=[]
            from live_gallery import card_data as common_card
            for q in saved+near:cards.append(common_card(q,ep))
            template=(RESOURCE_ROOT/'gallery.html').read_text(encoding='utf-8')
            payload=json.dumps(dict(candidates=cards,meta=dict(model='Finite lunar-departure studies; downstream planetary flyby screening',nbody_validated=False)),allow_nan=False).replace('<','\\u003c')
            (output/'index.html').write_text(template.replace('/*__DATA__*/',payload),encoding='utf-8')
    return output/'index.html'
