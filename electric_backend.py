"""Validated CPU/GPU Jacobian batches for the electric shooting optimizer."""
import time
import numpy as np
from parallel_jacobian import ParallelJacobian


class BackendJacobian(ParallelJacobian):
    def __init__(self,fun,bounds,workers,relative_step=2e-5,backend='cpu',batch_fun=None,notice=None):
        super().__init__(fun,bounds,workers,relative_step)
        if backend not in ('cpu','gpu','auto'):raise ValueError('Electric backend must be CPU, GPU or Auto')
        self.requested=backend;self.batch_fun=batch_fun;self.notice=notice or (lambda **kw:None)
        self.gpu=None;self.selected='cpu' if backend=='cpu' else None
        self.info=dict(requested=backend,selected='pending' if self.selected is None else self.selected,cpu_workers=self.workers)

    def __exit__(self,*args):
        if self.gpu:self.gpu.close()
        super().__exit__(*args)

    def _cpu(self,points):return np.asarray(list(self.pool.map(self.fun,points)) if self.pool else [self.fun(p) for p in points])

    def _message(self,text):
        self.info['message']=text;self.notice(stage='backend check',message=text,backend=dict(self.info))

    def evaluate_batch(self,points):
        if self.selected=='cpu':return self._cpu(points)
        try:
            if self.gpu is None:
                self._message('Checking NVIDIA GPU and warming a double-precision trajectory batch…')
                from gpu_propagation import GPUPropagator
                self.gpu=GPUPropagator();self.info['device']=self.gpu.name
            if self.selected is None:
                # Warm both engines before measuring. Include preparation and transfers.
                self.batch_fun(points,self.gpu)
                started=time.perf_counter();reference=self._cpu(points);cpu_seconds=time.perf_counter()-started
                started=time.perf_counter();values=self.batch_fun(points,self.gpu)
                self._cpu([points[0],points[-1]])  # same ongoing CPU spot-check cost
                gpu_seconds=time.perf_counter()-started
                self._check(reference,values,points)
                self.info.update(cpu_batch_seconds=cpu_seconds,gpu_batch_seconds=gpu_seconds,checked_trials=len(points),cpu_gpu_agreement=True)
                self.selected='gpu' if self.requested=='gpu' or gpu_seconds<.9*cpu_seconds else 'cpu'
                self.info['selected']=self.selected
                self._message(f"{self.selected.upper()} selected · {self.gpu.name} · CPU {cpu_seconds:.3f}s / GPU {gpu_seconds:.3f}s per checked batch. Final acceptance uses adaptive CPU replay.")
                return values if self.selected=='gpu' else reference
            values=self.batch_fun(points,self.gpu)
            # Check current geometry as the solve moves, including one perturbation.
            indices=sorted(set([0,len(points)-1]));reference=self._cpu([points[i] for i in indices])
            if not np.allclose(reference,values[indices],rtol=2e-8,atol=2e-7):raise RuntimeError('GPU/CPU trajectory residuals diverged')
            return values
        except Exception as error:
            self.selected='cpu';self.info.update(selected='cpu',fallback_reason=str(error))
            self._message('GPU unavailable or failed its accuracy check; using CPU. '+str(error))
            return self._cpu(points)

    @staticmethod
    def _check(reference,values,points):
        if values.shape!=reference.shape or not np.isfinite(values).all() or not np.allclose(reference,values,rtol=2e-8,atol=2e-7):
            raise RuntimeError('GPU/CPU batch residual agreement failed')
        # A tiny common endpoint offset is harmless; derivative disagreement is not.
        for i in range(1,len(points)):
            delta=np.max(np.abs(points[i]-points[0]))
            if delta>0 and not np.allclose((reference[i]-reference[0])/delta,(values[i]-values[0])/delta,rtol=.003,atol=.003):
                raise RuntimeError('GPU/CPU finite-difference derivative agreement failed')

    def __call__(self,x):
        x=np.asarray(x,dtype=float);steps=self.relative_step*np.sign(np.where(x==0,1,x))*abs(x)
        fallback=np.sqrt(np.finfo(float).eps)*np.where(x>=0,1.,-1.)*np.maximum(1.,abs(x));steps=np.where((x+steps)==x,fallback,steps)
        lower=np.broadcast_to(self.lower,x.shape);upper=np.broadcast_to(self.upper,x.shape);points=[x.copy()];used=[]
        for i,h in enumerate(steps):
            if not lower[i]<=x[i]+h<=upper[i]:
                if lower[i]<=x[i]-h<=upper[i]:h=-h
                else:h=(upper[i]-x[i]) if upper[i]-x[i]>=x[i]-lower[i] else -(x[i]-lower[i])
            point=x.copy();point[i]+=h;h=point[i]-x[i]
            if h==0:raise ValueError('Finite difference parameter has no representable interval')
            points.append(point);used.append(h)
        values=self.evaluate_batch(points)
        return np.column_stack([(v-values[0])/h for v,h in zip(values[1:],used)])
