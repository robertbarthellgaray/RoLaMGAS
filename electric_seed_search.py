"""Planar MGA-1DSM initialization only; every impulse must later become low thrust."""
import math
import numpy as np
from scipy.optimize import differential_evolution,minimize
from ephemeris import AU,DAY,MU_SUN,BODIES
from dynamics import kepler,lambert

def seed_search(events,ep,c3,iterations=100,popsize=10,progress=lambda **k:None,cutoff_jd_tdb=None,branch_choices=None):
    bodies=[e['body'] for e in events];dates=np.array([e['jd_tdb'] for e in events]);ps=[ep.state(b,d) for b,d in zip(bodies,dates)];legs=len(dates)-1
    radial=ps[0][:3]/np.linalg.norm(ps[0][:3]);normal=np.cross(ps[0][:3],ps[0][3:]);normal/=np.linalg.norm(normal);tangent=np.cross(normal,radial)
    bounds=[(-math.pi,math.pi),(-.15,.15)]+[(.15,.85)]*legs+sum(([ (math.log(200),math.log(80000)),(-math.pi,math.pi)] for i in range(legs-1)),[])
    last_upper=.85 if cutoff_jd_tdb is None else min(.85,(cutoff_jd_tdb-dates[-2])/(dates[-1]-dates[-2])*.98)
    if last_upper<=.002:raise ValueError('SEP cutoff leaves no final-leg seed window')
    bounds[2+legs-1]=(.001,last_upper)
    calls=0;best=[float('inf'),None];generation=0
    def evaluate(z,document=False):
        nonlocal calls
        calls+=1;theta,lat=z[:2];asym=math.sqrt(c3)*(math.cos(lat)*(math.cos(theta)*tangent+math.sin(theta)*radial)+math.sin(lat)*normal)
        velocity=ps[0][3:]+asym;segments=[];burns=[];flybys=[];penalty=0.
        try:
            for i in range(legs):
                duration=dates[i+1]-dates[i];f=z[2+i];split=dates[i]+f*duration
                r,v=kepler(ps[i][:3],velocity,f*duration*DAY)
                # The 3-year Earth return can coast beyond an aphelion. Enumerate
                # low-M alternatives after the chosen DSM, not a single branch.
                alternatives=[]
                selected=branch_choices[i] if branch_choices else None
                for m in ([selected[0]] if selected is not None else ([0,1] if bodies[i]==bodies[i+1] and duration>600 else [0])):
                    for low in ([selected[1]] if selected is not None else ([True] if m==0 else [True,False])):
                        try:
                            a,b=lambert(r,ps[i+1][:3],(1-f)*duration,(m,low));alternatives.append((np.linalg.norm(a-v),a,b))
                        except (ValueError,RuntimeError,AssertionError):pass
                if not alternatives:return 1e5 if not document else None
                magnitude,a,b=min(alternatives,key=lambda q:q[0]);burns.append(dict(jd_tdb=float(split),magnitude_kms=float(magnitude),vector_kms=(a-v).tolist()))
                segments.extend([dict(start_jd=float(dates[i]),end_jd=float(split),r=ps[i][:3].tolist(),v=velocity.tolist()),dict(start_jd=float(split),end_jd=float(dates[i+1]),r=r.tolist(),v=a.tolist())])
                # Sample both actual flown coasts for the UOP solar-clearance
                # preference, rather than penalizing an unflown osculating perihelion.
                for sr,sv,dd in [(ps[i][:3],velocity,f*duration),(r,a,(1-f)*duration)]:
                    minimum=min(np.linalg.norm(kepler(sr,sv,float(t)*DAY)[0])/AU for t in np.linspace(0,dd,9))
                    penalty+=50*max(0,.8-minimum)**2
                if i<legs-1:
                    vin=b-ps[i+1][3:];speed=np.linalg.norm(vin);axis=vin/speed
                    ref=np.cross(axis,[0,0,1]);ref/=np.linalg.norm(ref);side=np.cross(axis,ref)
                    logalt,phi=z[2+legs+2*i:4+legs+2*i];rp=BODIES[bodies[i+1]][2]+math.exp(logalt)
                    angle=2*math.asin(1/(1+rp*speed*speed/BODIES[bodies[i+1]][1]))
                    vout=speed*(math.cos(angle)*axis+math.sin(angle)*(math.cos(phi)*ref+math.sin(phi)*side))
                    velocity=ps[i+1][3:]+vout;flybys.append(dict(body=bodies[i+1],altitude_km=math.exp(logalt),incoming=vin.tolist(),outgoing=vout.tolist()))
            total=sum(q['magnitude_kms'] for q in burns);arrival=np.linalg.norm(b-ps[-1][3:]);score=total+penalty+.03*arrival
            if document:
                return dict(id='electric-seed',sequence='Edv'+'Edv'*(legs-1)+bodies[-1][0],bodies=bodies,dates_jd_tdb=dates.tolist(),events=[dict(body=bb,julian_date_tdb=float(dd)) for bb,dd in zip(bodies,dates)],segments=segments,
                    dsms=burns,seed_impulsive_total_delta_v_kms=total,arrival_vinf_kms=float(arrival),launch_c3_km2_s2=c3,score=score,flybys=flybys,seed_only=True,
                    note='Impulsive MGA initialization; not an accepted electric trajectory. All DSMs must be replaced by finite thrust and independently replayed.')
            if score<best[0]:best[:]=[score,z.copy()]
            return score
        except (ValueError,RuntimeError,OverflowError,ZeroDivisionError,AssertionError):return 1e5 if not document else None
    def callback(z,convergence):
        nonlocal generation
        generation+=1
        if generation%10==0:progress(message=f'Planar seed generation {generation}; impulsive score {best[0]:.3f} km/s',generation=generation,evaluations=calls)
    result=differential_evolution(evaluate,bounds,maxiter=iterations,popsize=popsize,seed=2035,polish=False,tol=1e-5,callback=callback,updating='immediate')
    local=minimize(evaluate,result.x,method='Powell',bounds=bounds,options=dict(maxiter=80,ftol=1e-7))
    chosen=local.x if local.fun<result.fun else result.x
    if best[0]<evaluate(chosen):chosen=best[1]
    report=evaluate(chosen,True)
    if report is None:raise ValueError('No planar electric initialization found')
    report.update(evaluations=calls,seed_variables=chosen.tolist(),optimizer='Seeded differential evolution and Powell; impulsive proxy only')
    return report
