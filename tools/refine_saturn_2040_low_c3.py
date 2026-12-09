"""Bounded local Saturn diagnostic: polish connected 2040s routes, no uploads."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import bootstrap,json,time
import numpy as np
from mission_search import normalize,routes_for,get_ephemerides
from dynamics import Model
from community import record_variables
from cost_refinement import refine
from ephemeris import atomic_json

def main():
    root=Path(__file__).resolve().parents[1];output=root/'research/saturn_2040_c3_polish';output.mkdir(exist_ok=True)
    missions=[m for m in json.loads((root/'departure_seeds/reconstructed_proposals.json').read_text())['missions'] if 'saturn_204' in m.get('source_proposal_id','')]
    reports=[]
    for m in missions:
        for sequence,dsms in [('EVEES',[]),('EVdvEES',[1]),('EVEdvES',[2]),('EVEEdvS',[3])]:
            began=time.perf_counter()
            c=normalize(dict(target='Saturn',sequences=[sequence],launch_start='2040-01-01',launch_end='2046-01-01',min_c3=5,max_c3=60,max_venus_c3=None,max_years=13,max_arrival_vinf_kms=10,max_dsm_kms=1.5,max_single_dsm_kms=.7,cache=str(root/'cache'),route_overrides={sequence:dict(leg_days=[[60,650],[80,1300],[300,1500],[800,4200]],branch_options=[[b] for b in m['record']['branches']])}))
            route=routes_for(c)[0];model=Model(route,c,get_ephemerides(c,[route]));record=dict(m['record'],sequence=sequence,dsm_controls=[dict(leg_index=i,fraction=.5,departure_offset_kms=[0.,0.,0.]) for i in dsms])
            x,b=record_variables(record,model)
            fit=refine(model,x,b,'c3',maxiter=140)
            report=dict(source=m['source_proposal_id'],sequence=sequence,seconds=time.perf_counter()-began)
            if fit is not None:
                report.update(c3=fit['launch_c3_km2_s2'],years=fit['duration_years'],dsm=fit['total_dsm_kms'],vinf=fit['arrival_vinf_kms'],physical_pass=bool(model.accepted(fit)),optimizer=fit.get('cost_refinement'))
                # User's actual low-energy Venus cap must pass before packing.
                model.config['max_venus_c3']=30.
                report['passes_low_c3_limits']=bool(model.accepted(fit))
                atomic_json(output/(m['source_proposal_id']+'_'+sequence+'.json'),dict(report,candidate=fit,config=c))
            reports.append(report);atomic_json(output/'summary.json',reports);print(json.dumps(report),flush=True)

if __name__=='__main__':main()
