"""Offline comparison against the installed T-OWS JPL moon and spacecraft files."""
from pathlib import Path
import json,sys
import numpy as np
from scipy.interpolate import CubicHermiteSpline
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ephemeris import BODIES,DAY
from system_ops import usable_moons
from celestia_kepler_patch import create_patch,patch_state

def audit(output):
    addon=Path(r'C:\Program Files\Celestia\extras\T-OWS')
    metadata=json.loads((addon/'reports/planet_moon_patches.json').read_text())
    moon=next(p for p in metadata['patches'] if p['body']=='Triton')
    tour=json.loads((addon/'reports/report.json').read_text())
    encounters=[e for e in tour['encounters'] if e['body']=='Triton']
    tables=[]
    for chunk in moon['playback_chunks']:
        a=np.loadtxt(addon/chunk['source']);anchor=a[0,0]
        curve=CubicHermiteSpline((a[:,0]-anchor)*DAY,a[:,1:4],a[:,4:],extrapolate=False)
        tables.append((chunk['start_jd_tdb'],chunk['end_jd_tdb'],anchor,curve))
    def moon_state(t):
        start,end,anchor,curve=next(p for p in tables if p[0]<=t<=p[1])
        seconds=(t-anchor)*DAY
        return np.r_[curve(seconds),curve(seconds,1)]
    gm=next(m['gm'] for m in usable_moons('Neptune') if m['name']=='Triton')
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    result=create_patch(output,'Triton',moon['original_properties'],[e['julian_date_tdb'] for e in encounters],moon_state,
        BODIES['Neptune'][1]+gm,moon['ephemeris_sources'],center='Sol/Neptune',one_period=True)
    craft=[]
    for file in sorted((addon/'data').glob('tour_*.xyzv')):
        a=np.loadtxt(file);craft.append((a[0,0],a[-1,0],a))
    altitudes=[]
    for event in encounters:
        t=event['julian_date_tdb'];a=next(a for start,end,a in craft if start<=t<=end)
        curve=CubicHermiteSpline((a[:,0]-t)*DAY,a[:,1:4],a[:,4:],extrapolate=False)
        altitude=float(np.linalg.norm(curve(0)-patch_state(result,output,t)[:3])-1352.6)
        assert abs(altitude-25)<1e-6
        altitudes.append(altitude)
    old_size=sum((addon/p['source']).stat().st_size for p in moon['playback_chunks'])
    new_size=(output/result['files'][0]).stat().st_size
    summary=dict(encounters_verified=len(altitudes),minimum_altitude_km=min(altitudes),maximum_altitude_km=max(altitudes),
        original_moon_xyzv_bytes=old_size,new_keplerian_catalog_bytes=new_size,
        reduction_percent=100*(1-new_size/old_size),maximum_checked_drift_km=max(w['maximum_checked_drift_km'] for w in result['windows']),
        spacecraft_changed=False,installed_addons_changed=False)
    (output/'audit.json').write_text(json.dumps(dict(summary=summary,patch=result),indent=2),encoding='utf-8')
    print(json.dumps(summary,indent=2))

if __name__=='__main__':audit(sys.argv[1])
