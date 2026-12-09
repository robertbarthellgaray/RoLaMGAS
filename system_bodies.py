"""Capture-model identities: measured GM/radius, separate from target discovery."""
import math
import numpy as np
from ephemeris import BODIES
from moon_targets import canonical_parent,parent_parameters,register_parent,CATALOG_SYSTEMS,CAPTURE_PRIMARIES

PLANETS=('Mercury','Venus','Earth','Mars','Jupiter','Saturn','Uranus','Neptune')

def ensure_parent(body):
    parent=canonical_parent(body)
    values=parent_parameters(parent)
    if not all(math.isfinite(float(v)) and float(v)>0 for v in values[1:3]):
        raise ValueError('Capture needs measured positive GM and radius for '+str(parent))
    register_parent(parent)
    BODIES[parent]=tuple(values)
    return parent

def supported_parents():
    extra=[name for name,row in CATALOG_SYSTEMS.items() if row.get('physical_id') and row.get('gm') and row.get('radius_km')]
    return list(dict.fromkeys([*PLANETS,'Pluto',*CAPTURE_PRIMARIES,*extra]))

def body_pole(parent,date):
    from arrival_geometry import planet_pole
    try:return planet_pole(parent,date)
    except ValueError:return np.array([0.,0.,1.])

def has_known_pole(parent):
    from arrival_geometry import planet_pole
    try:planet_pole(parent,2451545.);return True
    except ValueError:return False

def capture_export_parent(config,candidate):
    """Opt-in: give a resolved terminal target its measured primary gravity.

    Use the physical primary Horizons ID, never a binary barycenter orbit with
    a primary-centered moon table. Keep the user's target name as a cache key.
    """
    config=dict(config);requested=config.pop('_system_capture_parent',None)
    if requested is not None:
        parent=ensure_parent(requested);alias=candidate['bodies'][-1]
        if canonical_parent(alias)!=parent:raise ValueError('Capture primary differs from selected destination')
        BODIES[alias]=BODIES[parent]
    return config
