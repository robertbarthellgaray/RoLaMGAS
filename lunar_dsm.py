"""Explicit solar-cruise DSM controls for finite lunar search models."""
import numpy as np
from dynamics import lambert,kepler
from ephemeris import DAY,calendar


def controls(model,x,leg):
    if leg not in model.dsm_legs:return None
    at=model.primary_dimension+4*model.dsm_legs.index(leg)
    return np.asarray(x[at:at+4],float)


def leg(start,state,end,target,branch,body,index,control=None):
    state=np.asarray(state,float);target=np.asarray(target,float)
    v,w=lambert(state[:3],target[:3],float(end-start),branch)
    base=dict(start_jd=start,end_jd=float(end),r=state[:3],v=v,body=body,arrival_velocity=w,leg_index=index,end_position_km=target[:3])
    if control is None:return dict(base,pieces=[base]),None
    fraction=float(control[0]);mid=start+fraction*(end-start);departure=v+control[1:]
    position,before=kepler(state[:3],departure,(mid-start)*DAY)
    # Preserve the unperturbed winding when the same leg spans solar revolutions.
    from integrate_export import solar_velocities
    try:
        after,arrival,_,_=solar_velocities(mid,end,position,target[:3],base,branch[1],boundary_velocities=(before,None))
    except (ValueError,RuntimeError,AssertionError):
        # The unsplit reference can make multiple revolutions while the
        # post-apoapsis transfer has less than one left. Connect the actual
        # DSM position and charge the complete velocity change below.
        if not branch[0]:raise
        after,arrival=lambert(position,target[:3],end-mid,(0,True,*branch[2:]))
    delta=after-before
    a=dict(base,end_jd=mid,v=departure,arrival_velocity=before,end_position_km=position)
    b=dict(base,start_jd=mid,r=position,v=after,arrival_velocity=arrival)
    burn=dict(kind='DSM',leg_index=index,julian_date_tdb=mid,date=calendar(mid),fraction=fraction,
        position_km=position,magnitude_kms=float(np.linalg.norm(delta)),delta_v_kms=delta,
        dx_kms=delta[0],dy_kms=delta[1],dz_kms=delta[2])
    return dict(base,v=departure,arrival_velocity=arrival,pieces=[a,b]),burn


def bounds(model):
    n=len(model.dsm_legs);box=model.constraints.get('dsm_velocity_box_kms',6.)
    return np.tile([.1,-box,-box,-box],n),np.tile([.9,box,box,box],n)


def initial(model):return np.tile([.5,0.,0.,0.],len(model.dsm_legs))


def budget(model,q):
    dsms=q.get('dsms',[]);total=sum(b['magnitude_kms'] for b in dsms);peak=max((b['magnitude_kms'] for b in dsms),default=0.)
    return np.array([max(0.,total-model.constraints.get('max_dsm_kms',1.5))/.01,
        max(0.,peak-model.constraints.get('max_single_dsm_kms',.7))/.01]) if model.dsm_legs else np.array([])


def cruise_arcs(result):return [p for a in result['arcs'] for p in a.get('pieces',[a])]
