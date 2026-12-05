from pathlib import Path
import sys,json,csv,datetime
import numpy as np
import matplotlib;matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
import matplotlib.dates as mdates
ROOT=Path(sys.argv[1]).resolve();sys.path.insert(0,str(ROOT))
from ephemeris import AU,DAY,calendar,atomic_json
from electric_propulsion import prepare_ephemerides
out=ROOT/'studies/electric_chains'/sys.argv[2];report=json.loads((out/'electric_report.json').read_text());assert report['feasible']
plan=json.loads((out/'plan.json').read_text());nodes=plan['nodes'];data=np.loadtxt(out/'trajectory.csv',delimiter=',',skiprows=1);launch=nodes[0]['periapsis_jd_tdb'];cutoff=json.loads((out/'options.json').read_text())['cutoff_jd_tdb']
ep=prepare_ephemerides(ROOT/'cache',['Earth','Uranus'],launch-20,nodes[-1]['periapsis_jd_tdb']+180)
plt.style.use('dark_background');fig,axes=plt.subplots(2,2,figsize=(15,10));fig.patch.set_facecolor('#151515')
for ax in axes.flat:ax.set_facecolor('#080808');ax.grid(alpha=.18)
colors=['#81dcd0','#af9aff','#ffb36b'];startdata=[]
for i,r in enumerate(report['legs']):
    y=np.loadtxt(out/f'leg_{i+1:02d}_diagnostic.csv',delimiter=',',skiprows=1);controls=json.loads((out/f'leg_{i+1:02d}_controls.json').read_text());edges=np.array(controls['edges_days']);u=np.array(controls['controls']);idx=np.clip(np.searchsorted(edges,y[:,0]-y[0,0],side='right')-1,0,len(u)-1);firing=np.linalg.norm(u[idx],axis=1)>.01
    for ax in [axes[0,0],axes[0,1]]:
        points=y[:,1:3]/AU;segments=np.stack([points[:-1],points[1:]],axis=1);lc=LineCollection(segments,colors=np.where(firing[:-1],'#ffb36b','#d7e2ec'),linewidths=1.7);ax.add_collection(lc)
    startdata.append(y)
for ax in [axes[0,0],axes[0,1]]:
    ax.scatter([0],[0],color='#ffdf76',s=55,label='Sun');ax.set_aspect('equal');ax.set(xlabel='Ecliptic X · AU',ylabel='Ecliptic Y · AU')
    for n in nodes:
        p=ep.state(n['body'],n['periapsis_jd_tdb'])[:3]/AU
        if ax is axes[0,0] and n['body']=='Uranus':continue
        ax.scatter([p[0]],[p[1]],s=34,color='#86cde3' if n['body']=='Uranus' else '#8be0b9',zorder=6)
        index=nodes.index(n);offset=(9,10) if n['body']=='Uranus' else (-12,[24,3,-16,0][index])
        ax.annotate(n['body']+' '+calendar(n['periapsis_jd_tdb'])[:10],(p[0],p[1]),xytext=offset,textcoords='offset points',fontsize=8,ha='left' if n['body']=='Uranus' else 'right')
axes[0,0].set(xlim=(-3.5,1.5),ylim=(-2.5,2.5),title='Earth-return geometry · orange = thrusting')
xy=data[:,1:3]/AU;lo=xy.min(axis=0)-1.;hi=xy.max(axis=0)+1.;axes[0,1].set(xlim=(lo[0],hi[0]),ylim=(lo[1],hi[1]),title='Complete cruise to Uranus · white = coast')
history=np.genfromtxt(out/'thrust_history.csv',delimiter=',',names=True);dates=[datetime.datetime(2000,1,1,12)+datetime.timedelta(days=float(t-2451545.)) for t in history['jd_tdb']]
axes[1,0].plot(dates,history['thrust_n']*1000,color='#ffb36b',lw=1.1);axes[1,0].set(title='Power-limited electric thrust',ylabel='Duty-averaged thrust · mN')
axes[1,1].plot(dates,history['mass_kg'],color='#81dcd0');axes[1,1].axhline(7577.8,color='#ff8787',ls='--',lw=1,label='Minimum permitted mass');axes[1,1].legend(fontsize=9);axes[1,1].set(title='Mass carried through both Earth assists',ylabel='Spacecraft + stage · kg')
for ax in axes[1]:
    ax.axvline(datetime.datetime(2000,1,1,12)+datetime.timedelta(days=cutoff-2451545.),color='#bbbbbb',ls=':',lw=1);ax.xaxis.set_major_locator(mdates.YearLocator(2));ax.xaxis.set_major_formatter(mdates.DateFormatter('%Y'))
fig.suptitle('UOP solar-electric reconstruction · EdvEdvEdvU\nC3 20.30 km²/s² · '+f'{report["initial_mass_kg"]:,.1f} kg at launch · {report["propellant_kg"]:,.1f} kg xenon · {report["integrated_thrust_delta_v_kms"]:.3f} km/s accumulated thrust Δv',fontsize=16)
fig.text(.5,.01,'Independent solar-arc replay passed. Simplified constant-Isp power model; new thrust solution, not the published control history. Chemical Uranus capture excluded.',ha='center',fontsize=9,color='#bfc7cf')
fig.tight_layout(rect=[0,.035,1,.92]);fig.savefig(out/'uop_electric_overview.png',dpi=170);plt.close(fig)
events=[dict(body=n['body'],kind=n['kind'],calendar_tdb=calendar(n['periapsis_jd_tdb']),jd_tdb=n['periapsis_jd_tdb'],altitude_km=n['altitude_km'],vinf_kms=n['vinf_kms']) for n in nodes]
with (out/'encounters.csv').open('w',newline='',encoding='utf-8') as f:
    w=csv.DictWriter(f,fieldnames=list(events[0]));w.writeheader();w.writerows(events)
print(json.dumps(dict(report={k:v for k,v in report.items() if k not in ['legs','flybys']},events=events),indent=2))
