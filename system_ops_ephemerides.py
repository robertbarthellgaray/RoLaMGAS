"""Planet-relative JPL moon vectors with exact saved-tour provenance."""
from pathlib import Path,PurePosixPath
import hashlib,math
from http.client import IncompleteRead
import numpy as np
from scipy.interpolate import CubicHermiteSpline
from ephemeris import BODIES,DAY,JD0,Ephemerides
from planet_moon_patch import source_tables,spline_states

MOON_INTERPOLATION_BUDGET_KM=5.0


def orbit_sampling_step(state,mu,error_budget_km=MOON_INTERPOLATION_BUDGET_KM):
    """Conservative Kepler/Hermite spacing estimate, not a navigation guarantee.

    Spend one fifth of the budget on estimated interpolation error, leaving
    room for perturbations and error in the osculating-orbit estimate.
    """
    if not math.isfinite(error_budget_km) or error_budget_km<=0:raise ValueError('Moon interpolation budget must be positive and finite')
    y=np.asarray(state,float)
    if y.shape!=(6,) or not np.isfinite(y).all() or not math.isfinite(mu) or not mu>0:raise ValueError('Invalid moon reference state')
    r=float(np.linalg.norm(y[:3]));h=float(np.linalg.norm(np.cross(y[:3],y[3:])))
    if r<=0:raise ValueError('Invalid moon reference state')
    energy=float(y[3:]@y[3:]/2-mu/r);e=float(np.linalg.norm(np.cross(y[3:],np.cross(y[:3],y[3:]))/mu-y[:3]/r))
    if h<=0 or energy>=0:return 1/144
    peri=h*h/mu/(1+e);a=-mu/(2*energy);apo=a*(1+e)
    # Circular Hermite midpoint error r*(omega*dt)^4/384. Faster periapsis
    # rate and larger apoapsis radius cover eccentric trajectories conservatively.
    samples=max(16.,2*math.pi/(384*(error_budget_km/5)/max(r,apo))**.25)
    return min(2.,max(1/1440,2*math.pi*peri*peri/h/DAY/samples))


def merge(old,new):
    outside=new.x[(new.x<old.x[0])|(new.x>old.x[-1])]
    times=np.r_[old.x,outside];values=np.r_[spline_states(old,old.x),spline_states(new,outside)]
    order=np.argsort(times)
    return CubicHermiteSpline(times[order],values[order,:3],values[order,3:],extrapolate=False)


def restore(cache,provenance):
    if isinstance(provenance,dict) and 'tables' in provenance:return restore(cache,provenance['tables'])
    if isinstance(provenance,dict) and 'relative_from_heliocentric' in provenance:
        derived=provenance['relative_from_heliocentric'];moon=restore(cache,derived['moon']);parent=restore(cache,derived['parent'])
        a=max(moon.x[0],parent.x[0]);b=min(moon.x[-1],parent.x[-1])
        if b<=a:raise ValueError('Original planet and moon tables have no common coverage')
        times=np.unique(np.r_[a,b,moon.x[(moon.x>a)&(moon.x<b)],parent.x[(parent.x>a)&(parent.x<b)]])
        values=spline_states(moon,times)-spline_states(parent,times)
        return CubicHermiteSpline(times,values[:,:3],values[:,3:],extrapolate=False)
    if isinstance(provenance,dict) and 'original_tables' in provenance:
        return merge(restore(cache,provenance['original_tables']),restore(cache,provenance['extension_tables']))
    chunks=[]
    for row in source_tables(provenance):
        subdir=PurePosixPath(row.get('cache_subdir',''))
        if subdir.is_absolute() or '..' in subdir.parts or '\\' in str(subdir) or ':' in str(subdir):raise ValueError('Invalid JPL cache subdirectory')
        path=Path(cache).joinpath(*subdir.parts)/Path(row['raw_file']).with_suffix('.npz').name
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=row.get('npz_sha256'):
            raise ValueError('Original JPL system-tour table missing or changed: '+path.name)
        with np.load(path,allow_pickle=False) as table:chunks.append((table['times'].copy(),table['states'].copy()))
    times=np.concatenate([c[0] for c in chunks]);values=np.concatenate([c[1] for c in chunks])
    times,indices=np.unique(times,return_index=True);values=values[indices]
    if len(times)<2 or not np.isfinite(times).all() or not np.isfinite(values).all():raise ValueError('Nonfinite or empty saved JPL system-tour table')
    return CubicHermiteSpline(times,values[:,:3],values[:,3:],extrapolate=False)


def relative_source(source,parent_source,center):
    if isinstance(source,dict) and source.get('frame')=='parent_relative':
        if int(source.get('center_id',-1))!=center:raise ValueError('Saved moon vectors have the wrong planet center')
        return source
    rows=source_tables(source)
    if all(r.get('frame')=='parent_relative' and int(r.get('center_id',-1))==center for r in rows):
        return dict(frame='parent_relative',center_id=center,tables=source)
    if any(int(r.get('center_id',10))!=10 for r in rows):raise ValueError('Cannot mix planet-relative and heliocentric moon vectors')
    if parent_source is None:raise ValueError('Original heliocentric moon vectors require their original planet table')
    return dict(frame='parent_relative',center_id=center,relative_from_heliocentric=dict(moon=source,parent=parent_source))


def extend(cache,body,start,end,step,progress,cancel,old_source=None,center=10):
    from relative_ephemeris import cached_vectors
    old=restore(cache,old_source) if old_source else None;source=old_source
    ranges=[(start,end)] if old is None else [(start,JD0+old.x[0]/DAY),(JD0+old.x[-1]/DAY,end)]
    for a,b in ranges:
        if b<=a+1e-9:continue
        ep=cached_vectors(cache,body,a,b,step,progress,cancel,center)
        if old is None:old=ep.splines[body];source=ep.manifest[body]
        else:
            old=merge(old,ep.splines[body]);source=dict(original_tables=source,extension_tables=ep.manifest[body])
        if center!=10:source=dict(frame='parent_relative',center_id=center,tables=source) if isinstance(source,list) else dict(source,frame='parent_relative',center_id=center)
    return old,source


def load_parent(cache,parent,start,end,progress,cancel,source=None):
    return extend(cache,parent,start,end,1/24,progress,cancel,source,10)


def illumination(cache,parent,start,end,progress=lambda *a,**k:None,cancel=lambda:False,allow_download=True):
    """Display-only Sun direction, independent of any moon-vector download."""
    try:
        planet=Ephemerides(cache,[parent],start-3,end+3,2.,mercury_fine=False)
        return lambda date:-planet.state(parent,date),{}
    except ValueError:
        if not allow_download:return None,{}
    from relative_ephemeris import cached_vectors
    from horizons_targets import register_target
    register_target(dict(name='Sun',id='10',command='10',kind='star'))
    try:
        sun=cached_vectors(cache,'Sun',start-3,end+3,7.,progress,cancel,int(BODIES[parent][0]))
        return lambda date:sun.state('Sun',date),{'Sun':sun.manifest['Sun']}
    except InterruptedError:raise
    except (ValueError,OSError,TimeoutError,IncompleteRead) as exc:
        progress('JPL sunlight direction unavailable: '+str(exc),phase='illumination_unavailable')
        return None,{}


def sample_sunlight(direction,start,end):
    if direction is None:return []
    result=[]
    for t in np.linspace(start,end,max(2,min(366,math.ceil((end-start)/7)+1))):
        v=np.asarray(direction(float(t)),float)[:3]
        if v.shape!=(3,) or not np.isfinite(v).all() or np.linalg.norm(v)<1:raise ValueError('Invalid JPL sunlight vector')
        result.append(dict(jd_tdb=float(t),to_sun_km=v.tolist()))
    return result


def repair_preview_lighting(preview,cache):
    """Fill old/partial preview lighting from disk only; never delay UI on JPL."""
    if not preview or not preview.get('parent'):return preview
    start=preview.get('start_jd_tdb');end=preview.get('end_jd_tdb');sun=preview.get('sunlight',[])
    if start is None or end is None:return preview
    if sun and sun[0]['jd_tdb']<=start and sun[-1]['jd_tdb']>=end:return preview
    try:
        direction,_=illumination(cache,preview['parent'],start,end,allow_download=False)
        values=sample_sunlight(direction,start,end)
    except (ValueError,KeyError,OSError):return preview
    return dict(preview,sunlight=values) if values else preview


def sampling_step(cache,parent,moon,date,previous,progress,cancel):
    """Choose spacing from the moon's periapsis angular rate, not a shared guess."""
    name=moon['name'];center=int(BODIES[parent][0]);y=None
    if previous:
        ep=restore(cache,previous);t=float(np.clip((date-JD0)*DAY,ep.x[0],ep.x[-1]));y=spline_states(ep,t)
    if y is None:
        try:
            ep=Ephemerides(Path(cache)/'system_relative'/str(center),[name],date,date+.001,2.,center_id=center);y=ep.state(name,date)
        except ValueError:
            try:
                ep=Ephemerides(cache,[name,parent],date,date+.001,1.);y=ep.state(name,date)-ep.state(parent,date)
            except ValueError:
                from relative_ephemeris import cached_vectors
                ep=cached_vectors(cache,name,date,date+.125,1/24,progress,cancel,center);y=ep.state(name,date)
    step=orbit_sampling_step(y,BODIES[parent][1])
    progress(f'{name}: cubic interpolation · {max(1,math.floor(step*1440))} minute samples · {MOON_INTERPOLATION_BUDGET_KM:g} km planning error budget (conservative estimate).',
             phase='moon_sampling',body=name,interpolation_error_budget_km=MOON_INTERPOLATION_BUDGET_KM,sample_step_minutes=max(1,math.floor(step*1440)))
    return step


def load(cache,parent,moons,start,end,progress,cancel,previous=None):
    from system_bodies import ensure_parent
    parent=ensure_parent(parent)
    from horizons_targets import register_target
    previous=previous or {};splines={};sources={};center=int(BODIES[parent][0])
    if parent in previous:sources[parent]=previous[parent]
    for moon in moons:
        if cancel():raise InterruptedError('Stopped while loading JPL moon vectors')
        name=moon['name'];register_target(dict(name=name,id=moon['id'],command=moon['id'],kind='natural_satellite',parent_body=parent))
        old_source=relative_source(previous[name],previous.get(parent),center) if name in previous else None
        step=sampling_step(cache,parent,moon,start,old_source,progress,cancel)
        if old_source is None:
            try:
                old_parent=Ephemerides(cache,[parent],start-3,end+3,1/24)
                old_moon=Ephemerides(cache,[name],start-3,end+3,step)
            except ValueError:pass
            else:old_source=relative_source(old_moon.manifest[name],old_parent.manifest[parent],center)
        splines[name],sources[name]=extend(cache,name,start-3,end+3,step,progress,cancel,old_source,center)
    def moon_state(name,date):
        seconds=(float(date)-JD0)*DAY
        if not splines[name].x[0]-.001<=seconds<=splines[name].x[-1]+.001:raise ValueError('Moon ephemeris extrapolation prohibited: '+name)
        return spline_states(splines[name],float(np.clip(seconds,splines[name].x[0],splines[name].x[-1])))
    def batch(name,dates):
        values=spline_states(splines[name],(np.asarray(dates,float)-JD0)*DAY)
        if not np.isfinite(values).all():raise ValueError('Moon ephemeris extrapolation prohibited: '+name)
        return values
    moon_state.coverage={name:(JD0+ep.x[0]/DAY,JD0+ep.x[-1]/DAY) for name,ep in splines.items()}
    moon_state.batch=batch
    moon_state.interpolation_error_budget_km=MOON_INTERPOLATION_BUDGET_KM
    direction,sun_sources=illumination(cache,parent,start,end,progress,cancel)
    if direction is not None:moon_state.sun_state=direction
    sources.update(sun_sources)
    return moon_state,sources
