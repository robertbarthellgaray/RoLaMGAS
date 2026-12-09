"""Optional NVIDIA FP64 propagation through the CUDA driver, loaded lazily.

The packaged PTX needs a compatible NVIDIA driver, not Python/CuPy/a toolkit.
No CPU optimizer or adaptive acceptance check is replaced by this backend.
"""
import ctypes as C
from pathlib import Path
import os
import sys
import threading
import time
import numpy as np


def compile_kernel(source, destination):
    """Build-time only: NVRTC is not required on the preview user's computer."""
    import importlib.util
    spec=importlib.util.find_spec('nvidia.cuda_nvrtc')
    if spec is None:raise RuntimeError('Install nvidia-cuda-nvrtc-cu12 to compile the GPU kernel')
    folder=Path(next(iter(spec.submodule_search_locations)))/'bin'
    handles=[os.add_dll_directory(str(folder))] if os.name=='nt' else []
    builtins=C.CDLL(str(next(folder.glob('nvrtc-builtins64_*.dll'))))
    compiler=C.CDLL(str(next(p for p in folder.glob('nvrtc64_*.dll') if '.alt.' not in p.name)))
    def call(name,*args):
        code=getattr(compiler,name)(*args)
        if code:raise RuntimeError(f'{name} failed ({code})')
    code=Path(source).read_bytes()
    chemical=Path(source).with_name('chemical_kernel.cu')
    if chemical.is_file():code+=b'\n'+chemical.read_bytes()
    program=C.c_void_p();call('nvrtcCreateProgram',C.byref(program),code,b'gpu_kernel.cu',0,None,None)
    try:
        opts=(C.c_char_p*3)(b'--gpu-architecture=compute_60',b'--std=c++11',b'--fmad=false')
        code=compiler.nvrtcCompileProgram(program,len(opts),opts)
        if code:
            size=C.c_size_t();call('nvrtcGetProgramLogSize',program,C.byref(size));log=C.create_string_buffer(size.value)
            call('nvrtcGetProgramLog',program,log);raise RuntimeError(log.value.decode('utf-8','replace'))
        size=C.c_size_t();call('nvrtcGetPTXSize',program,C.byref(size));ptx=C.create_string_buffer(size.value)
        call('nvrtcGetPTX',program,ptx);Path(destination).write_bytes(ptx.raw)
    finally:compiler.nvrtcDestroyProgram(C.byref(program))


class GPUPropagator:
    def __init__(self, kernel_path=None):
        self.lock=threading.RLock();self.closed=False;self.module=C.c_void_p();self.context=C.c_void_p()
        try:self.driver=C.WinDLL('nvcuda.dll') if os.name=='nt' else C.CDLL('libcuda.so.1')
        except OSError as error:raise RuntimeError('NVIDIA CUDA driver unavailable; select CPU or Auto') from error
        self._call('cuInit',C.c_uint(0));count=C.c_int();self._call('cuDeviceGetCount',C.byref(count))
        if count.value<1:raise RuntimeError('No CUDA-capable NVIDIA GPU found')
        # Prefer FP64 throughput (SM count * cores/SM ratio) when multiple GPUs exist.
        choices=[]
        for i in range(count.value):
            sm=C.c_int();ratio=C.c_int();major=C.c_int();minor=C.c_int()
            self._call('cuDeviceGetAttribute',C.byref(sm),C.c_int(16),C.c_int(i))
            self._call('cuDeviceGetAttribute',C.byref(ratio),C.c_int(87),C.c_int(i))
            self._call('cuDeviceComputeCapability',C.byref(major),C.byref(minor),C.c_int(i))
            if major.value>=6:choices.append((sm.value/max(1,ratio.value),i))
        if not choices:raise RuntimeError('Experimental GPU solver requires NVIDIA compute capability 6.0 or newer')
        self.device=max(choices)[1];name=C.create_string_buffer(256)
        self._call('cuDeviceGetName',name,C.c_int(256),C.c_int(self.device));self.name=name.value.decode('utf-8','replace')
        self._call('cuDevicePrimaryCtxRetain',C.byref(self.context),C.c_int(self.device))
        try:
            self._call('cuCtxSetCurrent',self.context)
            path=Path(kernel_path) if kernel_path else Path(__file__).with_name('gpu_kernel.ptx')
            if not path.is_file() and hasattr(sys,'_MEIPASS'):path=Path(sys._MEIPASS)/'gpu_kernel.ptx'
            if not path.is_file():raise RuntimeError('GPU kernel is missing from this build; select CPU')
            self.ptx=C.create_string_buffer(path.read_bytes())
            self._call('cuModuleLoadData',C.byref(self.module),self.ptx)
            self.function=C.c_void_p();self._call('cuModuleGetFunction',C.byref(self.function),self.module,b'propagate_trials')
        except Exception:
            self.close();raise

    def _call(self,name,*args):
        code=getattr(self.driver,name)(*args)
        if code:
            label=C.c_char_p();self.driver.cuGetErrorName(C.c_int(code),C.byref(label))
            detail=label.value.decode() if label.value else str(code)
            raise RuntimeError(f'GPU {name}: {detail}. Use CPU/Auto or update the NVIDIA driver.')

    def close(self):
        if self.closed:return
        self.closed=True
        if self.context.value:
            self.driver.cuCtxSetCurrent(self.context)
            if self.module.value:self.driver.cuModuleUnload(self.module)
            self.driver.cuDevicePrimaryCtxRelease_v2(C.c_int(self.device))

    def __enter__(self):return self
    def __exit__(self,*args):self.close()

    def propagate(self,jobs,vehicle,step_days,mu):
        """jobs[trial][leg]: state km/km-s, edges days, controls, array age days."""
        began=time.perf_counter()
        if not jobs:raise ValueError('GPU batch is empty')
        trials=len(jobs);legs=len(jobs[0]);width=max(len(a['controls']) for job in jobs for a in job)
        if legs<1 or width<1 or any(len(j)!=legs for j in jobs):raise ValueError('GPU batch leg counts must match')
        if not np.isfinite(step_days) or step_days<=0:raise ValueError('Invalid GPU integrator step')
        # Avoid long, uninterruptible kernels on a GPU also driving the display.
        steps=max(sum(np.sum(np.ceil(np.diff(a['edges_days'])/step_days)[np.linalg.norm(a['controls'],axis=1)>1e-14]) for a in job) for job in jobs)
        if steps>50000:raise RuntimeError('This trial is too long for the experimental GPU display-timeout guard; using CPU. Increase integrator step or shorten thrust intervals.')
        if trials*legs*(width*4+32)*8>512*1024**2:raise RuntimeError('GPU batch exceeds the 512 MB safety limit; using CPU')
        starts=np.empty((trials,legs,6));edges=np.zeros((trials,legs,width+1));controls=np.zeros((trials,legs,width,3))
        counts=np.empty((trials,legs),dtype=np.int32);ages=np.empty((trials,legs))
        for i,job in enumerate(jobs):
            for j,a in enumerate(job):
                u=np.asarray(a['controls'],dtype=float);e=np.asarray(a['edges_days'],dtype=float);n=len(u)
                if u.shape!=(n,3) or e.shape!=(n+1,) or not np.all(np.diff(e)>0):raise ValueError('Invalid GPU control history')
                starts[i,j]=a['state'];edges[i,j,:n+1]=e;controls[i,j,:n]=u;counts[i,j]=n;ages[i,j]=a['age_days']
        p=np.ascontiguousarray(vehicle,dtype=np.float64)
        if p.shape!=(16,) or not step_days>0:raise ValueError('Invalid GPU vehicle or integrator step')
        if not all(np.isfinite(a).all() for a in [starts,edges,controls,ages,p]):raise ValueError('Nonfinite GPU batch')
        ends=np.empty((trials,legs,8));minima=np.empty((trials,legs));status=np.zeros(trials,dtype=np.int32)
        arrays=[starts,edges,controls,counts,ages,p,ends,minima,status];pointers=[]
        packed=time.perf_counter()
        with self.lock:
            self._call('cuCtxSetCurrent',self.context)
            try:
                for a in arrays:
                    pointer=C.c_uint64();self._call('cuMemAlloc_v2',C.byref(pointer),C.c_size_t(a.nbytes));pointers.append(pointer)
                    self._call('cuMemcpyHtoD_v2',pointer,C.c_void_p(a.ctypes.data),C.c_size_t(a.nbytes))
                args=[*pointers[:6],C.c_int(trials),C.c_int(legs),C.c_int(width),C.c_double(step_days),C.c_double(mu),*pointers[6:]]
                argv=(C.c_void_p*len(args))(*(C.cast(C.byref(a),C.c_void_p) for a in args))
                # Small Jacobian batches need independent blocks distributed over
                # the GPU's SMs; a 32-thread block would occupy only two SMs for
                # a typical 53-trial search. Large batches can fill full warps.
                block=1 if trials<256 else 32
                uploaded=time.perf_counter()
                self._call('cuLaunchKernel',self.function,C.c_uint((trials+block-1)//block),C.c_uint(1),C.c_uint(1),C.c_uint(block),C.c_uint(1),C.c_uint(1),C.c_uint(0),C.c_void_p(),argv,C.c_void_p())
                self._call('cuCtxSynchronize')
                computed=time.perf_counter()
                for a,ptr in zip(arrays[6:],pointers[6:]):self._call('cuMemcpyDtoH_v2',C.c_void_p(a.ctypes.data),ptr,C.c_size_t(a.nbytes))
            finally:
                for pointer in pointers:self.driver.cuMemFree_v2(pointer)
        if status.any() or not np.isfinite(ends).all() or not np.isfinite(minima).all():raise RuntimeError('GPU propagation failed; CPU replay required')
        self.last_timings=dict(packing_seconds=packed-began,upload_seconds=uploaded-packed,kernel_seconds=computed-uploaded,total_seconds=time.perf_counter()-began)
        return ends,minima
