"""Optional FP64 GPU Lambert discovery; final candidates always replay on CPU.

CUDA batches complete chemical chains (multi-revolution, retrograde and DSMs).
JPL spline interpolation and scoring run on the host. Powered flyby geometry
also remains on the host. Frozen-prefix extension searches use the CPU path.
"""
import ctypes as C
import time
import numpy as np
from ephemeris import BODIES, DAY, JD0, MU_SUN
from gpu_propagation import GPUPropagator


class ChemicalGPU(GPUPropagator):
    def __init__(self):
        super().__init__()
        try:
            self.chemical_function=C.c_void_p()
            self._call('cuModuleGetFunction',C.byref(self.chemical_function),self.module,b'chemical_trials')
        except Exception:
            self.close();raise

    def solve(self,states,dates,branches,controls,minimum,maximum):
        arrays=[np.ascontiguousarray(states,dtype=np.float64),np.ascontiguousarray(dates,dtype=np.float64),
                np.ascontiguousarray(branches,dtype=np.int32),np.ascontiguousarray(controls,dtype=np.float64)]
        trials,n=arrays[0].shape[:2]
        if not trials or n<2 or n>64:raise ValueError('GPU chemical batch needs 1–64 encounters and at least one trial')
        if arrays[0].shape!=(trials,n,6) or arrays[1].shape!=(trials,n) or arrays[2].shape!=(n-1,3) or arrays[3].shape!=(trials,n-1,4):raise ValueError('Invalid chemical GPU batch shape')
        if not all(np.isfinite(a).all() for a in arrays):raise ValueError('Nonfinite chemical GPU input')
        outputs=[np.zeros((trials,n-1,6)),np.zeros((trials,n-1)),np.zeros(trials),np.zeros(trials,dtype=np.int32)]
        if sum(a.nbytes for a in arrays+outputs)>256*1024**2:raise ValueError('Chemical GPU batch exceeds 256 MB')
        pointers=[]
        with self.lock:
            self._call('cuCtxSetCurrent',self.context)
            try:
                for a in arrays+outputs:
                    p=C.c_uint64();self._call('cuMemAlloc_v2',C.byref(p),C.c_size_t(a.nbytes));pointers.append(p)
                    self._call('cuMemcpyHtoD_v2',p,C.c_void_p(a.ctypes.data),C.c_size_t(a.nbytes))
                args=[*pointers[:4],C.c_int(trials),C.c_int(n),C.c_double(MU_SUN),C.c_double(minimum),C.c_double(maximum),*pointers[4:]]
                argv=(C.c_void_p*len(args))(*(C.cast(C.byref(a),C.c_void_p) for a in args))
                self._call('cuLaunchKernel',self.chemical_function,C.c_uint((trials+31)//32),C.c_uint(1),C.c_uint(1),C.c_uint(32),C.c_uint(1),C.c_uint(1),C.c_uint(0),C.c_void_p(),argv,C.c_void_p())
                self._call('cuCtxSynchronize')
                for a,p in zip(outputs,pointers[4:]):self._call('cuMemcpyDtoH_v2',C.c_void_p(a.ctypes.data),p,C.c_size_t(a.nbytes))
            finally:
                for p in pointers:self.driver.cuMemFree_v2(p)
        return outputs


def pack(model,samples):
    """Use the same Hermite position/velocity tables, without per-trial calls."""
    x=np.asarray(samples,dtype=float);dates=np.array([model.dates(row) for row in x])
    states=np.zeros((len(x),model.n,6));valid=np.all(np.diff(dates,axis=1)>1e-6,axis=1)
    for i,body in enumerate(model.bodies):
        if hasattr(model.ep,'splines'):
            spline=model.ep.splines[body];t=(dates[:,i]-JD0)*DAY
            valid&=(t>=spline.x[0]-.001)&(t<=spline.x[-1]+.001)
            t=np.clip(t,spline.x[0],spline.x[-1])
            states[:,i,:3]=spline(t);states[:,i,3:]=spline(t,1)
        else:
            for j,date in enumerate(dates[:,i]):
                try:states[j,i]=model.ep.state(body,date)
                except ValueError:valid[j]=False
    controls=np.zeros((len(x),model.n-1,4))
    for j,leg in enumerate(model.dsm_legs):
        k=model.n+4*j;controls[:,leg,0]=.1+.8*x[:,k]
        controls[:,leg,1:]=(x[:,k+1:k+4]*2-1)*model.config['dsm_velocity_box_kms']
    return states,dates,controls,valid


def evaluate_batch(gpu,model,samples,branches):
    began=time.perf_counter();states,dates,controls,valid=pack(model,samples)
    branch=np.array([[b[0],int(b[1]),int(b[2]) if len(b)>2 else 1] for b in branches],dtype=np.int32)
    velocities,burns,energy,status=gpu.solve(states,dates,branch,controls,model.c3_minimum,model.c3_maximum)
    status[~valid]=1
    c=model.config;count=len(samples);res=np.zeros((count,2*sum(b in BODIES for b in model.bodies[1:-1])+7))
    total=burns.sum(axis=1);single=burns.max(axis=1);gaps=np.zeros(count);power_max=np.zeros(count);k=0
    for i,body in enumerate(model.bodies[1:-1],1):
        incoming=velocities[:,i-1,3:]-states[:,i,3:];outgoing=velocities[:,i,:3]-states[:,i,3:]
        if body not in BODIES:
            impulse=np.linalg.norm(outgoing-incoming,axis=1);total+=impulse;single=np.maximum(single,impulse);continue
        a=np.linalg.norm(incoming,axis=1);b=np.linalg.norm(outgoing,axis=1);speed=np.maximum(a,b)
        angle=np.arctan2(np.linalg.norm(np.cross(incoming,outgoing),axis=1),np.einsum('ij,ij->i',incoming,outgoing))
        mu,radius=BODIES[body][1:3];floor=c['minimum_altitude_km'].get(body,BODIES[body][3])
        turn=2*np.arcsin(1/(1+(radius+floor)*speed*speed/mu))
        res[:,k]=(a-b)/.5;res[:,k+1]=np.minimum(np.degrees(turn-angle)-.01,0)/5
        gap=np.abs(a-b)
        if c.get('powered_flybys'):
            from powered_flyby import geometry
            for row in np.flatnonzero(status==0):
                try:
                    soi=np.linalg.norm(states[row,i,:3])*(mu/MU_SUN)**.4
                    p=geometry(mu,radius+floor,incoming[row],outgoing[row],.799*soi)
                    dv=p['magnitude_kms'];total[row]+=dv;power_max[row]=max(power_max[row],dv);gap[row]=0;res[row,k:k+2]=0
                except ValueError:pass
        status[(np.minimum(a,b)<1e-8)&(status==0)]=1
        gaps+=gap;k+=2
    terminal=np.linalg.norm(velocities[:,-1,3:]-states[:,-1,3:],axis=1)
    lo,hi=model.c3_minimum,model.c3_maximum;margin=min(.001*max(hi,1.),max(0.,hi-lo)*.1)
    res[:,-7]=np.maximum(lo+margin-energy,0)/10 if lo>0 else 0
    res[:,-6]=np.maximum(energy-(hi-margin),0)/10
    res[:,-5]=np.maximum(terminal-.999*c['max_arrival_vinf_kms'],0)
    res[:,-4]=np.maximum(total+gaps-.999*c['max_dsm_kms'],0)/.5
    res[:,-3]=np.maximum((dates[:,-1]-dates[:,0])/365.25-.999*c['max_years'],0)
    res[:,-2]=np.maximum(single-c.get('max_single_dsm_kms',float('inf')),0)/.1
    res[:,-1]=np.maximum(power_max-c.get('max_powered_flyby_kms',float('inf')),0)/.1
    res[status!=0]=1e6
    return dict(residuals=res,energy=energy,status=status,seconds=time.perf_counter()-began)


_GPU=None
_GPU_ERROR=None


def screening(model,samples,branches):
    """None means use the unchanged CPU search; report explains why."""
    mode=model.config.get('chemical_backend','auto');report=dict(requested=mode,backend='cpu',stage='Lambert discovery',cpu_refinement=True)
    if mode=='cpu':return None,report
    if model.extension:
        report['reason']='Frozen-prefix extension searches currently use CPU';return None,report
    if mode=='auto' and len(samples)<256:
        report['reason']='Small batch; CPU avoids GPU setup cost';return None,report
    global _GPU,_GPU_ERROR
    try:
        if _GPU_ERROR:raise RuntimeError(_GPU_ERROR)
        if _GPU is None:
            try:_GPU=ChemicalGPU()
            except (RuntimeError,OSError) as exc:_GPU_ERROR=str(exc);raise
        began=time.perf_counter();result=evaluate_batch(_GPU,model,samples,branches)
        gpu_seconds=time.perf_counter()-began
        # Check real CPU residuals, including infeasible and out-of-C3 trials.
        indices=np.unique(np.r_[np.linspace(0,len(samples)-1,min(16,len(samples)),dtype=int),np.flatnonzero(result['status']==0)[:16]])
        checked=time.perf_counter()
        for i in indices:
            try:e=model.launch_c3(samples[i],branches)
            except (ValueError,RuntimeError,AssertionError,OverflowError,ZeroDivisionError,FloatingPointError):
                if result['status'][i]==0:raise RuntimeError('GPU/CPU Lambert feasibility disagreement')
                continue
            if result['status'][i]==2 and model.c3_in_bounds(e):raise RuntimeError('GPU/CPU launch-bound disagreement')
            if not model.c3_in_bounds(e):
                if result['status'][i]==0:raise RuntimeError('GPU accepted an out-of-range launch')
                continue
            expected=model.residual(samples[i],branches)
            if not np.allclose(result['residuals'][i],expected,rtol=2e-7,atol=2e-7):raise RuntimeError('GPU/CPU screening residual disagreement')
        cpu_seconds=time.perf_counter()-checked
        report.update(device=_GPU.name,gpu_seconds=gpu_seconds,checked_trials=len(indices),cpu_check_seconds=cpu_seconds)
        # Auto includes spline packing, transfers and host geometry in its comparison.
        if mode=='auto' and gpu_seconds>=cpu_seconds*len(samples)/max(1,len(indices)):
            report['reason']='CPU faster for this batch after GPU packing and transfers';return None,report
        report.update(backend='gpu',trials=len(samples),c3_pruned=int(np.count_nonzero(result['status']==2)),invalid=int(np.count_nonzero(result['status']==1)))
        return result,report
    except (RuntimeError,OSError,ValueError,ArithmeticError) as exc:
        report['reason']=str(exc);return None,report
