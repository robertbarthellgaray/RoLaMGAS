"""Arrival-plane comparisons use the target's equator, not the ecliptic."""
import math
import numpy as np
from arrival_geometry import planet_pole,inclination_bounds,unit
from ephemeris import DAY


def regular_pole(body,date):
    # IAU north at Uranus is opposite the regular satellites' angular momentum.
    return planet_pole(body,date)*(-1. if body=='Uranus' else 1.)


def candidate_geometry(candidate):
    body=candidate['bodies'][-1];date=float(candidate['dates_jd_tdb'][-1])
    planet=None
    if candidate.get('arrival_vinf_vector_kms') is None:planet=np.asarray(candidate['events'][-1]['planet_state_km_kms'],float)
    incoming=candidate.get('arrival_vinf_vector_kms')
    if incoming is None:
        velocities=candidate.get('arrival_velocities_kms')
        if velocities:incoming=np.asarray(velocities[-1],float)-planet[3:]
        elif candidate.get('segments'):
            from dynamics import kepler
            arc=candidate['segments'][-1]
            _,v=kepler(np.asarray(arc['r']),np.asarray(arc['v']),(date-arc['start_jd'])*DAY)
            incoming=v-planet[3:]
    if incoming is None:raise ValueError('Arrival velocity vector is needed for inclination refinement')
    return body,date,np.asarray(incoming,float)


def candidate_inclination(candidate):
    """Smallest plane angle attainable by rotating the arrival B-plane only."""
    body,date,incoming=candidate_geometry(candidate)
    return float(inclination_bounds(incoming,regular_pole(body,date))[0])


def node_inclination(node):
    """Actual finite planet-relative orbit angle, including direction of travel."""
    h=unit(np.cross(node['peri_r_km'],node['peri_v_kms']))
    return float(np.degrees(np.arccos(np.clip(h@regular_pole(node['body'],node['periapsis_jd_tdb']),-1,1))))


def system_reference(parent,date,options,moon_state=None):
    choice=options.get('reference_plane','auto')
    focus=options.get('focus_moon_id')
    reference_id=options.get('reference_moon_id') or focus
    # Keep saved explicit Triton choices readable; it is no longer a separate
    # UI option or an implicit Neptune default.
    if choice=='Triton':
        if parent!='Neptune':raise ValueError('Triton reference is available only at Neptune')
        reference_id='801';choice='target_moon'
    if choice=='target_moon' or (focus and choice=='auto'):
        if choice=='auto':reference_id=focus
        from moon_targets import target_options
        moon=next((m for m in target_options(parent) if str(m['id'])==str(reference_id)),None)
        if moon is None:raise ValueError('Choose a reference moon belonging to the target system')
        name=moon['name']
        if moon_state is None:
            return dict(name=name+' orbital plane',pole_vector=None,estimated=True,moon_id=str(reference_id),
                note='JPL orbital angular momentum will be read at the original tour start and held fixed. The reference moon does not restrict encounter selection.')
        y=np.asarray(moon_state(name,date),float);pole=unit(np.cross(y[:3],y[3:]))
        return dict(name=name+' orbital plane',pole_vector=pole.tolist(),estimated=False,moon_id=str(reference_id),
            note='JPL orbital angular momentum at the original tour start, held fixed; 0° follows '+name+'. Other moons may be selected independently.')
    pole=planet_pole(parent,date) if choice=='iau_north' else regular_pole(parent,date)
    return dict(name='IAU north-pole equator' if choice=='iau_north' else 'Regular-moon equator',pole_vector=pole.tolist(),estimated=False,
        note=('Regular Uranian moons travel opposite the IAU north-pole direction; 0° here follows the moons.' if parent=='Uranus' and choice!='iau_north' else '0° follows the regular satellites; 90° is polar.'))


def inclination_summary(candidate):
    from ephemeris import BODIES,calendar
    try:
        body,date,incoming=candidate_geometry(candidate)
        if body not in BODIES:return dict(supported=False)
        bound=float(inclination_bounds(incoming,regular_pole(body,date))[0])
        return dict(supported=True,body=body,geometric_minimum_deg=bound,julian_date_tdb=date,date=calendar(date),
            reference='Regular-moon equator' if body in ('Jupiter','Saturn','Uranus','Neptune') else 'Planet equator',
            note='Geometric lower bound for this incoming direction and arrival date, before burn and finite-patch limits. Changing arrival dates or cruise velocity can change the bound. Refinement reports the lowest connected solution found, not a global minimum.')
    except (ValueError,KeyError,TypeError,IndexError):return dict(supported=False)


def normalize_target(value):
    if value is None:return None
    if not isinstance(value,dict):raise ValueError('Inclination target must be an object')
    from arrival_geometry import validate_inclination
    angle=value.get('angle_deg')
    if angle is None or isinstance(angle,bool):raise ValueError('Specify the target inclination in degrees')
    angle=validate_inclination(angle)
    epoch=float(value['reference_epoch_jd_tdb'])
    if not math.isfinite(epoch):raise ValueError('Reference epoch must be finite')
    return dict(angle_deg=angle,pole_vector=np.round(unit(value.get('pole_vector')),14).tolist(),
        name=str(value.get('name') or 'Selected reference plane')[:160],reference_epoch_jd_tdb=epoch)


def resolve_target(candidate,selection,cache):
    """Resolve the UI's plane choice; never accept an unverified pole from a client."""
    from arrival_geometry import validate_inclination
    from ephemeris import BODIES
    if not isinstance(selection,dict):raise ValueError('Choose an inclination target in System Ops')
    angle=selection.get('angle_deg')
    if angle is None or isinstance(angle,bool):raise ValueError('Specify the target inclination in System Ops')
    angle=validate_inclination(angle)
    body=candidate['bodies'][-1];date=float(candidate['dates_jd_tdb'][-1])
    if body not in BODIES:raise ValueError('Arrival-plane refinement requires a supported planet')
    choice=selection.get('reference_plane','iau_north')
    if choice not in ('auto','regular_moons','iau_north','target_moon'):raise ValueError('Invalid inclination reference')
    opts=dict(reference_plane=choice,reference_moon_id=selection.get('reference_moon_id'),focus_moon_id=selection.get('focus_moon_id'))
    reference=system_reference(body,date,opts)
    if reference['pole_vector'] is None:
        from system_ops import prepare_reference
        reference=prepare_reference(cache,body,date,opts,lambda *a,**k:None,lambda:False)
    return normalize_target(dict(angle_deg=angle,pole_vector=reference['pole_vector'],name=reference['name'],reference_epoch_jd_tdb=date))


def candidate_target_summary(candidate,target):
    target=normalize_target(target);body,date,incoming=candidate_geometry(candidate)
    low,high=inclination_bounds(incoming,target['pole_vector']);desired=target['angle_deg']
    closest=float(np.clip(desired,low,high));error=abs(closest-desired)
    return dict(**target,geometric_range_deg=[low,high],closest_geometric_inclination_deg=closest,
        inclination_error_deg=error,scope='Incoming-asymptote geometry; finite arrival and capture burn still require validation')


def candidate_score(candidate,target=None):
    return candidate_target_summary(candidate,target)['inclination_error_deg'] if target else candidate_inclination(candidate)


def node_score(node,target=None):
    if not target:return node_inclination(node)
    h=unit(np.cross(node['peri_r_km'],node['peri_v_kms']))
    actual=float(np.degrees(np.arccos(np.clip(h@unit(target['pole_vector']),-1,1))))
    return abs(actual-target['angle_deg'])
