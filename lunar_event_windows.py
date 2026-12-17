"""Date constraints for actual lunar encounters and explicitly marked solar DSMs.

The finite Moon/Earth pair has two distinct closest-approach epochs. Neither
epoch is a substitute for a solar-loop DSM or the Earth SOI boundary time.
"""
import itertools
import math
import re
import numpy as np


def compile_windows(route, windows):
    tokens=re.findall(r'Me|Mo|dv|dV|[EVMJSUN]',route['id'])
    names={'E':'Earth','Mo':'Moon','Me':'Mercury','V':'Venus','M':'Mars','J':'Jupiter','S':'Saturn','U':'Uranus','N':'Neptune'}
    full=[names.get(t,'DSM') for t in tokens];bodies=[name for name in full if name!='DSM']
    if len(windows)==len(full): selected=full
    elif len(windows)==len(bodies): selected=bodies
    else:
        raise ValueError(f"{route['id']}: enter {len(bodies)} encounter windows ({' → '.join(bodies)})"
                         + (f", or {len(full)} windows including DSMs ({' → '.join(full)})" if full!=bodies else '')
                         + f"; received {len(windows)}. Keep Moon and Earth on separate lines.")
    result={'bodies':[],'dsms':{}};major=-1
    for name,window in zip(selected,windows):
        if name=='DSM': result['dsms'][str(major)]=list(window)
        else:
            result['bodies'].append(list(window))
            if name!='Moon':major+=1
    if any(a[0]>=b[1] for a,b in zip(windows,windows[1:])):
        raise ValueError('Encounter/DSM windows must permit increasing dates in sequence order')
    result['names']=bodies
    return result


def dates(model,q):
    p=q['patch']
    if q.get('model_kind')=='lunar_earth_pair':
        pair=[p['epoch'],p['earth_periapsis_jd_tdb']]
        if p.get('earth_first'):pair.reverse()
        return [q['launch_date'],*pair,*q['dates']]
    return [p['launch_date'],p['epoch'],*q['dates']]


def residual_size(model):
    w=model.constraints.get('lunar_event_windows')
    return 2*(len(w['bodies'])+len(w['dsms'])) if w else 0


def residual(model,q):
    w=model.constraints.get('lunar_event_windows')
    if not w:return np.empty(0)
    values=list(zip(dates(model,q),w['bodies']))
    burns={str(b['leg_index']):b['julian_date_tdb'] for b in q.get('dsms',[])}
    values += [(burns[leg],window) for leg,window in w['dsms'].items()]
    # A one-minute miss is a significant constraint residual. Hard acceptance
    # below independently rejects every out-of-window solution.
    return np.array([v for t,(a,b) in values for v in (max(0.,a-t)*1440,max(0.,t-b)*1440)])


def satisfied(model,q):
    # JD subtraction is quantized at ~40 microseconds in this epoch range.
    return not np.any(residual(model,q)>1e-6*1440)


def fit(model,seed,low,high,max_nfev,paired=False):
    """Eliminate fixed epochs, rather than approximating exact dates by a box."""
    from scipy.optimize import least_squares
    low=np.asarray(low,float).copy();high=np.asarray(high,float).copy();seed=np.asarray(seed,float).copy()
    w=model.constraints.get('lunar_event_windows')
    if w:
        def interval(index,window,base):low[index]=window[0]-base;high[index]=window[1]-base
        interval(0,w['bodies'][2 if getattr(model,'earth_first',False) else 1],model.epoch)
        if paired:
            interval(5,w['bodies'][0],model.reference['dates_jd_tdb'][0])
            for i,t in enumerate(model.dates):interval(6+i,w['bodies'][3+i],t)
        else:
            for i,t in enumerate(model.dates):interval(5+i,w['bodies'][2+i],t)
    fixed=high-low<1e-12;seed=np.clip(seed,low,high);seed[fixed]=low[fixed];free=~fixed
    def expand(x):
        z=seed.copy();z[free]=x;return z
    if not np.any(free):return seed
    for optimize,limit,step,tol in [(True,max_nfev,1e-6,1e-10),(False,max(50,max_nfev//2),2e-7,1e-11)]:
        result=least_squares(lambda x:model.residual(expand(x),optimize),seed[free],bounds=(low[free],high[free]),
                             max_nfev=limit,diff_step=step,x_scale='jac',gtol=tol,ftol=tol,xtol=tol)
        seed=expand(result.x)
    return seed


def references(c,route,solar):
    """Construct historical starters from requested dates, without needing a
    previously solved mission with exactly that launch year in the archive.
    These are guesses, never passing candidates.
    """
    from dynamics import lambert
    w=c.get('lunar_event_windows')
    if not w:return []
    centers=[sum(window)/2 for name,window in zip(w['names'],w['bodies']) if name!='Moon']
    results=[]
    from mission_search import default_branch_options
    options=[]
    for i,(a,b) in enumerate(zip(route['bodies'],route['bodies'][1:])):
        # A historical window can be longer than a preset's original leg.
        # Include the corresponding solar windings, especially the JUICE
        # Earth-to-Venus and Venus-to-Earth legs; M=0 alone misses them.
        choices=route['branch_options'][i]+default_branch_options(a,b,centers[i+1]-centers[i])
        options.append([list(v) for v in dict.fromkeys(tuple(v) for v in choices)])
    for branches in itertools.product(*options):
        try:
            states=[solar(body,t) for body,t in zip(route['bodies'],centers)]
            arcs=[lambert(a[:3],b[:3],tb-ta,branch) for a,b,ta,tb,branch in zip(states,states[1:],centers,centers[1:],branches)]
            c3=float(np.linalg.norm(arcs[0][0]-states[0][3:])**2)
            gaps=[abs(np.linalg.norm(arcs[i-1][1]-states[i][3:])-np.linalg.norm(arcs[i][0]-states[i][3:])) for i in range(1,len(arcs))]
            score=sum(gaps)+max(0.,c3-c['max_c3'])/10
            results.append((score,dict(bodies=route['bodies'],dates_jd_tdb=centers,branches=[list(b) for b in branches],launch_c3_km2_s2=c3)))
        except (ValueError,RuntimeError,OverflowError):continue
    return [r for _,r in sorted(results,key=lambda v:v[0])[:8]]
