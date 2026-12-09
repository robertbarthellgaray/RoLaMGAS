"""Create a local review gallery and selected-candidate JSON downloads."""
from pathlib import Path
import argparse,csv,html,json,shutil,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from dynamics import kepler
from ephemeris import AU,DAY,calendar

ROOT=Path(__file__).resolve().parents[1]
def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,default=ROOT/'releases/testing/v0.3.1-test5/Reconstructed studies');a=p.parse_args();out=a.output;out.mkdir(parents=True,exist_ok=True)
    for name in ('cases','plots','CALYPSO','Freedom'):(out/name).mkdir(exist_ok=True)
    rows=[];panels=[]
    for path in sorted((ROOT/'research/proposal_reconstructions').glob('*/candidate.json')):
        q=json.loads(path.read_text(encoding='utf-8'));audit=json.loads((path.parent/'audit.json').read_text());source=q['reference'];key=source['id']
        if not audit.get('passed'):continue
        shutil.copy2(path.parent/'import-trajectory.json',out/'cases'/(key+'.json'))
        fig,axes=plt.subplots(1,2,figsize=(13,5),facecolor='#171717')
        for ax in axes:ax.set_facecolor('#000000');ax.tick_params(colors='#ddd');ax.xaxis.label.set_color('#ddd');ax.yaxis.label.set_color('#ddd');ax.set(xlabel='Ecliptic x · AU',ylabel='Ecliptic y · AU');ax.set_aspect('equal',adjustable='datalim')
        for i,s in enumerate(q['segments']):
            points=np.array([kepler(np.array(s['r']),np.array(s['v']),t)[0]/AU for t in np.linspace(0,(s['end_jd']-s['start_jd'])*DAY,500)])
            for ax in axes:ax.plot(points[:,0],points[:,1],lw=1.,color=['#71ccff','#ffbd69','#b8ed99','#c6a8ff','#f492ab'][i%5])
        for e in q['events']:
            point=np.array(e['planet_state_km_kms'][:3])/AU
            for ax in axes:ax.scatter(*point[:2],s=12,c='white')
            axes[0].annotate(e['body']+' '+e['date'][:10],point[:2],color='#ddd',fontsize=7,xytext=(4,4),textcoords='offset points')
        for ax in axes:ax.scatter(0,0,c='#ffd45e',s=30)
        axes[1].set(xlim=(-3,3),ylim=(-3,3));axes[1].set_aspect('equal',adjustable='box')
        axes[0].set_title('Full heliocentric cruise',color='white');axes[1].set_title('Inner-system detail',color='white')
        fig.suptitle(f"{q['sequence']} · C3 {q['launch_c3_km2_s2']:.3f} km²/s² · {q['duration_years']:.3f} yr · arrival V∞ {q['arrival_vinf_kms']:.3f} km/s",color='white')
        fig.tight_layout();fig.savefig(out/'plots'/(key+'.png'),dpi=140,facecolor=fig.get_facecolor());plt.close(fig)
        row=dict(id=q['id'],name=source['name'],sequence=q['sequence'],departure=q['launch_date'],arrival=q['arrival_date'],years=q['duration_years'],c3=q['launch_c3_km2_s2'],modeled_dv_kms=q['total_dsm_kms'],arrival_vinf_kms=q['arrival_vinf_kms'],max_gap_mps=q['max_vinf_mismatch_mps'],coast_error_km=audit['maximum_dop853_endpoint_error_km']);rows.append(row)
        events=''.join('<tr><td>'+html.escape(e['body'])+'</td><td>'+html.escape(e['date'])+'</td></tr>' for e in q['events'])
        panels.append(f'<article><h2>{html.escape(source["name"])}</h2><p>{q["sequence"]} · C3 {row["c3"]:.4f} · {row["years"]:.4f} years · arrival V∞ {row["arrival_vinf_kms"]:.4f} km/s · largest flyby gap {row["max_gap_mps"]:.6g} m/s</p><img src="plots/{key}.png" alt="{html.escape(q["sequence"])} trajectory"><p><a download href="cases/{key}.json">Import this trajectory JSON ↓</a></p><table>{events}</table><p class="muted">Sun-only Lambert/Kepler coasts with screened asymptotic turns. Finite flybys are built separately in the app. Independent coast replay error ≤ {row["coast_error_km"]:.4g} km.</p></article>')
    if rows:
        with (out/'comparison.csv').open('w',newline='',encoding='utf-8') as f:w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    # These two studies include actually propagated finite encounter patches.
    for folder,source,names in [('CALYPSO',ROOT/'research/calypso',['calypso_2035.xyzv','calypso_2035.csv','bridge_best.json','bridge_audit.json']),('Freedom',ROOT/'research/freedom_2028',['trajectory.xyzv','trajectory.csv','electric_report.json','electric_report.html','electric_trajectory.png','source_assumptions.json','mission_events.csv','thrust_schedule.csv'])]:
        for name in names:
            if (source/name).is_file():shutil.copy2(source/name,out/folder/name)
    cal=np.loadtxt(out/'CALYPSO/calypso_2035.xyzv');bridge=json.loads((out/'CALYPSO/bridge_best.json').read_text());epoch=bridge['patch']['epoch']
    fig,axes=plt.subplots(1,2,figsize=(13,5));axes[0].plot(cal[:,1]/AU,cal[:,2]/AU,lw=.8);axes[0].scatter(0,0,c='orange');axes[0].set(xlabel='Ecliptic x · AU',ylabel='Ecliptic y · AU',title='CALYPSO: finite Earth–Jupiter–Uranus/Ariel–KBO')
    # Exact moon-frame two-body path, rather than a center-marker shortcut.
    from moon_flyby_bridge import propagate
    peri=np.array(bridge['patch']['peri_state']);span=(bridge['patch']['outbound']['moon_boundary_date']-epoch)*DAY
    local=np.array([propagate(peri,t,83.5) for t in np.linspace(-span,span,401)]);radial=peri[:3]/np.linalg.norm(peri[:3]);tangent=peri[3:]/np.linalg.norm(peri[3:]);axes[1].plot(local[:,:3]@radial,local[:,:3]@tangent,color='tab:red');axes[1].add_patch(plt.Circle((0,0),578.9,color='gray'));axes[1].set(xlabel='Periapsis axis · km',ylabel='Transverse axis · km',title=f'Ariel: 450 km altitude · {bridge["correction_kms"]*1000:.2f} m/s added cruise correction')
    for ax in axes:ax.set_aspect('equal',adjustable='datalim');ax.grid(alpha=.2)
    fig.tight_layout();fig.savefig(out/'CALYPSO/calypso.png',dpi=160);plt.close(fig)
    guide=ROOT/'docs/PAPER_RECONSTRUCTIONS_20261208.md';shutil.copy2(guide,out/'README.md')
    text='''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>RoLaMGAS — reconstructed studies</title><style>body{background:#171717;color:#ddd;font:17px system-ui;max-width:1300px;margin:auto;padding:24px}article{border-top:1px solid #555;padding:20px 0}a{color:#a7e6df;border:1px solid #722;padding:6px;display:inline-block}a:hover{border-color:#f44}img{max-width:100%}table{border-collapse:collapse}td{padding:5px 18px 5px 0}.muted{color:#aaa}h1,h2{color:white}</style><h1>Reconstructed trajectory studies</h1><p>Six paper-inspired chemical reconstructions, three original Saturn examples, a finite Ariel-to-KBO bridge, and a Freedom-inspired hybrid electric Mars study. Passing refers to the stated reduced model, not n-body navigation validation. Unsuccessful proposal fits were not promoted to passing references.</p><p>To load a chemical result, download its JSON and use <b>Import options / website trajectory</b> in RoLaMGAS. The JSON contains the actual selected physical trajectory. The example selector also has the corresponding search settings.</p><p><a href="comparison.csv" download>Comparison CSV ↓</a> <a href="README.md">Full findings, limits and sources</a></p><article><h2>CALYPSO: finite Ariel flyby and onward KBO encounter</h2><img src="CALYPSO/calypso.png" alt="CALYPSO cruise and Ariel flyby"><p><a href="CALYPSO/calypso_2035.xyzv" download>Full finite trajectory XYZV ↓</a> <a href="CALYPSO/calypso_2035.csv" download>CSV ↓</a> <a href="CALYPSO/bridge_best.json">Bridge details</a> <a href="CALYPSO/bridge_audit.json">Independent replay</a></p><p>The upstream EJU prefix appears below as an app-importable JSON. In the inspector, Target another body → Fly through a moon → Load CALYPSO onward settings recreates the finite branch.</p></article><article><h2>SR-1 Freedom-inspired 2028 Mars transfer</h2><img src="Freedom/electric_trajectory.png" alt="Freedom-inspired powered and coast arcs"><p><a href="Freedom/trajectory.xyzv" download>Finite-thrust XYZV ↓</a> <a href="Freedom/trajectory.csv" download>CSV ↓</a> <a href="Freedom/electric_report.html">Electric report and calendar</a> <a href="Freedom/source_assumptions.json">Published values vs assumptions</a></p><p>NASA architecture-inspired first Mars flyby; exact flight vectors, propulsion history and shutdown date are not public here. This is not an official NASA trajectory or a reconstruction of later SkyFall operations.</p></article>'''
    (out/'index.html').write_text(text+'\n'.join(panels)+'</html>',encoding='utf-8')
    print('Local review gallery:',out/'index.html',flush=True)

if __name__=='__main__':main()
