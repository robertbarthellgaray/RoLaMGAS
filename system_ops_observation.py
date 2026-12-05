"""Budgeted close passes of small moons with no fabricated moon GM."""
import math
import numpy as np
from scipy.optimize import minimize_scalar
from ephemeris import BODIES,DAY,calendar
from arrival_geometry import unit


def encounter(parent,burn_date,burn_state,peri_date,moon,moon_state,options,angle=0.,branch=(0,True)):
    from system_ops import coast_arc,orbit_elements,izzo2015
    mu=BODIES[parent][1];base=np.asarray(burn_state,float);center=np.asarray(moon_state(moon['name'],peri_date))
    duration=(peri_date-burn_date)*DAY
    if duration<=100:raise ValueError('Observation target precedes the available correction')
    _,v=izzo2015(mu,base[:3],center[:3],duration,M=int(branch[0]),low_path=bool(branch[1]),prograde=bool(np.cross(base[:3],base[3:])[2]>=0))
    relative=unit(v-center[3:]);ref=np.cross(relative,unit(center[:3]))
    if np.linalg.norm(ref)<1e-8:ref=np.cross(relative,[0.,0.,1.])
    x=unit(ref);y=np.cross(relative,x);direction=math.cos(angle)*x+math.sin(angle)*y
    radius=moon['radius_km']+options['min_moon_altitude_km']+.01
    end=peri_date+min(.1,max(.0001,3*radius/max(.01,np.linalg.norm(v-center[3:]))/DAY))
    for _ in range(4):
        aim=center[:3]+radius*direction
        va,_=izzo2015(mu,base[:3],aim,duration,M=int(branch[0]),low_path=bool(branch[1]),prograde=bool(np.cross(base[:3],base[3:])[2]>=0))
        cost=float(np.linalg.norm(va-base[3:])*1000)
        if cost>options['correction_cap_mps']+1e-7:raise ValueError('Small-moon observation exceeds the targeting cap')
        post=np.r_[base[:3],va];arc=coast_arc(burn_date,end,post,mu)
        half=end-peri_date
        fit=minimize_scalar(lambda t:np.linalg.norm(arc['state'](t)[:3]-moon_state(moon['name'],t)[:3]),
            bounds=(max(burn_date,peri_date-half),end),method='bounded',options=dict(xatol=1e-9,maxiter=60))
        altitude=float(fit.fun-moon['radius_km'])
        if altitude>=options['min_moon_altitude_km']-.001:break
        radius+=options['min_moon_altitude_km']-altitude+.01
    else:raise ValueError('Small-moon observation did not clear the requested altitude')
    pole=np.asarray(options['_reference_pole']);before=orbit_elements(base,mu,pole);after=orbit_elements(post,mu,pole)
    if after['apoapsis_km'] is None or after['periapsis_km']<=BODIES[parent][2]+BODIES[parent][3]:raise ValueError('Observation transfer violates the bound planet orbit floor')
    date=float(fit.x);state=arc['state'](date);relative_v=state[3:]-moon_state(moon['name'],date)[3:]
    dv=va-base[3:];burn=dict(kind='moon_observation_targeting',body=parent,julian_date_tdb=burn_date,date=calendar(burn_date),position_km=base[:3].tolist(),
        delta_v_kms=dv.tolist(),delta_v_mps=(dv*1000).tolist(),magnitude_mps=cost,magnitude_kms=cost/1000,
        incoming_state_km_kms=base.tolist(),outgoing_state_km_kms=post.tolist())
    flyby=dict(body=moon['name'],moon_id=moon['id'],kind='moon_observation',julian_date_tdb=date,date=calendar(date),position_km=state[:3].tolist(),
        altitude_km=altitude,periapsis_radius_km=float(fit.fun),vinf_in_kms=float(np.linalg.norm(relative_v)),vinf_out_kms=None,turn_deg=0.,
        entry_jd_tdb=date,exit_jd_tdb=end,correction_mps=cost,moon_burn_mps=0.,unpowered=True,gravity_assist=False,
        model='Parent-only coast; moon gravity omitted because its GM is unknown or the requested altitude is outside its useful gravity patch. Orbital changes come from the explicit targeting burn.',
        before_orbit=before,after_orbit=after,apoapsis_decrease_km=before['apoapsis_km']-after['apoapsis_km'])
    return dict(arcs=[arc],burns=[burn],encounter=flyby,end_state=arc['state'](end),end_jd=end,correction_mps=cost,period_before=before['period_days'])
