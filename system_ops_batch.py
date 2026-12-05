"""Optional GPU coast screening; finite flyby acceptance remains on the CPU."""
import numpy as np
from numba import njit
from dynamics import kepler
from ephemeris import AU,DAY


@njit(cache=True)
def cpu_coasts(state,days,mu):
    result=np.empty((len(days),6))
    for i in range(len(days)):
        r,v=kepler(state[:3],state[3:],days[i]*DAY,mu)
        result[i,:3]=r;result[i,3:]=v
    return result


class CoastBatch:
    def __init__(self,requested='auto',notice=lambda **kw:None):
        self.requested=requested;self.gpu=None;self.notice=notice;self.info=dict(requested=requested,selected='cpu',batches=0,trials=0)
        if requested!='cpu':
            try:
                from gpu_propagation import GPUPropagator
                self.gpu=GPUPropagator();self.info.update(selected='gpu',device=self.gpu.name)
            except (OSError,RuntimeError) as error:self.info['fallback_reason']=str(error)
        self.notice(**self.info)
    def close(self):
        if self.gpu:self.gpu.close();self.gpu=None
    def states(self,state,days,mu):
        state=np.asarray(state,float);days=np.asarray(days,float)
        self.info['batches']+=1;self.info['trials']+=len(days)
        if self.gpu and len(days)>=64 and np.all(days>0):
            try:
                from low_thrust import ElectricVehicle
                jobs=[[dict(state=state,edges_days=[0.,float(t)],controls=[[0.,0.,0.]],age_days=0.)] for t in days]
                end,_=self.gpu.propagate(jobs,ElectricVehicle().vector(),1.,mu*DAY**2/AU**3)
                result=np.c_[end[:,0,:3]*AU,end[:,0,3:6]*AU/DAY]
                # Deterministic cross-check before these values can affect ranking.
                check=np.unique(np.linspace(0,len(days)-1,min(5,len(days)),dtype=int))
                reference=cpu_coasts(state,days[check],mu)
                if np.max(np.linalg.norm(result[check,:3]-reference[:,:3],axis=1))>.01 or np.max(np.linalg.norm(result[check,3:]-reference[:,3:],axis=1))>1e-6:
                    raise RuntimeError('GPU coast screening did not agree with independent CPU Kepler checks')
                self.notice(**self.info)
                return result
            except (RuntimeError,ValueError) as error:
                self.info.update(selected='cpu',fallback_reason=str(error));self.close();self.notice(**self.info)
        return cpu_coasts(state,days,mu)


def moon_states(function,name,dates):
    if hasattr(function,'batch'):return np.asarray(function.batch(name,dates),float)
    return np.array([function(name,float(t)) for t in dates])
