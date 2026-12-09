"""Replay the user's cached exact-date search with near-Earth revolution branches."""
from pathlib import Path
import json,sys
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ephemeris import Ephemerides,atomic_json
from mission_search import normalize,routes_for,coverage
from dynamics import Model
from cost_refinement import refine
from search_options import export_options,import_options
from community import public_record
from trajectory_transfer import checked_record,materialize

source=Path(r'C:\Users\stemg\AppData\Local\RoLaMGAS\runs\20261206_103542_a3d231\request.json')
request=json.loads(source.read_text());config=normalize(request);route=routes_for(config)[0]
start,end=coverage(config,[route]);ep=Ephemerides(config['cache'],route['bodies'],start,end,config['max_ephemeris_step_days'])
model=Model(route,config,ep);output=Path(__file__).resolve().parents[1]/'research/tianwen2_fixed_search';output.mkdir(parents=True,exist_ok=True)
print('Branch options:',route['branch_options'],flush=True)
rows=[]
for branch in route['branch_options'][0]:
    x=np.full(model.dimension,.5)
    try:
        q=model.evaluate(x,[branch]);accepted=bool(model.accepted(q))
        print(json.dumps(dict(branch=branch,c3=q['launch_c3_km2_s2'],dsm=q['total_dsm_kms'],vinf=q['arrival_vinf_kms'],accepted=accepted)),flush=True)
        if accepted:
            rows.append(q)
            improved=refine(model,x,[branch],objective='c3',maxiter=100)
            if improved is not None and model.accepted(improved):rows.append(improved)
    except (ValueError,RuntimeError,AssertionError) as error:print(str(error)[:160],flush=True)
assert rows,'No verified candidate'
rows.sort(key=lambda q:q['launch_c3_km2_s2'])
for index,q in enumerate(rows):
    doc=export_options(request)['document'];record=public_record(q,config,route);assert record
    q['id']=record['id'][:12]
    atomic_json(output/f'candidate_{index+1}.json',q)
    doc.update(trajectory=record,display_name='Tianwen-2 dates · Kamoʻoalewa · Lambert + DSM concept',source_candidate_id=q['id'])
    doc=json.loads(json.dumps(doc));record=doc['trajectory']
    imported=import_options(doc);checked_record(doc['trajectory'])
    replay=materialize(record,config,route,ep)
    assert abs(replay['launch_c3_km2_s2']-q['launch_c3_km2_s2'])<1e-6
    atomic_json(output/f'Tianwen2_dates_candidate_{index+1}_import.json',doc)
    print(json.dumps(dict(file=f'Tianwen2_dates_candidate_{index+1}_import.json',c3=q['launch_c3_km2_s2'],dsm_mps=q['total_dsm_kms']*1000,arrival_vinf=q['arrival_vinf_kms'],dates=q['dates_jd_tdb'])),flush=True)
