"""Audit saved lunar studies and export plots, event CSVs and finite departure states.

Run after study_lunar_departures.py. Does not publish or auto-share prototypes.
"""
import argparse,csv,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from ephemeris import Ephemerides,BODIES,DAY,MU_SUN,calendar,atomic_json
from lunar_departure import EARTH_MU,MOON_MU,audit_departure,direct_departure_comparison
from horizons_targets import register_target
from moon_flyby_bridge import propagate
from tools.study_lunar_departures import serial


def export_report(folder,cache=Path('cache')):
    register_target(dict(name='Moon',id='301',command='301',kind='natural_satellite',parent_body='Earth'))
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    summaries=[];AU=149597870.7
    fig,axes=plt.subplots(2,2,figsize=(13,10),facecolor='#141b24')
    for ax in axes.flat:
        ax.set_facecolor('#09111b');ax.tick_params(colors='#d8e3ef')
        ax.xaxis.label.set_color('#d8e3ef');ax.yaxis.label.set_color('#d8e3ef')
        ax.title.set_color('#d8e3ef');ax.grid(alpha=.15)
        for s in ax.spines.values():s.set_color('#4a6072')
    for label,color,axis in zip(['EMoV','EMoVEEJ','EMoJ'],['#79d8bd','#e9bc75','#a6b8ff'],[axes[0,1],axes[1,0],axes[1,1]]):
        file=folder/(label+'_best.json')
        if not file.exists():continue
        q=json.loads(file.read_text(encoding='utf-8'));p=q['patch']
        ref=json.loads((folder/(label+'_summary.json')).read_text(encoding='utf-8'))['reference']
        solar=Ephemerides(cache,list(set(ref['bodies'])),p['launch_date']-2,q['dates'][-1]+2,1.)
        relative=Ephemerides(cache/'system_relative/399',['Moon'],p['entry_date']-1,p['exit_date']+1,.125,center_id=399)
        earth=lambda t:solar.state('Earth',t)
        moon=lambda t:relative.state('Moon',t)
        audit=audit_departure(q,earth,moon,solar.state)
        comparison=direct_departure_comparison(q,solar.state,p['parking_radius_km'],ref['branches'][0])
        q['numerical_audit']=audit;q['same_date_comparison']=comparison
        atomic_json(file,q)
        if not audit['passed']:raise ValueError(label+' failed independent replay')
        parts=[]
        def sample(a,b,y,mu,center,step):
            ts=np.unique(np.r_[a,np.arange(a,b,step),b]);ys=np.array([propagate(y,(t-a)*DAY,mu)+center(t) for t in ts])
            parts.append(np.c_[ts,ys]);return ts,ys
        # Exact SOI and periapsis states are included. Planetary center-targeted
        # downstream legs are deliberately omitted from this finite state file.
        sample(p['launch_date'],p['entry_date'],p['launch_state'],EARTH_MU,earth,.02)
        center=lambda t:earth(t)+moon(t)
        sample(p['entry_date'],p['epoch'],p['moon']['entry'],MOON_MU,center,max(10/DAY,(p['epoch']-p['entry_date'])/100))
        sample(p['epoch'],p['exit_date'],p['moon']['peri_state'],MOON_MU,center,max(10/DAY,(p['exit_date']-p['epoch'])/100))
        sample(p['exit_date'],p['escape_date'],p['exit_parent_state'],EARTH_MU,earth,.02)
        departure_rows=np.vstack(parts)
        geocentric=departure_rows[:,1:4]-np.array([earth(t)[:3] for t in departure_rows[:,0]])
        axes[0,0].plot(geocentric[:,0]/1000,geocentric[:,1]/1000,color=color,label=label)
        axes[0,0].scatter(*moon(p['epoch'])[:2]/1000,color=color,s=15)
        first=q['arcs'][0]
        sample(p['escape_date'],first['end_jd'],np.r_[first['r'],first['v']],MU_SUN,lambda t:np.zeros(6),1.)
        rows=np.vstack(parts);rows=rows[np.r_[True,np.diff(rows[:,0])>1e-10]]
        with (folder/(label+'_departure.csv')).open('w',newline='',encoding='utf-8') as f:
            writer=csv.writer(f);writer.writerow(['JD_TDB','X_km','Y_km','Z_km','VX_km_s','VY_km_s','VZ_km_s']);writer.writerows(rows)
        events=[('Earth launch',p['launch_date'],200.),('Moon SOI entry',p['entry_date'],None),
            ('Moon closest approach',p['epoch'],p['moon_altitude_km']),('Moon SOI exit',p['exit_date'],None),
            ('Earth SOI exit',p['escape_date'],None)]
        events += [(arc['body']+' encounter',arc['end_jd'],None) for arc in q['arcs']]
        with (folder/(label+'_events.csv')).open('w',newline='',encoding='utf-8') as f:
            writer=csv.writer(f);writer.writerow(['event','calendar_TDB','JD_TDB','altitude_km']);writer.writerows((name,calendar(t),t,alt) for name,t,alt in events)
        for arc in q['arcs']:
            dates=np.linspace(arc['start_jd'],arc['end_jd'],700)
            pts=np.array([propagate(np.r_[arc['r'],arc['v']],(t-arc['start_jd'])*DAY,MU_SUN)[:3] for t in dates])/AU
            axis.plot(pts[:,0],pts[:,1],color=color,lw=1.3)
            point=solar.state(arc['body'],arc['end_jd'])[:2]/AU
            axis.scatter(*point,color='#e1eafa',s=15);axis.annotate(arc['body']+' '+calendar(arc['end_jd'])[:10],point,color='#d8e3ef',fontsize=7,xytext=(5,5),textcoords='offset points')
        axis.scatter(0,0,color='#ffd56c',s=30)
        axis.set_title(f"{label} | launch C3 {p['launch_c3_km2_s2']:.2f} | arrival V∞ {q['arrival_vinf_kms']:.2f} km/s")
        axis.set_xlabel('Ecliptic X · AU');axis.set_ylabel('Ecliptic Y · AU');axis.set_aspect('equal',adjustable='datalim')
        summaries.append(dict(sequence=label,launch=calendar(p['launch_date']),moon=calendar(p['epoch']),arrival=calendar(q['dates'][-1]),
            launch_c3=p['launch_c3_km2_s2'],escape_c3=p['escape_c3_km2_s2'],vinf=q['arrival_vinf_kms'],audit=audit,comparison=comparison))
    axes[0,0].scatter(0,0,color='#8ab8eb',s=30);axes[0,0].set_title('Finite lunar departure · Earth-centered')
    axes[0,0].set_xlabel('X · thousand km');axes[0,0].set_ylabel('Y · thousand km');axes[0,0].legend(facecolor='#141b24',labelcolor='#d8e3ef')
    axes[0,0].set_aspect('equal',adjustable='datalim')
    fig.suptitle('Lunar departure studies · JPL vectors · patched conics',color='#e8f1f7',fontsize=16)
    fig.text(.5,.015,'Independent two-body replay passed. Downstream planet flybys remain asymptotic screens; not n-body validated.',ha='center',color='#bdcbd6',fontsize=9)
    fig.tight_layout(rect=(0,.035,1,.96));fig.savefig(folder/'lunar_departure_comparison.png',dpi=170);plt.close(fig)
    atomic_json(folder/'validated_summary.json',serial(summaries))
    print(json.dumps(serial(summaries),indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('folder',type=Path);p.add_argument('--cache',type=Path,default=Path('cache'));args=p.parse_args();export_report(args.folder,args.cache)
