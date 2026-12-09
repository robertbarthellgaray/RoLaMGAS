"""Package only audited reconstructions as replayable records and app imports."""
from pathlib import Path
from datetime import datetime,timedelta
import json,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from ephemeris import JD0,EPOCH,DAY,atomic_json
from search_options import export_options
from mission_search import normalize
from study_resonant_transfers import physical_record

ROOT=Path(__file__).resolve().parents[1]
def iso(t):return (EPOCH+timedelta(days=t-JD0)).isoformat(timespec='microseconds')

def main():
    missions=[]
    for path in sorted((ROOT/'research/proposal_reconstructions').glob('*/candidate.json')):
        q=json.loads(path.read_text(encoding='utf-8'));audit=json.loads((path.parent/'audit.json').read_text());source=q['reference']
        if not audit.get('passed') or q['status']!='passes_configured_patched_conic_screen':continue
        c=dict(q['study_config']);dates=q['dates_jd_tdb']
        c.pop('event_windows_jd',None);c.pop('arrival_window_jd',None)
        c.update(event_windows=[[iso(t-.5/DAY),iso(t+.5/DAY)] for t in dates],launch_start=iso(dates[0]-.5/DAY),launch_end=iso(dates[0]+.5/DAY))
        c=normalize(c);record=physical_record(q,c);record=json.loads(json.dumps(record,default=lambda x:x.tolist() if isinstance(x,np.ndarray) else x.item()))
        original=source.get('reference_kind','').startswith('Original')
        name=source['name']+(' — JPL-checked' if original else ' — JPL reconstruction');document=export_options(c)['document'];document.update(trajectory=record,display_name=name,source_candidate_id=q['id'])
        atomic_json(path.parent/'import-trajectory.json',document)
        atomic_json(ROOT/'examples'/('reconstructed_'+source['id']+'.json'),dict(document['settings'],display_name=name+' ['+q['sequence']+']'))
        period={'Venus':224.701,'Mars':686.98,'Jupiter':4332.589,'Saturn':10759.22}.get(q['bodies'][1],60182.)
        missions.append(dict(id=q['id'],name=name,sequence=q['sequence'],bodies=q['bodies'],dsm_legs=sorted({v['leg_index'] for v in q.get('dsms',[])}),dates=[iso(t) for t in dates],planet_leg_days=np.diff(dates).tolist(),c3=q['launch_c3_km2_s2'],vinf=q['arrival_vinf_kms'],seed_eligible=True,seed_scope='matching_prefix',launch_repeat_days=1/abs(1/365.256363004-1/period),reference_kind='Original locally generated reference; newly evaluated for every query' if original else 'Numerically reconstructed proposal (not a flown mission); newly evaluated for every query',record=record,reference_events=q['events'],validation=audit,sources=source['sources'],source_proposal_id=source['id'],notes=source.get('reference_kind','')))
    atomic_json(ROOT/'departure_seeds/reconstructed_proposals.json',dict(schema_version=1,kind='Audited physical records; every reuse must pass current local screening',missions=missions))
    ep=ROOT/'departure_seeds/electric_missions.json';data=json.loads(ep.read_text(encoding='utf-8'));seed_path=ROOT/'research/freedom_2028/connected_seed.json'
    if seed_path.exists():
        seed=json.loads(seed_path.read_text(encoding='utf-8'));data['missions']=[m for m in data['missions'] if m['id']!=seed['id']]+[seed];atomic_json(ep,data)
    print('Packaged',len(missions),'audited chemical references (including original Saturn examples) and the connected Freedom-inspired electric seed.')

if __name__=='__main__':main()
