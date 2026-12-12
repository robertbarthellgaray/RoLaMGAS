"""Hard bounds on parent-centered conics, in the selected fixed plane.

Check the captured/continued starting state, every post-burn coast and every
moon exit. Instantaneous osculating elements *inside* the moon SOI are not
subject to these bounds; those arcs retain the separate clearance checks.
"""
import math
import numpy as np
from ephemeris import BODIES

SCOPE='Starting orbit, post-targeting parent coasts and post-flyby orbits in this new leg; earlier history is unchanged. Moon-SOI transient elements are excluded.'


def normalize(values):
    result={}
    for key,low,high in [('max_inclination_deg',0.,180.),('max_apoapsis_km',1.,1e9)]:
        value=values.get(key)
        if value is None or isinstance(value,str) and not value.strip():result[key]=None;continue
        if isinstance(value,bool):raise ValueError('Invalid '+key)
        try:value=float(value)
        except (TypeError,ValueError):raise ValueError('Invalid '+key) from None
        if not math.isfinite(value) or not low<=value<=high:raise ValueError(f'{key} must be between {low:g} and {high:g}, or blank')
        result[key]=value
    return result


def bind_automatic_inclination(state,parent,options,original_state=None):
    """Anchor the soft plane preference to capture, not each successive branch."""
    if options.get('planner_mode')!='automatic':return
    from system_ops import orbit_elements
    origin=options.get('_automatic_inclination_start_deg')
    if original_state is not None or origin is None or options.get('_automatic_plane_speed_kms') is None:
        orbit=orbit_elements(state if original_state is None else original_state,BODIES[parent][1],np.asarray(options['_reference_pole']))
        if original_state is not None or origin is None:origin=orbit['inclination_deg']
        # A fixed characteristic speed makes drift comparable across branches.
        # This is an orbit-ranking proxy, never an executed plane-change burn.
        radius=math.sqrt(orbit['periapsis_km']*(orbit['apoapsis_km'] or orbit['periapsis_km']))
        options['_automatic_plane_speed_kms']=math.sqrt(BODIES[parent][1]/radius)
    options['_automatic_inclination_start_deg']=float(origin)
    options['max_inclination_deg']=None


def automatic_plane_cost(orbit,options):
    """Soft equivalent plane-correction cost in km/s; no inclination cutoff."""
    if options.get('planner_mode')!='automatic':return 0.
    origin=options.get('_automatic_inclination_start_deg')
    speed=options.get('_automatic_plane_speed_kms')
    if origin is None or speed is None:return 0.
    growth=max(0.,orbit['inclination_deg']-origin)
    return 2*speed*math.sin(math.radians(growth)/2)


def enabled(options):return any(options.get(k) is not None for k in ('max_inclination_deg','max_apoapsis_km'))


def check_orbit(orbit,options,context='Orbit'):
    limit=options.get('max_inclination_deg');value=orbit.get('inclination_deg')
    if limit is not None and (value is None or not math.isfinite(value) or value>limit+1e-7):
        raise ValueError(f'{context}: inclination exceeds hard maximum {limit:g} degrees')
    limit=options.get('max_apoapsis_km');value=orbit.get('apoapsis_km')
    if limit is not None and (value is None or not math.isfinite(value) or value>limit+.001):
        raise ValueError(f'{context}: apoapsis exceeds hard maximum {limit:g} km from center')


def check_state(state,parent,options,context='Orbit'):
    if not enabled(options):return
    from system_ops import orbit_elements
    check_orbit(orbit_elements(state,BODIES[parent][1],np.asarray(options['_reference_pole'])),options,context)


def audit(arcs,parent,options):
    from system_ops import orbit_elements
    if not enabled(options):return dict(applied=False,passed=True,scope=SCOPE)
    samples=[]
    for arc in arcs:
        # Angular momentum and energy are invariant along a parent-only coast.
        for t in ([arc['end']] if arc['kind']=='moon' else [arc['start'],arc['end']]):
            samples.append(orbit_elements(arc['state'](t),BODIES[parent][1],np.asarray(options['_reference_pole'])))
    errors=[]
    for orbit in samples:
        try:check_orbit(orbit,options)
        except ValueError as error:errors.append(str(error))
    return dict(applied=True,passed=not errors,scope=SCOPE,max_inclination_deg=options.get('max_inclination_deg'),
        max_apoapsis_km=options.get('max_apoapsis_km'),errors=list(dict.fromkeys(errors)),
        measured_max_inclination_deg=max(o['inclination_deg'] for o in samples),
        measured_max_apoapsis_km=max((o['apoapsis_km'] or math.inf) for o in samples),
        automatic_capture_inclination_deg=options.get('_automatic_inclination_start_deg'),
        automatic_plane_preference='soft' if options.get('planner_mode')=='automatic' else None)
