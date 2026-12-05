"""Allow only a deliberately terminal moon assist to enter the planet."""
import math
import numpy as np
from scipy.integrate import solve_ivp
from ephemeris import BODIES,DAY,calendar

def enabled(options):return options.get('allow_moon_disposal') is True and options.get('tour_objective')=='lower_periapsis'

def attach(parent,trial,end,options):
    from system_ops import orbit_elements,coast_arc
    from disposal_date import first_inbound_seconds
    if not enabled(options):return trial
    state=np.asarray(trial['end_state']);start=trial['end_jd'];mu=BODIES[parent][1];radius=BODIES[parent][2]
    orbit=orbit_elements(state,mu)
    if orbit['periapsis_km']>radius+BODIES[parent][3]:return trial
    if orbit['periapsis_km']>=radius:raise ValueError('Final disposal must intersect the planet reference radius; an atmosphere-grazing orbit is not a completed disposal')
    seconds=first_inbound_seconds(state,radius,mu);contact=start+seconds/DAY
    if contact>end+1e-9:raise ValueError('Moon-assisted atmospheric contact falls outside this leg; increase the duration')
    arc=coast_arc(start,contact,state,mu);arc['kind']='disposal';terminal=arc['state'](contact)
    replay=solve_ivp(lambda t,y:np.r_[y[3:],-mu*y[:3]/np.linalg.norm(y[:3])**3],(0.,seconds),state,method='DOP853',rtol=2e-12,atol=1e-9)
    error=float(np.linalg.norm(replay.y[:3,-1]-terminal[:3]))
    if not replay.success or error>.1:raise ValueError('Moon-assisted disposal failed independent numerical replay')
    disposal=dict(intentional_atmospheric_entry=True,completed=True,origin='moon_assist',endpoint_kind='reference_sphere_contact',
        contact_jd_tdb=contact,contact_date_tdb=calendar(contact),entry_jd_tdb=contact,entry_date_tdb=calendar(contact),entry_altitude_km=0.,stop_altitude_km=0.,
        periapsis_altitude_km=orbit['periapsis_km']-radius,target_periapsis_radius_km=orbit['periapsis_km'],actual_periapsis_radius_km=orbit['periapsis_km'],
        burn_mps=0.,burn_jd_tdb=start,no_dedicated_disposal_burn=True,last_moon=trial['encounter']['body'],
        entry_state_km_kms=terminal.tolist(),entry_radial_speed_kms=float(terminal[:3]@terminal[3:]/np.linalg.norm(terminal[:3])),
        independent_replay_position_error_km=error,first_contact_verified=True,
        model_note='The final unpowered moon assist lowers periapsis into the planet. Existing targeting puffs are still counted. No additional disposal impulse. Vacuum coast stops at first reference-radius contact; drag, heating and destruction are not modeled.')
    trial.update(arcs=trial['arcs']+[arc],end_state=terminal,end_jd=contact,disposal=disposal)
    return trial

def safe(parent,arcs,disposal):
    from system_ops import _safe_parent
    from system_disposal import audit
    return bool(disposal and audit(parent,arcs,disposal) and all(_safe_parent(a,parent) for a in arcs[:-1]))
