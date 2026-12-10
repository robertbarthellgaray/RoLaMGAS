"""Add independently replayed lunar candidates to the static website archive."""
import argparse,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from ephemeris import atomic_json,Ephemerides,AU
from lunar_transfer import record
from lunar_search import card_data
from live_gallery import thumbnail


def build(run,docs,cache):
    run=Path(run);docs=Path(docs);index=json.loads((docs/'data/index.json').read_text(encoding='utf-8'));added=[]
    data=json.loads((run/'results.json').read_text(encoding='utf-8'))
    for q in data['candidates']:
        if not q.get('lunar_departure'):continue
        try:portable=record(q)
        except ValueError:continue  # Legacy incorrectly interpreted MoE routes are excluded.
        ep=Ephemerides(cache,list(dict.fromkeys(b for b in q['bodies'] if b!='Moon')),q['dates_jd_tdb'][0]-2,q['dates_jd_tdb'][-1]+2,1.)
        card=card_data(q,ep);r=q['lunar_departure'];rows=np.asarray(q['lunar_departure_preview']);paired=r.get('model_kind')=='lunar_earth_pair'
        if paired:
            bounds=[]
            for i,arc in enumerate(r['arcs']):
                bounds += [(a['start_jd'],a['end_jd']) for a in arc.get('pieces',[arc])]
                if i==0:
                    finite_index=len(bounds);bounds.append((rows[0,0],rows[-1,0]))
        else:bounds=[(rows[0,0],rows[-1,0])]+[(p['start_jd'],p['end_jd']) for a in r['arcs'][1:] for p in a.get('pieces',[a])]
        summary=dict(id=q['id'],title=q.get('display_name') or q['sequence']+' · lunar assist',target=q['bodies'][-1],sequence=q['sequence'],bodies=q['bodies'],
            model='Finite lunar patched-conic study',thumbnail='images/'+q['id']+'.png',spotlight=False,lunar_route=True,start=q['dates_jd_tdb'][0],end=q['dates_jd_tdb'][-1],
            launch_date=q['launch_date'][:10],arrival_date=q['arrival_date'][:10],years=q['duration_years'],c3=q['launch_c3_km2_s2'],vinf=q['arrival_vinf_kms'],burns_mps=q['total_dsm_kms']*1000)
        paths=[dict(start=a,end=b,points=points) for (a,b),points in zip(bounds,card['paths'])]
        if len(bounds)!=len(card['paths']):raise ValueError('Preview path timings do not match the solar DSM pieces')
        paths[finite_index if paired else 0]['times']=rows[:,0].tolist()
        case=dict(summary,events=[dict(body=e['body'],jd=e['julian_date_tdb'],date=e['date'],kind='Departure' if i==0 else 'Arrival' if i==len(q['events'])-1 else 'Flyby',position_au=(np.asarray(e['planet_state_km_kms'])[:3]/AU).tolist()) for i,e in enumerate(q['events'])],
            flybys=[dict(body=f['body'],jd=f['julian_date_tdb'],date=f['date'],vinf_in_kms=f['vinf_in_kms'],vinf_out_kms=f['vinf_out_kms'],mismatch_mps=f['speed_mismatch_mps'],turn_deg=f['turn_angle_deg'],altitude_km=f['conservative_equal_speed_altitude_km'],altitude_floor_km=f['minimum_altitude_km'],powered_mps=0) for f in q['flybys']],
            burns=[dict(kind='DSM',body='',jd=b['julian_date_tdb'],date=b['date'],magnitude_mps=b['magnitude_kms']*1000,position_au=(np.asarray(b['position_km'])/AU).tolist()) for b in q.get('dsms',[])],paths=paths,planet_paths=card['planet_paths'],desktop_record=portable,
            note='Finite Earth/Moon section passed independent two-body replay. Later planetary encounters are asymptotic screens. Use the 0.3.2 preview to import the exact controls and construct finite-radius exports; additional patch corrections are reported separately. This early lunar departure is not a JUICE-style later Moon–Earth return.' if not paired else q['lunar_note'],
            provenance=dict(source='RoLaMGAS finite lunar solver',coordinates='Sun-centered Ecliptic J2000',time_scale='TDB',plot_units='AU',candidate_id=q['id']))
        atomic_json(docs/'data/cases'/(q['id']+'.json'),case)
        thumbnail(card,docs/'images'/(q['id']+'.png'))
        index['cases']=[s for s in index['cases'] if s['id']!=q['id']]+[summary];added.append(q['id'])
    atomic_json(docs/'data/index.json',index)
    return added


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('run',type=Path);p.add_argument('--docs',type=Path,default=Path('docs'));p.add_argument('--cache',type=Path,default=Path('cache'));a=p.parse_args()
    print(json.dumps(dict(added=build(a.run,a.docs,a.cache))))
