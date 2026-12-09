# Chemical GPU discovery — v0.3.1-test6

In Chemical mode, open **Local computation → Chemical search backend**.
Choose **Auto**, **NVIDIA GPU**, or **CPU**. This setting is saved in exported
search options as `chemical_backend` (`auto`, `gpu`, `cpu`). Older files use Auto.

The CUDA kernel evaluates complete Lambert chains in double precision,
including zero/multiple revolutions, low/high paths, prograde/retrograde
transfers and designed DSMs. Every trial checks launch C3 after the first
Lambert solution and prunes out-of-range chains before solving later legs.
Horizons Hermite spline interpolation is vectorized on the CPU; unpowered
flyby scoring is vectorized there too. Powered-flyby geometry uses the existing
CPU constructor, with its actual burn magnitude charged to the budget.

Auto uses CPU for small batches (fewer than 256 distinct trials per branch).
For larger batches, it compares measured GPU batch time including packing,
transfers and host scoring against CPU spot checks. Every GPU batch checks
CPU agreement on up to 32 trials, including invalid branches and C3 rejections.
A discrepancy or unavailable GPU triggers CPU fallback with an activity-log
explanation. No CUDA toolkit, CuPy or PyTorch installation is needed at runtime.
NVIDIA compute capability 6.0+ and a compatible CUDA driver are required.
AMD/Intel GPUs and Macs use CPU fallback in this preview.

GPU results rank discovery starts. All retained candidates are built and
validated independently by `dynamics.Model` on the CPU; the GPU does not mark
a candidate as passing. Local constrained refinement, departure-seed building,
and final cost polishing still use CPU. Frozen-prefix appended-flyby searches
also use CPU. More CPU workers run these independent jobs concurrently; the
GPU discovery batches can serve each worker. This is not a full GPU optimizer.

Progress distinguishes departure-seed preparation, batch discovery and CPU
refinement. Each branch checkpoint includes its actual backend, GPU model,
batch timing, CPU comparison count, C3 pruning count or fallback reason.

Offline checks and reproducible benchmark (from the source folder):

```
python -m unittest test_chemical_gpu -q
python tools/benchmark_chemical_gpu.py --cache cache --samples 10000
```

The benchmark uses cached JPL data, reports discovery-only throughput, and
checks every in-bounds GPU score against CPU results. It does not upload
trajectories. First-use CUDA context/module setup and Numba compilation cost
extra time; do not interpret warmed batch speedup as whole-search speedup.
The CUDA equations adapted from lamberthub retain GPLv3 licensing and attribution.
