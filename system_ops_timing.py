"""Bounded cheap timing refinement before expensive finite moon shooting."""
import numpy as np
from scipy.optimize import minimize_scalar
from lamberthub import izzo2015
from ephemeris import BODIES,DAY


def refine_windows(parent,start,end,period,screened,moon_state,options,cancel,progress):
    """Retain original seeds and refine two distinct low-cost windows per moon.

    All moons receive timing refinement, not only focused-moon searches.
    These remain center-targeting seeds; finite SOI matching, burn accounting
    and the normal independent clearance checks still decide acceptance.
    """
    from system_ops import _cancel
    from system_ops_resonance import moon_period
    mu=BODIES[parent][1];selected={};result=[]
    for item in sorted(screened,key=lambda item:item[0]):
        _,tm,moon,tb,base,branch=item;old=selected.setdefault(moon['name'],[])
        if len(old)>=2 or any(abs(tm-row[1])<.5 for row in old):continue
        old.append(item)
    for name,items in selected.items():
        progress('Refining low-cost '+name+' encounter timing...',phase='moon_timing_refinement')
        for cost,tm,moon,tb,base,branch in items:
            _cancel(cancel)
            window=min(.35*moon_period(parent,moon_state,name,tm),.1*period)
            lo=max(start+.1,tb+.1,tm-window);hi=min(end-.2,tm+window)
            if hi<=lo:continue
            def value(epoch):
                _cancel(cancel)
                try:
                    target=moon_state(name,epoch)
                    va,_=izzo2015(mu,base[:3],target[:3],(epoch-tb)*DAY,M=branch[0],low_path=branch[1],
                        prograde=bool(np.cross(base[:3],base[3:])[2]>=0),maxiter=35)
                    return float(np.linalg.norm(va-base[3:])*1000)
                except (ValueError,RuntimeError,OverflowError):return 1e9
            # SciPy's relative stopping term scales with |x|. Optimizing the
            # 2.4-million-day JD directly loses tens of minutes of precision.
            fit=minimize_scalar(lambda dt:value(tm+dt),bounds=(lo-tm,hi-tm),method='bounded',options=dict(xatol=1e-7,maxiter=36))
            if fit.fun<cost and fit.fun<=max(250.,2*options['correction_cap_mps']):
                result.append((float(fit.fun),float(tm+fit.x),moon,tb,base,branch))
    return result
