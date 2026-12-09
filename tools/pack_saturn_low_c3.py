"""Independently audit and pack only the new low-C3 Saturn solutions."""
from pathlib import Path
import sys,json,hashlib
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from mission_search import normalize,routes_for,get_ephemerides
from dynamics import Model
from cost_refinement import feasibility_refine
from study_resonant_transfers import audit_coasts,physical_record
from ephemeris import atomic_json

def main():
    root=Path(__file__).resolve().parents[1];packed=[]
    for path in sorted((root/'research/saturn_2040_c3_polish').glob('saturn_*.json')):
        row=json.loads(path.read_text());q=row['candidate']
        if not row.get('passes_low_c3_limits'):continue
        c=normalize(dict(row['config'],max_c3=30.,max_venus_c3=30.));route=routes_for(c)[0];model=Model(route,c,get_ephemerides(c,[route]))
        q=model.evaluate(q['x'],q['branches'])
        if q['max_vinf_mismatch_mps']>.05:
            better=feasibility_refine(model,q['x'],q['branches'],maxiter=120)
            if better is not None and model.accepted(better):q=better
        if not model.accepted(q) or q['max_vinf_mismatch_mps']>.1:continue
        audit=audit_coasts(q)
        if not audit['passed']:continue
        code='saturn_low_'+row['source'].split('_')[1]+'_'+q['sequence']
        q.update(id=hashlib.sha256(json.dumps(physical_record(q,c),sort_keys=True).encode()).hexdigest()[:12],status='passes_configured_patched_conic_screen',study_config=c,
            reference=dict(id=code,name='Saturn '+('low-C3 ' if q['launch_c3_km2_s2']<20 else '')+q['sequence']+' '+q['launch_date'][:7],reference_kind='Original optimized 2040s Saturn trajectory; Sun-only Lambert arcs and flyby screens, not a finite-SOI export',sources=['JPL Horizons cached geometric vectors; local constrained optimization']))
        out=root/'research/proposal_reconstructions'/code;out.mkdir(exist_ok=True)
        atomic_json(out/'candidate.json',q);atomic_json(out/'audit.json',audit);packed.append(dict(id=q['id'],folder=code,c3=q['launch_c3_km2_s2'],years=q['duration_years'],dsm=q['total_dsm_kms'],audit=audit));print(json.dumps(packed[-1]),flush=True)
    atomic_json(root/'research/saturn_2040_c3_polish/packed.json',packed)
    from pack_reconstructed_proposals import main as pack
    pack()

if __name__=='__main__':main()
