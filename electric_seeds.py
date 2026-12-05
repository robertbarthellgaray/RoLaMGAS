"""Connected low-thrust starting examples and explicitly experimental seeds."""
import json,math
import numpy as np
from ephemeris import AU,DAY,BODIES,jd
from dynamics import lambert
from electric_propulsion import study_presets,prepare_ephemerides,node_from_osculating,node_from_asymptotes,node_from_peri,unit,candidate_plan

def preset_plan(key,cache,options,progress=lambda **kw:None):
    preset=next((p for p in study_presets() if p['id']==key),None)
    if preset is None:raise ValueError('Unknown electric study preset')
    dates=[e['jd_tdb'] for e in preset['events']];bodies=[e['body'] for e in preset['events']]
    ep=prepare_ephemerides(cache,bodies,dates[0]-20,dates[-1]+180,progress)
    if preset.get('warm_plan'):
        plan=dict(preset['warm_plan']);plan['nodes']=[node_from_peri(n['body'],n['periapsis_jd_tdb'],n['peri_r_km'],n['peri_v_kms'],ep,n['kind']) for n in plan['nodes']]
        plan.update(name=preset['name'],sequence=preset['sequence'],source_note=preset['notes'],sources=preset['sources'])
        if options.get('cutoff_jd_tdb') is None and preset.get('cutoff_jd_tdb') is not None:options=dict(options,cutoff_jd_tdb=preset['cutoff_jd_tdb'])
        return plan,ep,options
    if preset.get('impulsive_seed'):
        if options.get('cutoff_jd_tdb') is None and preset.get('cutoff_jd_tdb') is not None:options=dict(options,cutoff_jd_tdb=preset['cutoff_jd_tdb'])
        q=preset['impulsive_seed'];plan=candidate_plan(q,ep,options);plan.update(name=preset['name'],sequence=preset['sequence'],seed_id=key,source_note=preset['notes'],sources=preset['sources'],impulsive_seed=q)
        # Proxy initialization must not silently override the physical launch energy.
        first=plan['nodes'][0];c3=float(preset['launch_c3_km2_s2'])
        if abs(first['vinf_kms']**2-c3)>1e-8:
            plan['nodes'][0]=node_from_asymptotes(first['body'],first['periapsis_jd_tdb'],None,unit(first['outgoing_vinf_kms'])*math.sqrt(c3),ep,first['altitude_km'],'departure')
        if options.get('cutoff_jd_tdb') is None and preset.get('cutoff_jd_tdb') is not None:options=dict(options,cutoff_jd_tdb=preset['cutoff_jd_tdb'])
        return plan,ep,options
    if preset.get('jpl_relative_seeds'):
        nodes=[]
        for i,s in enumerate(preset['jpl_relative_seeds']):
            nodes.append(node_from_osculating(s['body'],s['jd_tdb'],s['relative_state_km_kms'],ep,'departure' if i==0 else 'flyby'))
        # The reference spacecraft is already captured in November 2026. Do not
        # disguise an ellipse as a hyperbolic arrival. This study instead targets
        # an explicit incoming low-vinf hyperbola; chemical capture is excluded.
        final=preset['events'][-1];date=final['jd_tdb'];ps=ep.state('Mercury',date)
        r=np.array(preset['arrival_direction_r']);t=unit(np.cross(preset['arrival_normal'],r));radius=BODIES['Mercury'][2]+200
        v=math.sqrt(.3**2+2*BODIES['Mercury'][1]/radius)*t
        nodes.append(node_from_peri('Mercury',date,radius*r,v,ep,'arrival'))
    else:
        ps=[ep.state(b,d) for b,d in zip(bodies,dates)];legs=[]
        for i in range(len(dates)-1):
            choices=[];duration=dates[i+1]-dates[i]
            max_m=min(4,int(duration/300)+1) if bodies[i]==bodies[i+1] else 0
            for m in range(max_m+1):
                for low in ([True] if m==0 else [True,False]):
                    try:
                        a,b=lambert(ps[i][:3],ps[i+1][:3],duration,(m,low));va=a-ps[i][3:];vb=b-ps[i+1][3:]
                        if min(np.linalg.norm(va),np.linalg.norm(vb))<.3:continue
                        # These are branch seeds only, not accepted trajectories.
                        score=abs(np.linalg.norm(va)**2-preset['launch_c3_km2_s2'])/20 if i==0 else np.linalg.norm(va)/10
                        choices.append((score,a,b))
                    except (ValueError,RuntimeError,AssertionError):pass
            if not choices:raise ValueError('No nondegenerate Lambert seed for electric leg '+str(i+1))
            legs.append(min(choices,key=lambda q:q[0])[1:])
        nodes=[]
        for i,(body,date) in enumerate(zip(bodies,dates)):
            incoming=legs[i-1][1]-ps[i][3:] if i else None
            outgoing=legs[i][0]-ps[i][3:] if i<len(legs) else None
            if i==0:
                # Explicit, nearly planar launch energy; direction remains a
                # seed, not a hidden change to the user's source candidate.
                outgoing=unit(outgoing)*math.sqrt(preset['launch_c3_km2_s2'])
            nodes.append(node_from_asymptotes(body,date,incoming,outgoing,ep,200. if body=='Earth' else 100000.,'departure' if i==0 else 'arrival' if i==len(dates)-1 else 'flyby'))
    if options.get('cutoff_jd_tdb') is None and preset.get('cutoff_jd_tdb') is not None:options=dict(options,cutoff_jd_tdb=preset['cutoff_jd_tdb'])
    return dict(name=preset['name'],sequence=preset['sequence'],nodes=nodes,seed_id=key,source_note=preset['notes'],sources=preset['sources'],reference_samples=preset.get('reference_samples')),ep,options
