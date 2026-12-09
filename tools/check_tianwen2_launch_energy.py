"""Small JPL-based Lambert diagnostic, not an operational mission reconstruction."""
from pathlib import Path
import concurrent.futures,csv,json,sys,urllib.parse
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from network import request_json
from ephemeris import jd,DAY,MU_SUN
from dynamics import lambert,supported_launch_energy

root=Path(__file__).resolve().parents[1]/'research/tianwen2_low_c3';root.mkdir(parents=True,exist_ok=True)
departure=jd('2025-05-28T17:31:00')+69.184/DAY
arrival=jd('2026-07-04T00:00:00')+69.184/DAY

def get(command,epoch):
    name=command.rstrip(';');file=root/('horizons_'+name+'.txt')
    if file.exists():text=file.read_text(encoding='utf-8')
    else:
        params=dict(COMMAND=command,EPHEM_TYPE='VECTORS',CENTER='500@10',START_TIME=f'JD{epoch:.10f}',STOP_TIME=f'JD{epoch+.1:.10f}',
            STEP_SIZE='1 h',OUT_UNITS='KM-S',REF_PLANE='ECLIPTIC',REF_SYSTEM='ICRF',VEC_CORR='NONE',VEC_TABLE='2',CSV_FORMAT='YES',TIME_TYPE='TDB')
        url='https://ssd.jpl.nasa.gov/api/horizons.api?'+urllib.parse.urlencode({'format':'json',**{k:"'"+v+"'" for k,v in params.items()}})
        response=request_json(url,timeout=45);text=response.get('result','')
        if response.get('error') or '$$SOE' not in text:raise ValueError(response.get('error',text[:500]))
        file.write_text(text,encoding='utf-8')
    line=next(s for s in text.split('$$SOE',1)[1].split('$$EOE',1)[0].splitlines() if s.strip())
    row=next(csv.reader([line]));assert abs(float(row[0])-epoch)<1e-7
    return np.array(list(map(float,row[2:8])))

with concurrent.futures.ThreadPoolExecutor(2) as pool:
    earth_future=pool.submit(get,'399',departure);target_future=pool.submit(get,'469219;',arrival)
    earth=earth_future.result();target=target_future.result()
results=[]
for revs in (0,1):
    for low in (True,False):
        try:
            va,vb=lambert(earth[:3],target[:3],arrival-departure,[revs,low])
            energy=float((va-earth[3:])@(va-earth[3:]))
            results.append(dict(revolutions=revs,low_path=low,launch_c3_km2_s2=energy,arrival_vinf_kms=float(np.linalg.norm(vb-target[3:])),supported=supported_launch_energy(energy)))
        except (ValueError,RuntimeError):pass
output=dict(note='Earth to Kamo\u02bboalewa, two-body Lambert diagnostic only. July 4 arrival time assumed 00:00 UTC; actual DSM and rendezvous maneuvers are not reproduced.',departure_jd_tdb=departure,arrival_jd_tdb=arrival,branches=results)
(root/'lambert_diagnostic.json').write_text(json.dumps(output,indent=2),encoding='utf-8')
print(json.dumps(output,indent=2))
