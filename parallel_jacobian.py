"""Bounded CPU parallelism for independent finite-difference trajectories.

Works with the packaged SciPy 1.15; no multiprocessing or nested BLAS pools.
The numerical propagator releases Python's GIL while computing each orbit.
"""
from concurrent.futures import ThreadPoolExecutor
import os
import numpy as np


class ParallelJacobian:
    def __init__(self,fun,bounds,workers,relative_step=2e-5):
        self.fun=fun;self.lower,self.upper=(np.asarray(a,dtype=float) for a in bounds)
        self.workers=max(1,min(int(workers),os.cpu_count() or 1,16));self.relative_step=relative_step;self.pool=None

    def __enter__(self):
        self.pool=ThreadPoolExecutor(max_workers=self.workers,thread_name_prefix='electric-derivative')
        return self

    def __exit__(self,*args):
        if self.pool:self.pool.shutdown(wait=True,cancel_futures=True)

    def __call__(self,x):
        x=np.asarray(x,dtype=float);base=np.asarray(self.fun(x));steps=self.relative_step*np.sign(np.where(x==0,1,x))*abs(x)
        fallback=np.sqrt(np.finfo(float).eps)*np.where(x>=0,1.,-1.)*np.maximum(1.,abs(x))
        steps=np.where((x+steps)==x,fallback,steps)
        lower=np.broadcast_to(self.lower,x.shape);upper=np.broadcast_to(self.upper,x.shape)
        probes=[];used=[]
        for i,h in enumerate(steps):
            if not lower[i]<=x[i]+h<=upper[i]:
                if lower[i]<=x[i]-h<=upper[i]:h=-h
                else:h=(upper[i]-x[i]) if upper[i]-x[i]>=x[i]-lower[i] else -(x[i]-lower[i])
            point=x.copy();point[i]+=h;h=point[i]-x[i]
            if h==0:raise ValueError('Finite difference parameter has no representable interval')
            probes.append(point);used.append(h)
        values=self.pool.map(self.fun,probes) if self.pool else map(self.fun,probes)
        return np.column_stack([(np.asarray(value)-base)/h for value,h in zip(values,used)])
