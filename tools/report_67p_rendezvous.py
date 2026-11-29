from pathlib import Path
from copy import deepcopy
import csv,json,sys,os
import numpy as np
try:import study_67p_rendezvous as study
except ImportError:import study_67p as study
ROOT=study.ROOT
sys.path.insert(0,str(ROOT/'tools'))
from study_resonant_transfers import audit_coasts
from ephemeris import DAY,AU,MU_SUN,calendar
from dynamics import kepler,Model
from mission_search import normalize,routes_for,get_ephemerides
from community import public_record
from trajectory_transfer import materialize
from search_options import export_options,import_options
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

out=ROOT/'studies'/'67p_rendezvous_20261128'
inputs=json.loads((out/'inputs.json').read_text());summaries=json.loads((out/'summary.json').read_text())
labels=['Original EdvEX','Refined EdvEX','Original EVEEX','Refined EVEEdvX','Two-DSM trial']
files=['6dc2ed0b9198_original.json','6dc2ed0b9198_best.json','d96fa7c4da04_original.json','d96fa7c4da04_terminal_best.json','d96fa7c4da04_extra_best.json']
qs=[json.loads((out/f).read_text()) for f in files]
reviews=[]
for index,q in enumerate(qs):
    source=inputs[study.IDS[0 if index<2 else 1]]
    config=deepcopy(source['config']);route=deepcopy(source['route']);route['id']=q['sequence']
    route['dsm_legs']=[b['leg_index'] for b in q['dsms']]
    config.update(sequences=[route['id']],arrival_date=None,arrival_window_jd=None,prefer_outbound_encounters=False)
    config['event_windows']=[[d['date'].removesuffix(' TDB')]*2 for d in q['events']]
    # Preserve full precision, not the second-rounded itinerary strings.
    from datetime import timedelta
    from ephemeris import EPOCH,JD0
    config['event_windows']=[[(EPOCH+timedelta(days=t-JD0)).isoformat(timespec='microseconds')]*2 for t in q['dates_jd_tdb']]
    config['launch_start']=config['event_windows'][0][0];config['launch_end']=config['launch_start']
    config['route_overrides']={route['id']:{key:route[key] for key in ('leg_days','branch_options')}}
    for k in ('event_windows_jd','launch_jd','effective_min_c3'):config.pop(k,None)
    c=normalize(config);rr=routes_for(c)[0];ep=get_ephemerides(c,[rr])
    model=Model(rr,c,ep);q['status']='passes_configured_patched_conic_screen'
    record=public_record(q,c,rr)
    assert record is not None
    reproduced=materialize(record,c,rr,ep)
    assert model.accepted(reproduced)
    audit=audit_coasts(reproduced);assert audit['passed'],audit
    name=labels[index].lower().replace(' ','_')
    doc=export_options(c)['document'];doc.update(trajectory=record,display_name=labels[index]+' to 67P',source_candidate_id=record['id'])
    assert import_options(doc)['config']['sequences']==[q['sequence']]
    materialize(doc['trajectory'],normalize(import_options(doc)['config']),rr,ep)
    (out/(name+'.options.json')).write_text(json.dumps(doc,indent=2),encoding='utf-8')
    item=study.diagnose(reproduced);item.update(label=labels[index],record_id=record['id'],coast_audit=audit,
        dsms=q['dsms'],transfer_file=name+'.options.json')
    reviews.append(item)
    print(labels[index],json.dumps(audit),flush=True)

colors=['#999999','#54bfd6','#d49065','#98de97','#d9a0c3']
plt.style.use('dark_background')
fig,axes=plt.subplots(2,2,figsize=(15,11));fig.patch.set_facecolor('#10151a')
for ax in axes.flat:ax.set_facecolor('#10151a')
def points(q):
    return np.vstack([np.array([kepler(np.array(s['r']),np.array(s['v']),dt*DAY)[0]/AU for dt in np.linspace(0,s['end_jd']-s['start_jd'],500)]) for s in q['segments']])
for family,ax in enumerate(axes[0]):
    for i in (2*family,2*family+1):
        p=points(qs[i]);ax.plot(p[:,0],p[:,1],color=colors[i],label=labels[i],lw=1.4,alpha=.9)
        ev=np.array([e['planet_state_km_kms'][:3] for e in qs[i]['events']])/AU
        ax.scatter(ev[:,0],ev[:,1],s=17,color=colors[i])
    q=qs[2*family+1];state=np.array(q['events'][-1]['planet_state_km_kms']);r=state[:3];v=state[3:]
    h=np.cross(r,v);ev=np.cross(v,h)/MU_SUN-r/np.linalg.norm(r);ecc=np.linalg.norm(ev);a=1/(2/np.linalg.norm(r)-v@v/MU_SUN)
    pp=ev/ecc;hh=h/np.linalg.norm(h);tt=np.cross(hh,pp);E=np.linspace(0,2*np.pi,800)
    ellipse=a*((np.cos(E)-ecc)[:,None]*pp+np.sqrt(1-ecc*ecc)*np.sin(E)[:,None]*tt)/AU
    ax.plot(ellipse[:,0],ellipse[:,1],ls='--',color='#e4c95e',lw=1.2,label='67P osculating orbit at arrival')
    ax.scatter(r[0]/AU,r[1]/AU,s=70,marker='*',c='#e4c95e',label='Refined encounter')
    ax.scatter(0,0,c='#ffcf5f',s=65,label='Sun');ax.set_aspect('equal',adjustable='datalim');ax.grid(alpha=.15)
    ax.set(xlabel='Ecliptic J2000 X (AU)',ylabel='Y (AU)',title=['Earth–DSM–Earth–67P','Earth–Venus–Earth–Earth–DSM–67P'][family]);ax.legend(fontsize=8,loc='best')
ax=axes[1,0];xx=np.arange(len(qs));dsm=np.array([q['total_dsm_kms'] for q in qs]);vinf=np.array([q['arrival_vinf_kms'] for q in qs])
ax.bar(xx,dsm,color='#548fbd',label='Cruise DSMs');ax.bar(xx,vinf,bottom=dsm,color=colors,label='Ideal rendezvous velocity cancellation')
for i in range(len(qs)):ax.text(i,dsm[i]+vinf[i]+.07,f'{dsm[i]+vinf[i]:.3f}',ha='center',fontsize=11)
ax.set_xticks(xx,labels,rotation=16,ha='right');ax.set(ylabel='Spacecraft Δv (km/s)',title='Onboard cost: cruise DSMs + ideal rendezvous');ax.set_ylim(0,4.8);ax.legend(fontsize=8);ax.grid(axis='y',alpha=.15)
ax=axes[1,1];width=.26
for j,(key,label,color) in enumerate(zip(('a_au','q_au','Q_au'),('Semi-major axis','Perihelion','Aphelion'),('#54bfd6','#98de97','#d49065'))):
    values=[reviews[i]['spacecraft'][key] for i in (2,3)]+[reviews[3]['comet'][key]]
    ax.bar(np.arange(3)+(j-1)*width,values,width,color=color,label=label)
ax.set_xticks(range(3),['Original final orbit','Refined final orbit','67P at refined arrival']);ax.tick_params(axis='x',labelsize=9)
ax.set(ylabel='AU',title='Matching orbit dimensions helps—but plane and phase also matter');ax.legend(fontsize=8);ax.grid(axis='y',alpha=.15)
fig.suptitle('67P rendezvous study · dates and DSMs optimized with original C3/burn limits',fontsize=15)
fig.text(.5,.012,'Sun-only coasts + instantaneous gravity assists · JPL geometric states · No comet proximity operations or finite-SOI patch burns included',ha='center',fontsize=9,color='#b0b9c1')
fig.tight_layout(rect=[0,.035,1,.96]);fig.savefig(out/'comparison.png',dpi=170);plt.close(fig)
(out/'review.json').write_text(json.dumps(reviews,indent=2),encoding='utf-8')
keys=['label','sequence','launch','arrival','c3','dsm_kms','arrival_vinf_kms','cruise_plus_rendezvous_kms','years','relative_plane_deg','max_flyby_mismatch_mps']
with (out/'comparison.csv').open('w',newline='',encoding='utf-8') as handle:
    writer=csv.DictWriter(handle,fieldnames=keys,extrasaction='ignore');writer.writeheader();writer.writerows(reviews)
lines=['# 67P rendezvous study','','The two supplied candidates reproduce against the existing JPL cache. These are local refinements, not global optima. Original candidates were preserved.','','| Candidate | C3 km²/s² | Cruise DSM km/s | Arrival relative speed km/s | DSM + ideal rendezvous km/s | Years |','|---|---:|---:|---:|---:|---:|']
for row in reviews:lines.append(f"| {row['label']} | {row['c3']:.3f} | {row['dsm_kms']:.3f} | {row['arrival_vinf_kms']:.3f} | {row['cruise_plus_rendezvous_kms']:.3f} | {row['years']:.3f} |")
lines+=['','![Comparison](comparison.png)','','## Interpretation','','Minimize the complete relative velocity vector, and count both cruise DSMs and the final matching maneuver. A smaller semi-major axis gives a shorter period for a bound Kepler orbit, but this alone does not ensure a low-speed encounter: perihelion, aphelion, orbital plane, orientation and phase all matter. A final Earth flyby constrains the outgoing orbit to pass near 1 AU, whereas 67P has perihelion near 1.287 AU at these arrivals. A later burn can remove that constraint.','','The original EVEEX arrives with a 7.09° relative plane angle; the refined EVEEdvX reduces it to 3.25°. The 700 m/s final-leg DSM is explicitly charged. Its arrival speed is still 1.4395 km/s and must also be removed for a rendezvous. The resulting 2.1395 km/s onboard total is 46.0% below the original 3.9626 km/s. C3 changes from 14.6696 to 13.9858 km²/s².','','Date-only refinement lowered the first candidate from 2.2976 to 2.1190 km/s arrival speed with its 700 m/s DSM cap unchanged. Another trial with a second DSM gave a lower onboard total around 2.660 km/s, but slightly higher C3 and an iteration-limit termination; the conservative exported EdvEX comparison uses the date-only improvement.','','An additional DSM before the final Earth assist lowered the best feasible trial to 0.8857 km/s of cruise DSMs plus 1.2083 km/s at rendezvous, or 2.0941 km/s total. C3 is 13.851 km²/s². This solver reached its iteration cap; it is a feasible preliminary candidate, not a converged optimum. Its largest flyby speed mismatch is below 0.01 m/s. Failure to improve further locally does not prove no better assist sequence exists.','','## Refined EVEEdvX itinerary','','| Event | Calendar TDB | JD TDB | Altitude km / Δv m/s |','|---|---|---:|---:|']
q=qs[3]
for i,event in enumerate(q['events']):
    fb=next((f for f in q['flybys'] if f['event_index']==i),None)
    lines.append(f"| {event['body']} | {event['date']} | {event['julian_date_tdb']:.9f} | {fb['conservative_equal_speed_altitude_km']:.2f} |" if fb else f"| {event['body']} | {event['date']} | {event['julian_date_tdb']:.9f} | — |")
for b in q['dsms']:lines.append(f"| DSM | {b['date']} | {b['julian_date_tdb']:.9f} | {1000*b['magnitude_kms']:.3f} m/s |")
lines+=['','## Checks and limits','','Each exported record was round-tripped through the app options importer and numerical trajectory materializer. Each coast was independently integrated using DOP853 under Sun-only gravity and compared to its encounter endpoint. Flyby speed matches and altitude limits were checked. This does not validate finite-SOI transitions, n-body perturbations, operational maneuver design, comet gravity, activity or station keeping. The final cancellation is an ideal impulsive rendezvous at the nominal comet ephemeris, not a close-orbit design. The onboard-cost comparison excludes launch injection; C3 is reported separately.','','## Rosetta reference','','Rosetta used three Earth gravity assists and one Mars assist. ESA describes about 775 m/s of relative-speed adjustment during the final May–August 2014 rendezvous sequence, not the whole mission delta-v. This study has not reproduced Rosetta’s exact route or achieved its final approach cost.','','- https://blogs.esa.int/rosetta/2014/08/01/how-rosetta-arrives-at-a-comet/','- https://www.esa.int/Science_Exploration/Space_Science/Rosetta/Rosetta_arrives_at_comet_destination','','## Reuse','','Import `refined_eveedvx.options.json` or `refined_edvex.options.json` through the app’s import-options control to load the selected trajectory. The files contain the exact numeric coast records as well as settings. Original records are included for comparison.','','From the RoLaMGAS source checkout with scientific dependencies installed:','','```powershell','python tools/study_67p_rendezvous.py --inputs studies/67p_rendezvous_20261128/inputs.json --terminal-dsm --extra-assist-dsm','```','','Use `--cache PATH` for another JPL cache, `--windows 30 180 365` to select date neighborhoods, and `--iterations 300` to adjust the local solve. The saved inputs replace any need for the original run folders. No uploads occur. The ephemeris cache must cover the requested date windows; otherwise prepare/download that coverage in the app first.']
(out/'README.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
print('Saved figures, checked import files, CSV and README in '+str(out))
