"""Bepi-inspired finite-SOI Venus-Venus SEP experiment, not flight reconstruction.

Run from RoLaMGAS: python tools/study_low_thrust.py
First run fetches two small, geometric JPL Venus state queries. Reuses cached
planet states from tools/audit_bepicolombo.py; run that first if absent.
"""
from pathlib import Path
from dataclasses import asdict
import argparse,csv,json,sys
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from ephemeris import AU,DAY,MU_SUN,BODIES,atomic_json,calendar
from dynamics import lambert
from powered_flyby import geometry
from integrate_export import hyperbolic_time,hyperbolic_state
from tools.audit_bepicolombo import EVENTS,epoch
from tools.download_historical_seeds import query,rows
from low_thrust import ElectricVehicle,solve_arc,thrust_capacity

def boundaries(out):
    cache=ROOT/'studies/bepicolombo_fixed_dates'
    planets={b:np.array([r['position_km']+r['velocity_kms'] for r in rows(json.loads((cache/(b+'_horizons.json')).read_text()))]) for b in ['Earth','Venus','Mercury']}
    ts=np.array([epoch(e[2]) for e in EVENTS]);v=planets['Venus'];e=planets['Earth'];m=planets['Mercury']
    _,arrive=lambert(e[1,:3],v[2,:3],ts[2]-ts[1],(0,True))
    depart,arrive2=lambert(v[2,:3],v[3,:3],ts[3]-ts[2],(1,False))
    depart2,_=lambert(v[3,:3],m[4,:3],ts[4]-ts[3],(0,True))
    incoming=arrive-v[2,3:];outgoing=depart2-v[3,3:]
    vin1=depart-v[2,3:];vin2=arrive2-v[3,3:]
    new1=vin1/np.linalg.norm(vin1)*np.linalg.norm(incoming)
    new2=vin2/np.linalg.norm(vin2)*np.linalg.norm(outgoing)
    _,mu,radius,_=BODIES['Venus'];patches=[];dates=[];relative=[]
    for i,(a,b,floor,side) in enumerate([(incoming,new1,300.,1),(new2,outgoing,552.,-1)]):
        speed=np.linalg.norm(a);angle=np.arccos(np.clip(a@b/(speed*speed),-1,1))
        allowed=2*np.arcsin(1/(1+(radius+floor)*speed*speed/mu))
        if angle>=allowed:
            # Adjust incoming direction at the second encounter, keep outgoing fixed.
            unit=b/np.linalg.norm(b);perp=a/speed-unit*(a/speed@unit);perp/=np.linalg.norm(perp)
            a=speed*(np.cos(.999*allowed)*unit+np.sin(.999*allowed)*perp)
        soi=np.linalg.norm(v[i+2,:3])*(mu/MU_SUN)**.4
        g=geometry(mu,radius+floor,a,b,soi)
        if g['magnitude_kms']>1e-6:raise ValueError('Expected an unpowered flyby')
        dt=side*hyperbolic_time(mu,g['periapsis_radius_km'],speed,soi)
        relative.append(np.asarray(hyperbolic_state(mu,np.array(g['peri_position_km']),np.array(g['peri_in_velocity_kms']),dt)))
        dates.append(ts[i+2]+dt/DAY)
        patches.append(dict(event=EVENTS[i+2][0],periapsis_jd_tdb=ts[i+2],altitude_km=g['periapsis_radius_km']-radius,
           v_infinity_kms=speed,unpowered_join_error_mps=g['magnitude_kms']*1000,soi_radius_km=soi,
           boundary_jd_tdb=dates[-1],boundary_side='exit' if side>0 else 'entry'))
    f=out/'venus_soi_jpl.json'
    if not f.exists():atomic_json(f,query(str(BODIES['Venus'][0]),'500@10',dates))
    table=rows(json.loads(f.read_text()));actual=np.array([r['jd_tdb'] for r in table])
    if len(actual)!=2 or np.max(abs(actual-dates))>1e-7:raise ValueError('Wrong boundary ephemeris epochs')
    states=np.array([r['position_km']+r['velocity_kms'] for r in table])+np.array(relative)
    data=dict(start_jd_tdb=dates[0],end_jd_tdb=dates[1],start_state_km_kms=states[0].tolist(),target_state_km_kms=states[1].tolist(),
      patches=patches,seed_scalar_speed_gaps_mps=[float(abs(np.linalg.norm(incoming)-np.linalg.norm(vin1))*1000),float(abs(np.linalg.norm(outgoing)-np.linalg.norm(vin2))*1000)],
      note='Bepi-inspired adjusted unpowered Venus flybys; not actual spacecraft states, masses or thrust history. Flyby epochs fixed; Venus 1 altitude free above 300 km, Venus 2 above 552 km.')
    atomic_json(out/'boundaries.json',data);return data

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--maxiter',type=int,default=200);p.add_argument('--step-days',type=float,default=.25)
    p.add_argument('--segment-days',type=float,default=20);p.add_argument('--case',choices=['all','broad','coast','planned'],default='all')
    p.add_argument('--output',type=Path,default=ROOT/'studies/low_thrust_prototype');p.add_argument('--plot-only',action='store_true');a=p.parse_args();out=a.output.resolve();out.mkdir(parents=True,exist_ok=True)
    b=boundaries(out);start=np.array(b['start_state_km_kms']);target=np.array(b['target_state_km_kms']);days=b['end_jd_tdb']-b['start_jd_tdb'];vehicle=ElectricVehicle()
    print('Finite-SOI leg:',calendar(b['start_jd_tdb']),calendar(b['end_jd_tdb']),days,'days',flush=True)
    print('Unpowered Venus altitudes:',[q['altitude_km'] for q in b['patches']],flush=True)
    planned=[[epoch('2021-06-20T00:00:00')-b['start_jd_tdb'],epoch('2021-07-01T00:00:00')-b['start_jd_tdb']]]
    cases={'coast':[],'broad':[[7.,days-7.]],'planned':planned}
    atomic_json(out/'example_config.json',dict(frame='Sun/ECLIPJ2000 geometric km km/s TDB',start_jd_tdb=b['start_jd_tdb'],
       start_state_km_kms=start.tolist(),target_state_km_kms=target.tolist(),duration_days=days,vehicle=asdict(vehicle),thrust_windows_days=cases['broad'],
       solver=dict(segment_days=a.segment_days,step_days=a.step_days,maxiter=a.maxiter)))
    for name,windows in cases.items():
        if a.plot_only or a.case not in ['all',name]:continue
        print('Solving',name,'windows',windows,flush=True)
        segment=min(a.segment_days,3.) if name=='planned' else a.segment_days
        result=solve_arc(start,target,days,vehicle,windows=windows,segment_days=segment,step_days=a.step_days,maxiter=a.maxiter,
           progress=lambda r:print(name,json.dumps(r),flush=True))
        report=result['report'];report.update(start_jd_tdb=b['start_jd_tdb'],end_jd_tdb=b['end_jd_tdb'],case=name)
        atomic_json(out/(name+'_report.json'),report)
        atomic_json(out/(name+'_controls.json'),dict(edges_days=result['edges'].tolist(),controls=result['controls'].tolist()))
        states=result['states_km_kms_kg'];times=result['times_days']
        np.savetxt(out/(name+'_trajectory.csv'),np.column_stack([b['start_jd_tdb']+times,states]),delimiter=',',header='jd_tdb,x_km,y_km,z_km,vx_kms,vy_kms,vz_kms,mass_kg,integrated_thrust_delta_v_kms',comments='')
        with (out/(name+'_thrust_schedule.csv')).open('w',newline='') as f:
            w=csv.writer(f);w.writerow(['start_jd_tdb','end_jd_tdb','start_calendar_tdb','end_calendar_tdb','capacity_fraction','ux','uy','uz'])
            for t0,t1,u in zip(result['edges'],result['edges'][1:],result['controls']):w.writerow([b['start_jd_tdb']+t0,b['start_jd_tdb']+t1,calendar(b['start_jd_tdb']+t0),calendar(b['start_jd_tdb']+t1),np.linalg.norm(u),*u])
        print(name,json.dumps(report,indent=2),flush=True)
    plot(out,b,vehicle)

def plot(out,b,vehicle):
    import matplotlib;matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig,ax=plt.subplots(2,2,figsize=(13,10));fig.suptitle('Bepi-inspired Venus–Venus experiment: bounded solar electric propulsion')
    for name in ['coast','broad','planned']:
        file=out/(name+'_trajectory.csv')
        if not file.exists():continue
        q=np.loadtxt(file,delimiter=',',skiprows=1);t=q[:,0]-b['start_jd_tdb'];r=np.linalg.norm(q[:,1:4],axis=1)/AU
        label={'coast':'Coast only (miss)','broad':'Flexible windows (endpoint matched)','planned':'2019-plan window (no match found)'}[name]
        ax[0,0].plot(q[:,1]/AU,q[:,2]/AU,lw=.9,alpha=.6,label=label);ax[1,0].plot(t,q[:,7],label=label);ax[1,1].plot(t,q[:,8]*1000,label=label)
        c=json.loads((out/(name+'_controls.json')).read_text());edges=np.array(c['edges_days']);u=np.array(c['controls']);idx=np.clip(np.searchsorted(edges,t,side='right')-1,0,len(u)-1)
        force=np.array([thrust_capacity(rr,tt,vehicle.vector()) for rr,tt in zip(r,t)])*np.linalg.norm(u[idx],axis=1)
        ax[0,1].plot(t,force*1000,label=label)
        if name=='broad':
            thrust=q[:,1:3]/AU;thrust[force<1e-4]=np.nan
            ax[0,0].plot(thrust[:,0],thrust[:,1],lw=3,color='darkorange',label='Matched arc: thrusting >0.1 mN')
    for a in ax.flat:a.grid(alpha=.2);a.legend()
    ax[0,0].scatter([0],[0],c='orange',s=50);ax[0,0].scatter([b['start_state_km_kms'][0]/AU,b['target_state_km_kms'][0]/AU],[b['start_state_km_kms'][1]/AU,b['target_state_km_kms'][1]/AU],c='black',s=20)
    ax[0,0].annotate('Venus 1 exit',np.array(b['start_state_km_kms'][:2])/AU,xytext=(10,5),textcoords='offset points');ax[0,0].annotate('Venus 2 entry',np.array(b['target_state_km_kms'][:2])/AU,xytext=(10,5),textcoords='offset points')
    ax[0,0].legend(fontsize=7,loc='center');ax[0,0].set(xlabel='Ecliptic X (AU)',ylabel='Ecliptic Y (AU)',aspect='equal');ax[0,1].set(xlabel='Days after Venus SOI exit',ylabel='Duty-averaged thrust (mN)');ax[1,0].set(xlabel='Days after Venus SOI exit',ylabel='Spacecraft mass (kg)');ax[1,1].set(xlabel='Days after Venus SOI exit',ylabel='Integrated thrust Δv (m/s)')
    fig.tight_layout();fig.savefig(out/'venus_sep_experiment.png',dpi=170);plt.close(fig)

if __name__=='__main__':main()
