"""Join a reconstructed CALYPSO cruise through moving Ariel to the actual KBO.

Requires cached JPL heliocentric Uranus/KBO vectors and parent-relative Ariel
vectors. Failed trials are diagnostics, not a flyby reconstruction or seed.
"""
from pathlib import Path
import argparse,json,math,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from ephemeris import Ephemerides,BODIES,jd,atomic_json
from horizons_targets import register_target
from moon_flyby_bridge import BridgeSystem,unit,solve_bridge,sample_bridge

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--attempts',type=int,default=12);p.add_argument('--iterations',type=int,default=300);a=p.parse_args()
    out=Path('research/calypso');out.mkdir(parents=True,exist_ok=True)
    q=json.loads(Path('research/proposal_reconstructions/calypso_eju/candidate.json').read_text(encoding='utf-8'))
    target=json.loads((out/'target.json').read_text(encoding='utf-8'));register_target(target)
    register_target(dict(name='Ariel',id='701',command='701',kind='natural_satellite',parent_body='Uranus'))
    pe=Ephemerides('cache',['Uranus'],jd('2040-01-01'),jd('2043-01-01'),1.);me=Ephemerides('cache',['Ariel'],jd('2041-10-29'),jd('2041-11-04'),1/48,center_id=799);te=Ephemerides('cache',[target['name']],jd('2052-01-01'),jd('2053-01-01'),2.)
    previous=json.loads((out/'bridge_best.json').read_text()) if (out/'bridge_best.json').exists() else None
    target_velocity=te.state(target['name'],previous['next_arrival'])[3:] if previous else np.zeros(3)
    relative_velocity=np.array(previous['next_arrival_velocity'])-target_velocity if previous else np.array([1.,0.,0.])
    aim_offset=1000.*unit(np.cross(relative_velocity,[0.,0.,1.]))
    parent=lambda t:pe.state('Uranus',t);moon=lambda t:me.state('Ariel',t)
    def destination(t):
        state=te.state(target['name'],t).copy();state[:3]+=aim_offset;return state
    system=BridgeSystem(BODIES['Uranus'][1],BODIES['Uranus'][2],83.5,578.9);encounter=jd('2041-11-01')+.5;arrival=jd('2052-09-09')+.5
    segment=q['segments'][-1];source_rows=None
    if (out/'source_export/integration_report.json').is_file():
        from moon_targeting import finite_source
        segment,source_rows,_=finite_source(out/'source_export/trajectory.xyzv',json.loads((out/'source_export/integration_report.json').read_text()))
    incoming=unit(q['arrival_vinf_vector_kms'])*math.sqrt(q['arrival_vinf_kms']**2+2*system.parent_mu/np.linalg.norm(moon(encounter)[:3]));relative=incoming-moon(encounter)[3:];speed=np.linalg.norm(relative);vhat=unit(relative)
    basis=unit(np.cross(vhat,[0,0,1.]));other=np.cross(vhat,basis);best=None
    for trial in range(a.attempts):
        beta=2*math.pi*trial/a.attempts;rhat=basis*math.cos(beta)+other*math.sin(beta);lon=math.atan2(rhat[1],rhat[0]);lat=math.asin(rhat[2]);east=np.array([-math.sin(lon),math.cos(lon),0.]);north=np.cross(rhat,east);heading=math.atan2(vhat@north,vhat@east)
        guess=[0.,lon,lat,heading,speed,0.,.15]
        if trial==0 and previous and previous.get('feasible'):guess=previous['controls']
        try:
            result=solve_bridge(segment,encounter,arrival,450.,parent,moon,destination,system,guess,encounter_window_days=.49999,arrival_window_days=.49999,correction_limit_kms=.7,max_nfev=a.iterations,
                progress=lambda **kw:print(json.dumps(dict(trial=trial,**kw)),flush=True))
            gap=result['boundary_velocity_residual_kms'];metric=float(np.linalg.norm(gap));result['target_identity']=target;result['target_approach_offset_km']=aim_offset;result['source_candidate']=q['id'];result['reference']='https://science.nasa.gov/wp-content/uploads/2023/10/calypso-ariel-kbo-flyby.pdf'
            if best is None or metric<best[0]:
                best=(metric,result);atomic_json(out/'bridge_best.json',json.loads(json.dumps(result,default=lambda x:x.tolist() if isinstance(x,np.ndarray) else x.item())))
            print('CALYPSO',trial,'connected',result['feasible'],'gap m/s',metric*1000,'correction m/s',result['correction_kms']*1000,flush=True)
            if result['feasible']:
                if source_rows is not None:
                    rows,audit=sample_bridge(result,source_rows,parent,moon,system)
                    atomic_json(out/'bridge_audit.json',audit)
                    if not audit['passed']:raise ValueError('Independent flyby bridge replay failed')
                    from moon_targeting import write_states
                    write_states(out/'calypso_2035.xyzv',rows);write_states(out/'calypso_2035.csv',rows,True)
                break
        except (ValueError,RuntimeError) as exc:print('CALYPSO',trial,str(exc),flush=True)
    if best:print('BEST',best[0]*1000,'m/s; accepted',best[1]['feasible'],flush=True)

if __name__=='__main__':main()
