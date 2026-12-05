"""Fixed-date ballistic branch audit, not a low-thrust BepiColombo reconstruction.

Run independently: python tools/audit_bepicolombo.py
Only three small JPL planet queries are downloaded, then cached. No AI or
community upload is involved. No velocity discontinuity is exported as a mission.
"""
from pathlib import Path
import argparse,csv,json,math,sys
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from ephemeris import jd,DAY,AU,BODIES,atomic_json
from dynamics import lambert,flyby,kepler
from tools.download_historical_seeds import query,rows

# Published UTC epochs, to minute precision. Not flight-navigation event kernels.
EVENTS=[
 ('Launch','Earth','2018-10-20T01:45:00',None),
 ('Earth flyby','Earth','2020-04-10T04:25:00',12700.),
 ('Venus 1','Venus','2020-10-15T03:58:00',10720.),
 ('Venus 2','Venus','2021-08-10T13:52:00',552.),
 ('Mercury 1','Mercury','2021-10-01T23:35:00',199.),
 ('Mercury 2','Mercury','2022-06-23T09:44:00',200.),
 ('Mercury 3','Mercury','2023-06-19T19:34:00',236.),
 ('Mercury 4','Mercury','2024-09-04T21:48:00',165.),
 ('Mercury 5','Mercury','2024-12-01T14:23:00',37626.),
 ('Mercury 6','Mercury','2025-01-08T05:59:00',295.),
 ('Mercury arrival','Mercury','2026-11-21T18:24:00',None),
]
SOURCES=[
 'https://en.wikipedia.org/wiki/BepiColombo#Trajectory_and_timeline',
 'https://www.esa.int/media/bepicolombo-journey-timeline',
 'https://www.esa.int/articles/about-us/directorates/science/bepicolombo/latest-updates-bepicolombo-s-arrival-at-mercury',
 'https://www.issfd.org/ISSFD_2019/ISSFD_2019_AIAC18_Budnik-Frank.pdf',
]

def epoch(utc):
    # TAI-UTC = 37 s for these dates; leading TDB-TT periodic terms.
    tt=jd(utc)+69.184/DAY;g=math.radians(357.53+.9856003*(tt-2451545.))
    return tt+(.001657*math.sin(g)+.000022*math.sin(2*g))/DAY

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--max-m',type=int,default=12);p.add_argument('--min-c3',type=float,default=5.)
    p.add_argument('--max-c3',type=float,default=60.);p.add_argument('--output',type=Path,default=ROOT/'studies/bepicolombo_fixed_dates')
    a=p.parse_args()
    if not 0<=a.max_m<=30 or not 0<=a.min_c3<a.max_c3:raise ValueError('Invalid branch/C3 limits')
    out=a.output.resolve();out.mkdir(parents=True,exist_ok=True);epochs=np.array([epoch(e[2]) for e in EVENTS]);planet={}
    for body in ['Earth','Venus','Mercury']:
        file=out/(body+'_horizons.json')
        if not file.exists():atomic_json(file,query(str(BODIES[body][0]),'500@10',epochs))
        data=rows(json.loads(file.read_text(encoding='utf-8')))
        if len(data)!=len(epochs) or max(abs(d['jd_tdb']-t) for d,t in zip(data,epochs))>1e-7:raise ValueError('Wrong cached JPL epochs')
        planet[body]=np.array([d['position_km']+d['velocity_kms'] for d in data])
        print('JPL states ready:',body,flush=True)
    states=np.array([planet[e[1]][i] for i,e in enumerate(EVENTS)]);legs=[]
    for i,days in enumerate(np.diff(epochs)):
        options=[]
        for m in range(a.max_m+1):
            for low in ([True] if m==0 else [True,False]):
                try:
                    va,vb=lambert(states[i,:3],states[i+1,:3],days,(m,low))
                    if not np.isfinite(va).all() or not np.isfinite(vb).all():continue
                    c3=float(np.sum((va-states[i,3:])**2))
                    if i==0 and not a.min_c3<=c3<=a.max_c3:continue
                    options.append(dict(m=m,low=low,va=va,vb=vb,c3=c3))
                except (ValueError,RuntimeError,AssertionError,OverflowError):pass
        if not options:raise ValueError('No branch for leg '+str(i)+' within requested bounds; dates are fixed, no DSM has been inserted')
        legs.append(options);print('Leg',i,EVENTS[i][1]+'-'+EVENTS[i+1][1],round(days,3),'days:',len(options),'branches',flush=True)
    def join(i,left,right):
        body=EVENTS[i][1];floor=EVENTS[i][3]
        return flyby(body,left['vb']-states[i,3:],right['va']-states[i,3:],floor,20.)
    # An explicit diagnostic ranking, not a claimed maneuver budget or optimum.
    costs=[.01*abs(q['c3']-3.475**2) for q in legs[0]];parents=[]
    for i in range(1,len(legs)):
        next_cost=[];back=[]
        for right in legs[i]:
            ranked=[]
            for k,left in enumerate(legs[i-1]):
                f=join(i,left,right)
                proxy=f['speed_mismatch_mps']/1000+max(0.,-f['turn_margin_deg'])*math.pi/180*max(f['vinf_in_kms'],f['vinf_out_kms'])
                ranked.append(costs[k]+proxy)
            k=int(np.argmin(ranked));next_cost.append(ranked[k]);back.append(k)
        costs=next_cost;parents.append(back)
    k=int(np.argmin(costs));rank=costs[k];selected=[k]
    for back in reversed(parents):k=back[k];selected.append(k)
    selected.reverse();chosen=[opts[k] for opts,k in zip(legs,selected)]
    encounters=[]
    for i in range(1,len(EVENTS)-1):
        f=join(i,chosen[i-1],chosen[i]);f.update(event=EVENTS[i][0],published_utc=EVENTS[i][2],julian_date_tdb=float(epochs[i]),published_altitude_km=EVENTS[i][3]);encounters.append(f)
    report=dict(description='Fixed-date, prograde, multi-revolution Lambert audit. Not an SEP reconstruction or accepted mission.',sources=SOURCES,
      time_note='Published UTC minute epochs converted via TT (+69.184 s), plus leading TDB periodic terms; not flight-navigation timing.',
      launch_c3_km2_s2=chosen[0]['c3'],reference_departure_c3_km2_s2=3.475**2,
      arrival_vinf_kms=float(np.linalg.norm(chosen[-1]['vb']-states[-1,3:])),
      branch_counts=list(map(len,legs)),branch_scan_max_m=a.max_m,
      selected_branches=[dict(m=q['m'],low=q['low']) for q in chosen],
      diagnostic_warning='Planet-center Lambert endpoints can produce nearly co-orbital Mercury branches. Very low arrival V-infinity is not a validated capture; no finite SOI or surface-boundary validation is performed.',
      ranking_proxy=rank,ranking_note='Speed mismatches + turn deficits rank branches only. This sum is not an impulsive delta-v budget.',
      maximum_speed_mismatch_mps=max(f['speed_mismatch_mps'] for f in encounters),
      passes_all_unpowered_screens=all(f['passes_speed_tolerance'] and f['passes_turn_screen'] for f in encounters),
      flybys=encounters,accepted=False,solar_electric_propulsion_modeled=False,spacecraft_ephemeris_compared=False)
    atomic_json(out/'audit.json',report)
    with (out/'flybys.csv').open('w',newline='',encoding='utf-8') as file:
        fields=['event','published_utc','julian_date_tdb','vinf_in_kms','vinf_out_kms','speed_mismatch_mps','turn_angle_deg','max_turn_deg','published_altitude_km','conservative_equal_speed_altitude_km','passes_speed_tolerance','passes_turn_screen']
        w=csv.DictWriter(file,fieldnames=fields,extrasaction='ignore');w.writeheader();w.writerows(encounters)
    import matplotlib;matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    for file in (ROOT/'gui_assets/fonts').glob('*.ttf'):font_manager.fontManager.addfont(file)
    plt.rcParams['font.family']=font_manager.FontProperties(fname=ROOT/'gui_assets/fonts/Greyscale_Basic_Regular.ttf').get_name()
    fig,(ax,bx)=plt.subplots(1,2,figsize=(14,6));fig.suptitle('BepiColombo dates: ballistic Lambert audit (not the flown low-thrust trajectory)')
    for i,q in enumerate(chosen):
        t=np.linspace(0,(epochs[i+1]-epochs[i])*DAY,max(100,100*(q['m']+1)))
        pts=np.array([kepler(states[i,:3],q['va'],s)[0]/AU for s in t])
        ax.plot(pts[:,0],pts[:,1],lw=.8,label=EVENTS[i][0]+' → '+EVENTS[i+1][0])
    ax.scatter(states[:,0]/AU,states[:,1]/AU,s=12,c='black');ax.scatter([0],[0],s=35,c='gold');ax.set_aspect('equal');ax.set_xlabel('Ecliptic X (AU)');ax.set_ylabel('Ecliptic Y (AU)');ax.grid(alpha=.2)
    bx.barh([f['event'] for f in encounters],[f['speed_mismatch_mps'] for f in encounters]);bx.invert_yaxis();bx.set_xlabel('Incoming/outgoing V-infinity speed mismatch (m/s) — not a burn');bx.axvline(20,color='red',lw=1,label='20 m/s screening tolerance');bx.legend();fig.tight_layout();fig.savefig(out/'ballistic_audit.png',dpi=160);plt.close(fig)
    (out/'README.md').write_text('# BepiColombo fixed-date ballistic audit\n\nThis is a branch diagnostic, not a reconstructed flight trajectory. The real mission uses sustained solar electric propulsion. Exact published encounter dates, geometric JPL planet states, prograde Lambert branches up to M='+str(a.max_m)+' and the published flyby altitudes were used. No DSMs were inserted and no spacecraft state was downloaded. The near-co-orbital Mercury branches are diagnostic artifacts of planet-center targeting, not validated capture trajectories. Default launch C3 bounds are 5-60; no first-leg branch fits 5-30 at these fixed dates. The branch-ranking proxy and V-infinity speed gaps are not maneuver budgets. A failed unpowered screen is expected and does not show the flown mission is infeasible. The nominal 2026-11-21 arrival is retained. All results stay local; no candidate or XYZV is uploaded.\n\nRe-run from the source folder with `python tools/audit_bepicolombo.py`. Saved planet queries are reused offline.\n',encoding='utf-8')
    print(json.dumps({k:report[k] for k in ['launch_c3_km2_s2','arrival_vinf_kms','branch_counts','maximum_speed_mismatch_mps','passes_all_unpowered_screens']},indent=2),flush=True)
    print('Saved',out,flush=True)

if __name__=='__main__':main()

