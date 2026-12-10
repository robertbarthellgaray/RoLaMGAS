"""Keep a solved finite lunar encounter as the fixed prefix of an export.

Later planetary SOI patches use the normal exporter. Their velocity corrections
remain explicit; this adapter never substitutes a planet-center lunar Lambert.
"""
from copy import deepcopy
import numpy as np
from ephemeris import DAY,BODIES
from lunar_departure import EARTH_MU,EARTH_RADIUS,MOON_MU


def export_prefix(candidate,ep,config,status):
    from integrate_export import planet_pieces,solar_piece,node_coast_boundary
    from scipy.integrate import solve_ivp
    from moon_flyby_bridge import propagate
    from relative_ephemeris import cached_vectors
    from horizons_targets import register_target
    q=deepcopy(candidate);result=q['lunar_departure'];p=result['patch']
    if not result.get('feasible') or not result.get('numerical_audit',{}).get('passed'):
        raise ValueError('The saved finite lunar trajectory must pass its independent arc audit before export.')
    paired=result.get('model_kind')=='lunar_earth_pair'
    if 'MoE' in q['sequence'] and not paired:
        raise ValueError('Legacy EMoE result uses the wrong geometry. Rerun as a coupled Moon–Earth return.')
    register_target(dict(name='Moon',id='301',command='301',kind='natural_satellite',parent_body='Earth'))
    dates=([p['inbound']['moon_boundary_date'],p['outbound']['moon_boundary_date']] if paired else [p['entry_date'],p['exit_date']])
    relative=cached_vectors(config['cache'],'Moon',min(dates)-1,max(dates)+1,.125,lambda message,**kw:status(message),lambda:False,399)
    earth=lambda t:ep.state('Earth',t)
    moon=lambda t:earth(t)+relative.state('Moon',t)
    pieces=[]
    def arc(a,b,y,mu,center,body):
        y=np.asarray(y,float);duration=(b-a)*DAY
        def rhs(t,z):return np.r_[z[3:],-mu*z[:3]/np.linalg.norm(z[:3])**3]
        fit=solve_ivp(rhs,(0.,duration),y,method='DOP853',rtol=2.5e-13,atol=np.r_[np.full(3,1e-8),np.full(3,1e-12)],dense_output=True)
        if not fit.success:raise ValueError(fit.message)
        expected=propagate(y,duration,mu);error=float(np.linalg.norm(fit.y[:3,-1]-expected[:3]))
        def state(t):return center(t)+fit.sol((t-a)*DAY)
        pieces.append(dict(start=a,end=b,state=state,kind='planet',body=body,label=body+' saved lunar encounter',
            force_center=body,gm_km3_s2=mu,numerical_error_km=error))
    if paired:
        launch=q['dates_jd_tdb'][0]
        first=planet_pieces('Earth',launch,ep,uout=np.asarray(q['launch_vinf_vector_kms']),altitude=config.get('lunar_parking_altitude_km',200.),departure=True)
        pieces.extend(first['pieces']);start,y=node_coast_boundary(first,True)
        before,after=p['inbound'],p['outbound'];target=np.asarray(before['heliocentric_state'])
        incoming_leg=result['arcs'][0];cruise=incoming_leg.get('pieces',[incoming_leg])
        if len(cruise)==2:
            mid=cruise[0]['end_jd'];point=np.asarray(cruise[1]['r'])
            pieces.append(solar_piece(start,mid,y[:3],point,cruise[0],q['branches'][0][1],boundary_velocities=(y[3:],None)))
            pieces.append(solar_piece(mid,before['date'],point,target[:3],cruise[1],True,boundary_velocities=(None,target[3:])))
        else:pieces.append(solar_piece(start,before['date'],y[:3],target[:3],incoming_leg,q['branches'][0][1],boundary_velocities=(y[3:],target[3:])))
        arc(before['date'],before['moon_boundary_date'],target-earth(before['date']),EARTH_MU,earth,'Earth')
        arc(before['moon_boundary_date'],p['epoch'],before['moon_local_state'],MOON_MU,moon,'Moon')
        arc(p['epoch'],after['moon_boundary_date'],p['peri_state'],MOON_MU,moon,'Moon')
        arc(after['moon_boundary_date'],p['earth_periapsis_jd_tdb'],after['parent_local_state'],EARTH_MU,earth,'Earth')
        arc(p['earth_periapsis_jd_tdb'],after['date'],p['earth_periapsis_state'],EARTH_MU,earth,'Earth')
        first['pieces']=pieces;removed=2;arcs=result['arcs'][1:];branches=q['branches'][1:]
    else:
        initial=np.asarray(p['launch_state']);radius=float(np.linalg.norm(initial[:3]))
        first=dict(body='Earth',date=p['launch_date'],rp=radius,altitude=radius-EARTH_RADIUS,soi=p['earth_soi_km'],
            peri_position=initial[:3],peri_in_velocity=initial[3:],peri_out_velocity=initial[3:],capture_assessment=None,pieces=pieces)
        arc(p['launch_date'],p['entry_date'],initial,EARTH_MU,earth,'Earth')
        arc(p['entry_date'],p['epoch'],p['moon']['entry'],MOON_MU,moon,'Moon')
        arc(p['epoch'],p['exit_date'],p['moon']['peri_state'],MOON_MU,moon,'Moon')
        arc(p['exit_date'],p['escape_date'],p['exit_parent_state'],EARTH_MU,earth,'Earth')
        removed=1;arcs=result['arcs'];branches=q['branches']
    q['events']=[q['events'][0],*q['events'][removed+1:]]
    q['dates_jd_tdb']=[e['julian_date_tdb'] for e in q['events']]
    q['bodies']=[e['body'] for e in q['events']];q['segments']=[p for a in arcs for p in a.get('pieces',[a])];q['branches']=branches
    q['dsms']=[dict(b,leg_index=b['leg_index']-removed) for b in q.get('dsms',[]) if not paired or b['leg_index']>0]
    q['flybys']=[dict(f,event_index=f['event_index']-removed) for f in q['flybys'] if f['event_index']>removed]
    q['lunar_export_encounters']=[dict(body=e['body'],julian_date_tdb=e['julian_date_tdb'],date=e['date'],
        periapsis_radius_km=f['conservative_equal_speed_periapsis_km'],altitude_km=f['conservative_equal_speed_altitude_km'])
        for e,f in [(candidate['events'][i],next(f for f in candidate['flybys'] if f['event_index']==i)) for i in range(1,removed+1)]]
    return q,first
