"""Build Lambert seeds by matching successive excess speeds before local fitting.

The roots are provisional. Only the normal full trajectory model, and for Mo
routes its separate finite-arc replay, can promote them to passing candidates.
"""
from copy import copy
from functools import lru_cache
import math
import numpy as np
from scipy.optimize import brentq
from dynamics import flyby, lambert
from ephemeris import BODIES

INVALID = (ValueError, RuntimeError, ArithmeticError, AssertionError)
PERIOD = {'Mercury':87.969, 'Venus':224.701, 'Earth':365.25636, 'Mars':686.98,
          'Jupiter':4332.59, 'Saturn':10759.2}


def roots(fun, lo, hi, period=None, cancel=lambda:False):
    """Bracket in elapsed days. Reject discontinuities, including Lambert folds."""
    if hi < lo:
        return
    grid = set(np.linspace(lo, hi, min(145, math.ceil((hi-lo)/5)+1)))
    if period:
        for k in range(max(1, math.ceil((lo-1)/period)), int((hi+1)/period)+1):
            for delta in (0., .0001, .001, .01, .1, 1.):
                grid.update(x for x in (period*k-delta, period*k+delta) if lo <= x <= hi)
    last = None
    found = []
    for index, day in enumerate(sorted(grid)):
        if index % 32 == 0 and cancel():
            raise InterruptedError('Stopped during flyby date scan')
        try:
            error = float(fun(day))
            if not math.isfinite(error):
                raise ValueError('Nonfinite speed')
        except INVALID:
            last = None
            continue
        previous, last = last, (day, error)
        if abs(error) < 1e-7:
            root = day
        elif previous and previous[1]*error < 0:
            try:
                root = brentq(fun, previous[0], day, xtol=1e-10)
                if not abs(fun(root)) < 1e-6:
                    continue
            except INVALID:
                continue
        else:
            continue
        if not found or root-found[-1] > 1e-4:
            found.append(float(root))
            yield float(root)


def matches(solar, body, epoch, velocity, target, branch, bounds, c, cancel, reverse=False):
    """Given one asymptote, find times giving a compatible other asymptote."""
    state = solar(body, epoch)
    speed = np.linalg.norm(velocity)
    def transfer(days):
        other = solar(target, epoch-days if reverse else epoch+days)
        if reverse:
            v, w = lambert(other[:3], state[:3], days, branch)
            return w-state[3:], v-other[3:]
        v, w = lambert(state[:3], other[:3], days, branch)
        return v-state[3:], w-other[3:]
    def error(days):
        return np.linalg.norm(transfer(days)[0])-speed
    floor = c['minimum_altitude_km'].get(body, BODIES[body][3])
    period = PERIOD.get(body) if body == target else None
    for days in roots(error, *bounds, period, cancel):
        try:
            local, far = transfer(days)
            turn = flyby(body, velocity, local, floor, c['vinf_tolerance_mps'])
            yield days, far, turn['turn_margin_deg']
        except INVALID:
            continue


def arrival_bounds(c, route, start, launch):
    lo, hi = route['leg_days'][-1]
    if c.get('lunar_event_windows'):
        a,b = c['lunar_event_windows']['bodies'][-1]
        lo,hi = a-start,b-start
    elif c.get('event_windows_jd') or c.get('arrival_window_jd'):
        a,b = c['event_windows_jd'][-1] if c.get('event_windows_jd') else c['arrival_window_jd']
        lo,hi = a-start,b-start
    return max(lo, 1e-5), min(hi, launch+c['max_years']*365.25-start)


class LunarRetries:
    """Keep a near miss's finite Moon geometry. Solve a different final coast,
    then refit every free control together. Never change an explicit window."""
    def __init__(self, model, route):
        self.model = model
        self.route = route
        self.seen = set()

    def alternatives(self, controls):
        model, route = self.model, self.route
        c = model.constraints
        paired = route['lunar_mode']=='paired_return'
        if (not c.get('guided_search') or c.get('lunar_refinement') or
                len(model.dates) < 2 or len(self.seen) >= 4):
            return []
        try:
            result = model.trial(np.asarray(controls))
        except INVALID:
            return []
        start = result['dates'][-2]
        launch = result['launch_date'] if paired else result['patch']['launch_date']
        body, target = route['bodies'][-2:]
        velocity = result['arcs'][-2]['arrival_velocity']-model.solar(body, start)[3:]
        bounds = arrival_bounds(c, route, start, launch)
        options = []
        for day, far, margin in matches(model.solar, body, start, velocity, target,
                model.reference['branches'][-1], bounds, c, model.cancel):
            end = start+day
            if margin < 0 or abs(end-result['dates'][-1]) < .1:
                continue
            score = max(0., np.linalg.norm(far)-c['max_arrival_vinf_kms'])
            options.append((score, day, end))
        retries = []
        for _, _, end in sorted(options):
            key = (round(start), round(end))
            if key in self.seen:
                continue
            self.seen.add(key)
            # Center the local solver on the new root. Keep the original model
            # and the reference used by all the other attempts unchanged.
            trial = copy(model)
            trial.dates = model.dates.copy()
            trial.dates[-1] = end
            trial.reference = dict(model.reference, dates_jd_tdb=[*model.reference['dates_jd_tdb'][:-1], end])
            x = np.array(controls, dtype=float)
            x[model.primary_dimension-1] = 0.
            final = len(route['bodies'])-2
            if final in model.dsm_legs:
                k = model.primary_dimension+4*model.dsm_legs.index(final)
                x[k:k+4] = [.5,0.,0.,0.]
            retries.append((trial, x))
            if len(retries) >= 2 or len(self.seen) >= 4:
                break
        return retries

def branch_key(branch):
    return tuple(branch[:2]) + (branch[2] if len(branch)>2 else True,)


@lru_cache(maxsize=1)
def bundled_routes():
    """Read the installed numeric catalog once per process, with no web query."""
    import json
    from app_paths import RESOURCE_ROOT
    try:
        rows = json.loads((RESOURCE_ROOT/'community_seed_catalog.json').read_text(encoding='utf-8'))['candidates']
    except (OSError, ValueError, KeyError):
        return []
    return [(r['body_ids'],r['dates_jd_tdb'],r['branches']) for r in rows
            if r.get('classification')=='pass' and not r.get('dsm_controls') and not r.get('lunar_solution')]


def _controls(model, dates, branches):
    """Encode physical dates using this search's windows and DSM coordinates."""
    from community import record_variables, body_ids
    record = dict(schema_version=1, sequence=model.route['id'], body_ids=body_ids(model.config, model.route),
                  branches=branches, dates_jd_tdb=dates,
                  dsm_controls=[dict(leg_index=i, fraction=.8, departure_offset_kms=[0.,0.,0.])
                                for i in model.dsm_legs])
    return record_variables(record,model)[0]


def _diverse(rows, count):
    """Round-robin across launch months and winding choices."""
    groups = {}
    for row in sorted(rows,key=lambda r:r[0]):
        _, dates, branches, _ = row
        key = (int(dates[0]/30),tuple(map(branch_key,branches)))
        groups.setdefault(key,[]).append(row)
    selected = []
    while groups and len(selected)<count:
        for key, bucket in list(groups.items()):
            selected.append(bucket.pop(0))
            if not bucket:
                del groups[key]
            if len(selected)>=count:
                break
    return selected


def _window(model, dates):
    i = len(dates)
    c = model.config
    if i == model.n-1:
        return arrival_bounds(c, model.route, dates[-1],dates[0])
    if c.get('event_windows_jd'):
        a,b = c['event_windows_jd'][i]
        return max(1e-5,a-dates[-1]), b-dates[-1]
    lo,hi = model.route['leg_days'][i-1]
    remaining = sum(d[0] for d in model.route['leg_days'][i:-1])
    if not c.get('arrival_window_jd'):
        remaining += model.route['leg_days'][-1][0]
    return lo, min(hi,dates[0]+365.25*c['max_years']-remaining-dates[-1])


def _earth_returns(model, catalog, cancel):
    """Work backwards from a successful Earth-to-target itinerary. Solve
    for a launch that puts us on its first asymptote after an Earth return."""
    from community import body_ids
    c, route = model.config, model.route
    if model.bodies[:2]!=['Earth','Earth'] or model.n<3 or c.get('event_windows_jd'):
        return
    ids = body_ids(c,route)[1:]
    solar = model.ep.state
    seen = set()
    for bodies, dates, branches in catalog:
        if bodies!=ids or len(dates)!=len(ids) or len(branches)!=len(ids)-1:
            continue
        t = dates[0]
        a,b = route['leg_days'][0]
        bounds = max(a,t-c['launch_jd'][1]), min(b,t-c['launch_jd'][0])
        key = (int(t/7),tuple(map(branch_key,branches)))
        if bounds[1]<bounds[0] or key in seen:
            continue
        if any(branch_key(br) not in map(branch_key,opts) for br,opts in zip(branches,route['branch_options'][1:])):
            continue
        if any(not lo<=tb-ta<=hi for ta,tb,(lo,hi) in zip(dates, dates[1:],route['leg_days'][1:])):
            continue
        seen.add(key)
        if len(seen)>32:
            break
        try:
            earth = solar('Earth',t)
            v,_ = lambert(earth[:3],solar(model.bodies[2],dates[1])[:3],dates[1]-t,branches[0])
            for first in route['branch_options'][0]:
                for d,far,margin in matches(solar,'Earth',t,v-earth[3:],'Earth',first,bounds,c,cancel,reverse=True):
                    if model.c3_in_bounds(far@far) and margin>=-15:
                        yield [t-d,*dates],[first,*branches]
        except INVALID:
            continue


def solar_candidates(model, supplied, cancel, progress, catalog=None):
    """Bounded leg-by-leg construction. Retain several launch seasons and
    families even when a slightly cheaper route has already connected."""
    from community import body_ids
    from mission_search import objective_key
    from cost_refinement import feasibility_refine
    c,route = model.config,model.route
    solar = model.ep.state
    options = route['branch_options']
    rng = np.random.default_rng(c['seed'])
    if catalog is None:
        catalog = bundled_routes()
    complete = []
    seen = set()
    width = min(64, max(20,c['refinements_per_sequence']))
    def offer(dates, branches, label, x=None):
        key = (tuple(round(t,5) for t in dates),tuple(map(branch_key,branches)))
        if key in seen:
            return
        try:
            if x is None:
                x = _controls(model,dates,branches)
            q = model.evaluate(x,branches)
            norm = float(np.linalg.norm(model.residual(x,branches)))
        except INVALID:
            return
        seen.add(key)
        q.update(screening_residual_norm=norm, initialization_reference=label)
        complete.append(q)

    progress('Trying alternate arrival dates from saved encounters')
    for old in supplied[:48]:
        if len(old['branches'])!=len(options) or any(branch_key(b) not in map(branch_key,opts)
                for b,opts in zip(old['branches'],options)):
            continue
        try:
            q = model.evaluate(old['x'],old['branches'])
            dates, branches = q['dates_jd_tdb'], q['branches']
            offer(dates,branches,'Saved trajectory',q['x'])
            if model.n<3:
                continue
            body = model.bodies[-2]
            t = dates[-2]
            incoming = np.asarray(q['arrival_velocities_kms'][-2])-solar(body,t)[3:]
            for last in options[-1]:
                for d,_,margin in matches(solar,body,t,incoming,model.bodies[-1],last,
                                    _window(model,dates[:-1]),c,cancel):
                    if margin < -10:
                        continue
                    revised = [*dates[:-1],t+d]
                    family = [*branches[:-1],last]
                    x = _controls(model,revised,family)
                    for j,leg in enumerate(model.dsm_legs):
                        if leg < model.n-2:
                            k = model.n+4*j
                            x[k:k+4] = q['x'][k:k+4]
                    offer(revised, family, 'Retimed final transfer', x)
        except INVALID:
            continue

    if model.bodies[:2]==['Earth','Earth']:
        progress('Solving Earth returns backwards from saved departures')
        for dates,branches in _earth_returns(model,catalog,cancel):
            offer(dates,branches,'Reverse Earth-return match')

    # Reuse the prefix of a *different* destination where the flybys agree.
    # Only coast-only controls are transferred, and each leg is solved anew.
    ids = body_ids(c,route)
    prefixes = {}
    if not c.get('event_windows_jd'):
        for bodies, dates, branches in catalog:
            n = 0
            for u,v in zip(ids[:-1],bodies):
                if u!=v:
                    break
                n+=1
            if n<2 or len(dates)<n or len(branches)<n-1 or not c['launch_jd'][0]<=dates[0]<=c['launch_jd'][1]:
                continue
            if any(branch_key(br) not in map(branch_key,opts) for br,opts in zip(branches[:n-1],options)):
                continue
            if any(not lo<=tb-ta<=hi for ta,tb,(lo,hi) in zip(dates[:n-1],dates[1:n],route['leg_days'])):
                continue
            pool = prefixes.setdefault(n,{})
            key = (int(dates[0]/7),tuple(map(branch_key,branches[:n-1])))
            if len(pool)>=width or key in pool:
                continue
            try:
                partial = np.full(model.dimension,.5)
                first = c['launch_jd']
                if first[1]>first[0]:
                    partial[0]=(dates[0]-first[0])/(first[1]-first[0])
                a,b = route['leg_days'][0]
                partial[1]=(dates[1]-dates[0]-a)/(b-a)
                energy = model.launch_c3(partial, branches)
                if not model.c3_in_bounds(energy):
                    continue
                state = solar(model.bodies[n-1],dates[n-1])
                _,v = lambert(solar(model.bodies[n-2],dates[n-2])[:3],state[:3],
                              dates[n-1]-dates[n-2],branches[n-2])
                pool[key] = (energy/100,dates[:n],branches[:n-1],v-state[3:])
            except INVALID:
                continue

    progress('Scanning launch windows for usable first legs')
    origins = []
    a,b = c['launch_jd']
    launches = [a] if a==b else np.linspace(a,b,min(220,max(36,int((b-a)/12)+1)))
    for t in launches:
        if cancel():
            raise InterruptedError('Stopped during launch scan')
        lo,hi = _window(model,[t])
        if hi<lo:
            continue
        earth = solar('Earth',t)
        grid = [lo] if hi==lo else np.linspace(lo,hi,64)
        for d in grid:
            target = solar(model.bodies[1],t+d)
            for branch in options[0]:
                try:
                    v,w = lambert(earth[:3],target[:3],d,branch)
                    u = v-earth[3:]
                    energy = float(u@u)
                    if not model.c3_in_bounds(energy):
                        continue
                    origins.append((rng.random()+energy/(2*model.c3_maximum),[float(t),float(t+d)],[branch],w-target[3:]))
                except INVALID:
                    continue
    for i in range(2,model.n+1):
        beam = _diverse(origins,width) + list(prefixes.get(i,{}).values())
        if i==model.n:
            for _, dates, branches, _ in beam:
                offer(dates,branches,'Flyby speed match')
            break
        body,target = model.bodies[i-1:i+1]
        progress(f'Matching {body} → {target} · {len(beam)} partial routes')
        origins = []
        for score, dates, branches, incoming in beam:
            for branch in options[i-1]:
                for d,far,margin in matches(solar,body,dates[-1],incoming,target,branch,
                                           _window(model,dates),c,cancel):
                    if margin < -12:
                        continue
                    rank = score+max(0.,-margin)+.03*rng.random()
                    if i==model.n-1:
                        rank += max(0., np.linalg.norm(far)-c['max_arrival_vinf_kms'])
                    origins.append((rank,[*dates,dates[-1]+d],[*branches,branch],far))
    progress(f'Refining {len(complete)} distinct full routes under original limits')
    accepted, near = [], []
    for q in complete:
        (accepted if model.accepted(q) else near).append(q)
    # Avoid spending every nonlinear fit on the same launch week.
    trials = _diverse([(q['screening_residual_norm'],q['dates_jd_tdb'],q['branches'],q)
                       for q in near], min(16,width//2))
    for i,(_,_,branches,q) in enumerate(trials):
        if cancel():
            raise InterruptedError('Stopped during guided refinement')
        progress(f'Fitting all legs together · {i+1}/{len(trials)}')
        try:
            fit = feasibility_refine(model,q['x'],branches,maxiter=min(160,c['max_nfev']))
        except INVALID:
            continue
        if fit is not None:
            fit.update(initialization_reference=q['initialization_reference'],
                       screening_residual_norm=float(np.linalg.norm(model.residual(fit['x'],branches))))
            (accepted if model.accepted(fit) else near).append(fit)
    accepted.sort(key=objective_key(c))
    near.sort(key=lambda q:q['screening_residual_norm'])
    return accepted[:width], near[:12]


def lunar_trials(model,route,seeds,progress):
    """Yield trials and let a failed solve queue speed-matched restarts."""
    retries = LunarRetries(model,route)
    for index,seed in enumerate(seeds):
        extra = []
        def repair(controls):
            extra.extend(retries.alternatives(controls))
        yield model,seed,repair,index
        for trial,x in extra:
            progress(route['id']+' · Trying another speed-matched arrival and refitting all encounters')
            yield trial,x,None,index


def lunar_starters(pool,c,route,ep,output,cancel,progress,succeeded,limit=None):
    """Exhaust matching saved geometry first. Having a seed is not success."""
    seen = set()
    def unique(rows):
        for ref in rows:
            key = (tuple(round(t,5) for t in ref['dates_jd_tdb']),tuple(map(branch_key,ref['branches'])))
            if key in seen:
                continue
            if limit is not None and len(seen)>=limit:
                return
            seen.add(key)
            yield ref
    for rows in (list(unique(pool)),None):
        if rows is None:
            if (c.get('lunar_event_windows') or c.get('lunar_refinement') or cancel()
                    or (limit is not None and len(seen)>=limit)
                    or (pool and (not c.get('guided_search') or succeeded()))):
                return
            if pool:
                progress(route['id']+' · Saved starters missed. Building fresh solar cruise dates')
            rows = list(unique(lunar_base(c,route,ep,output,cancel,progress)))
        total = len(seen)
        for index,ref in enumerate(rows,total-len(rows)+1):
            yield index,total,ref


def lunar_base(c,route,ep,output,cancel,progress):
    """A repeated DSM layout can share its ballistic source. Carry useful
    near misses into the finite solve even if the ballistic model never passed."""
    from pathlib import Path
    import json
    from mission_search import resolve_route,load_database,normalize,prepare,run
    from dynamics import Model
    from extensive_search import staged
    base = resolve_route(route['base_sequence'],load_database())
    paired = route['lunar_mode']=='paired_return'
    child = Path(output)/(('paired_source_' if paired else 'source_')+base['id'])
    stop = Path(output)/'stop.request'
    def read(path):
        return json.loads(path.read_text(encoding='utf-8'))
    if c.get('guided_search'):
        import hashlib
        signature = json.dumps([route['leg_days'],route['branch_options']]).encode()
        cache = child.with_name(child.name+'_guided_'+hashlib.sha256(signature).hexdigest()[:12]+'.json')
        if cache.exists():
            return read(cache)
        progress(route['id']+' · Building solar cruise starters for the Moon encounter')
        model = Model(dict(base,leg_days=route['leg_days'],branch_options=route['branch_options']),c,ep)
        supplied = [q for q in staged(output).get('solar_sources',[]) if q['sequence']==base['id']]
        passed,near = solar_candidates(model,supplied,cancel,lambda msg:progress(route['id']+' · '+msg))
        data = dict(candidates=passed,near_misses=near)
    else:
        data = {}
    if not data.get('candidates'):
        progress('Searching '+base['id']+' for solar cruise starters…')
        raw = dict(c,sequences=[base['id']],local_refinement=None,guided_search=False)
        if not c.get('guided_search'):
            raw.update(min_c3=0.,max_c3=c['max_c3']+4.)
        for key in ('effective_min_c3','launch_jd','event_windows_jd','arrival_window_jd'):
            raw.pop(key,None)
        if c.get('guided_search'):
            raw['route_overrides'] = {base['id']:{k:route[k] for k in ('leg_days','branch_options')}}
            child = cache.with_suffix('')
            base = dict(base,**raw['route_overrides'][base['id']])
        config = normalize(raw,output)
        if not (child/'results.json').exists():
            prepare(config,[base],stop_file=stop)
            run(config,[base],child,managed=True,stop_file=stop)
        if cancel():
            raise InterruptedError('Stopped during solar cruise search')
        previous = read(child/'results.json')
        data = dict(candidates=previous['candidates'],near_misses=[
            *data.get('near_misses',[]),*previous['near_misses']])
    result = []
    seen = set()
    # Ordinary searches retain their original shortlist. Only the guided
    # pass spends time and lunar downloads on unconnected solar cruises.
    for q in [*data['candidates'],*(data['near_misses'] if c.get('guided_search') else [])]:
        dates = q['dates_jd_tdb']
        key = (int(dates[0]/30),tuple(map(branch_key,q['branches'])))
        if key in seen or not math.isfinite(q['launch_c3_km2_s2']):
            continue
        if c.get('guided_search') and not model.c3_in_bounds(q['launch_c3_km2_s2']):
            continue
        result.append({k:q[k] for k in ('bodies','dates_jd_tdb','branches','launch_c3_km2_s2')})
        seen.add(key)
        if len(result)>=8:
            break
    if c.get('guided_search'):
        from ephemeris import atomic_json
        atomic_json(cache,result)
    return result


def remember(output,candidates,config):
    """Small local index of optimizer inputs only. No previews or trajectories."""
    from ephemeris import atomic_json
    from community import body_ids
    from mission_search import routes_for
    if not candidates or config.get('append_flyby'):
        return
    routes = {r['id']:r for r in routes_for(config)}
    saved = []
    seen = set()
    for q in candidates:
        r = routes.get(q['sequence'])
        if not r or not q.get('status','').startswith('passes'):
            continue
        key = (q['sequence'],int(q['dates_jd_tdb'][0]/7),tuple(map(branch_key,q['branches'])))
        if key in seen:
            continue
        seen.add(key)
        if q.get('lunar_departure'):
            solution = q['lunar_departure']
            if not solution.get('numerical_audit',{}).get('passed'):
                continue
            saved.append(dict(sequence=q['sequence'],lunar_departure={
                k:solution[k] for k in ('reference','controls','model_kind','dsm_legs') if k in solution}))
        elif 'x' in q:
            dsms = []
            for index,i in enumerate(r.get('dsm_legs',[])):
                k = len(r['bodies'])+4*index
                offset = (2*np.asarray(q['x'][k+1:k+4])-1)*config['dsm_velocity_box_kms']
                dsms.append(dict(leg_index=i,fraction=.1+.8*q['x'][k],departure_offset_kms=offset.tolist()))
            saved.append(dict(schema_version=1,sequence=q['sequence'],body_ids=body_ids(config,r),
                              dates_jd_tdb=q['dates_jd_tdb'],branches=q['branches'],dsm_controls=dsms))
        if len(saved)>=96:
            break
    if saved:
        atomic_json(output/'guided_starters.json',saved)


def recall(output,sequences):
    """Read recent control indexes independently of network/sharing settings."""
    from pathlib import Path
    import json
    from mission_search import HERE
    paths = list((HERE/'runs').glob('*/guided_starters.json'))
    rows = []
    for path in sorted(paths,key=lambda p:p.parent.name,reverse=True)[:128]:
        if path.parent.resolve()==Path(output).resolve():
            continue
        try:
            data=json.loads(path.read_text(encoding='utf-8'))
            rows.extend(q for q in data if q['sequence'] in sequences)
        except (ValueError,TypeError,KeyError,OSError):
            continue
    return rows


def solar_job(model, supplied, report, identifier,emit=lambda q:None,control=None):
    import time
    from community import record_variables
    start = time.monotonic()
    inputs = []
    for q in supplied:
        try:
            x, branches = (q['x'],q['branches']) if 'x' in q else record_variables(q,model)
            if len(branches)!=model.n-1 or any(branch_key(b) not in map(branch_key,opts)
                    for b,opts in zip(branches,model.route['branch_options'])):
                continue
            inputs.append(dict(x=x,branches=branches))
        except (KeyError,TypeError,ValueError):
            continue
    stop=(__import__('pathlib').Path(control['output'])/'stop.request') if control and control.get('output') else None
    cancel=lambda:bool(stop and stop.exists())
    stats={}
    if model.config.get('deep_search'):
        from deep_search import candidates
        accepted,near,stats=candidates(model,inputs,cancel,report,emit,control)
    else:
        accepted,near = solar_candidates(model,inputs,cancel,report)
    for q in accepted+near:
        q.update(status='passes_configured_patched_conic_screen' if model.accepted(q)
                 else 'near_miss_not_accepted', discovered_unix=time.time())
    return dict(job_id=identifier,sequence=model.route['id'],branch=None,
                random_evaluations=0,valid_random_evaluations=0,accepted=accepted,
                near_misses=near,deep_search_stats=stats,elapsed_seconds=time.monotonic()-start)
