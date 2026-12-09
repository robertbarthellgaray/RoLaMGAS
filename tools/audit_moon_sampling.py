"""Compare coarser Hermite samples with existing finer JPL cache, no downloads."""
from pathlib import Path
import argparse,json,math,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from scipy.interpolate import CubicHermiteSpline
from system_ops_ephemerides import orbit_sampling_step
from ephemeris import Ephemerides,BODIES,DAY,JD0,cache_stem
from horizons_targets import register_target

def main():
    p=argparse.ArgumentParser();p.add_argument('--cache',type=Path,required=True);p.add_argument('--output',type=Path,default=Path('.build/moon_sampling_audit.json'));args=p.parse_args();rows=[]
    for parent,body,identifier in [('Mars','Phobos','401'),('Mars','Deimos','402'),('Uranus','Titania','703'),('Uranus','Miranda','705'),('Neptune','Triton','801'),('Jupiter','Callisto','504')]:
        register_target(dict(name=body,id=identifier,command=identifier,kind='natural_satellite',parent_body=parent))
        folder=args.cache/'system_relative'/str(BODIES[parent][0]);files=list(folder.glob(cache_stem(body)+'_*.json'))
        if not files:continue
        metas=[json.loads(p.read_text()) for p in files];meta=max(metas,key=lambda m:m['end_jd']-m['start_jd']);start=meta['start_jd'];end=min(meta['end_jd'],start+120)
        ep=Ephemerides(folder,[body],start,end,2.,center_id=BODIES[parent][0]);raw=ep.splines[body]
        step=max(1,math.floor(orbit_sampling_step(ep.state(body,start),BODIES[parent][1])*1440))/1440
        a=max(raw.x[0],(start-JD0)*DAY);b=min(raw.x[-1],(end-JD0)*DAY)
        times=np.unique(np.r_[np.arange(a,b,step*DAY),b]);coarse=CubicHermiteSpline(times,raw(times),raw(times,1),extrapolate=False)
        check=np.linspace(a,b,20001);errors=np.linalg.norm(coarse(check)-raw(check),axis=1)
        row=dict(moon=body,days=(b-a)/DAY,sample_minutes=step*1440,reference_max_step_minutes=float(np.max(np.diff(raw.x))/60),max_position_error_km=float(errors.max()),points=len(times));rows.append(row);print(json.dumps(row),flush=True)
        if row['reference_max_step_minutes']<row['sample_minutes'] and errors.max()>5:raise ValueError(body+' exceeds the 5 km planning interpolation budget')
    if not rows:raise ValueError('No matching cached JPL moon data')
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(rows,indent=2))

if __name__=='__main__':main()
