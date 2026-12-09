"""Offline chemical discovery benchmark using cached JPL vectors; no uploads."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import bootstrap
import argparse,json,time
import numpy as np
from dynamics import Model
from mission_search import normalize,routes_for,get_ephemerides
from chemical_gpu import ChemicalGPU,evaluate_batch,screening


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--samples',type=int,default=10000);parser.add_argument('--cache',default='cache');parser.add_argument('--output',default='.build/chemical_gpu_benchmark.json');args=parser.parse_args()
    rows=[]
    with ChemicalGPU() as gpu:
        for sequence in ('EVEEJ','EdvEJ'):
            c=normalize(dict(target='Jupiter',sequences=[sequence],launch_start='2030-01-01',launch_end='2045-01-01',max_c3=100,max_venus_c3=None,max_years=30,cache=str(Path(args.cache).resolve()),chemical_backend='gpu'))
            route=routes_for(c)[0];ep=get_ephemerides(c,[route]);model=Model(route,c,ep);rng=np.random.default_rng(502)
            samples=rng.uniform(.001,.999,(args.samples,model.dimension))
            for j in range(len(model.dsm_legs)):samples[:,model.n+4*j+1:model.n+4*j+4]=rng.uniform(.48,.52,(len(samples),3))
            branches=[[0,True]]*(model.n-1)
            # Warm both implementations. Do not include CUDA initialization or Numba JIT in steady-state throughput.
            evaluate_batch(gpu,model,samples[:16],branches)
            for x in samples[:16]:model.residual(x,branches)
            began=time.perf_counter();_,warm_report=screening(model,samples[:32],branches);setup_seconds=time.perf_counter()-began
            def cpu():
                valid=[];scores=[]
                for i,x in enumerate(samples):
                    try:energy=model.launch_c3(x,branches)
                    except (ValueError,RuntimeError,AssertionError,ArithmeticError):continue
                    if not model.c3_in_bounds(energy):continue
                    residual=model.residual(x,branches)
                    if np.max(np.abs(residual))<1e5:valid.append(i);scores.append(float(residual@residual))
                return np.array(valid,dtype=int),np.array(scores)
            began=time.perf_counter();indices,scores=cpu();cpu_seconds=time.perf_counter()-began
            result=evaluate_batch(gpu,model,samples,branches);gpu_seconds=result['seconds']
            gpu_indices=np.flatnonzero(result['status']==0)
            if not np.array_equal(indices,gpu_indices):raise RuntimeError('GPU/CPU valid-trial disagreement')
            gpu_scores=np.einsum('ij,ij->i',result['residuals'][indices],result['residuals'][indices])
            if not np.allclose(scores,gpu_scores,rtol=3e-7,atol=3e-7):raise RuntimeError('GPU/CPU score disagreement')
            # Also exercise the production checks and explicit backend selection.
            began=time.perf_counter();selected,report=screening(model,samples,branches);checked_seconds=time.perf_counter()-began
            if selected is None:raise RuntimeError(report)
            row=dict(sequence=sequence,trials=len(samples),in_bounds_valid=len(indices),production_backend_warmup_seconds=setup_seconds,cpu_seconds=cpu_seconds,gpu_seconds=gpu_seconds,gpu_with_cpu_checks_seconds=checked_seconds,speedup=cpu_seconds/gpu_seconds,checked_speedup=cpu_seconds/checked_seconds,max_score_error=float(np.max(np.abs(scores-gpu_scores))) if len(scores) else 0.,backend=report)
            rows.append(row);print(json.dumps(row),flush=True)
        output=Path(args.output);output.parent.mkdir(parents=True,exist_ok=True);output.write_text(json.dumps(dict(device=gpu.name,scope='Warmed discovery only; includes JPL spline packing, CUDA transfers and host scoring. Local CPU refinement is not included.',rows=rows),indent=2),encoding='utf-8')

if __name__=='__main__':main()
