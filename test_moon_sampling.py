"""Position-error budget with cubic interpolation on fast/eccentric moon orbits."""
import math,unittest
import numpy as np
from scipy.interpolate import CubicHermiteSpline
from dynamics import kepler
from ephemeris import DAY
from system_ops_ephemerides import orbit_sampling_step

class SamplingTests(unittest.TestCase):
    def test_circular_moons_meet_position_budget_at_wider_spacing(self):
        for name,r,mu in [('Phobos',9376.,42828.375),('Deimos',23463.,42828.375),('Miranda',129900.,5793950.6),('Titania',435910.,5793950.6),('Triton',354759.,6835099.5),('Callisto',1882700.,126686534.),('Iapetus',3560820.,37931207.8)]:
            with self.subTest(moon=name):
                w=math.sqrt(mu/r**3);period=2*math.pi/w;y=np.array([r,0,0,0,r*w,0]);step=math.floor(orbit_sampling_step(y,mu)*1440)*60
                t=np.unique(np.r_[np.arange(0,period*3,step),period*3]);f=lambda z:np.c_[r*np.cos(w*z),r*np.sin(w*z),z*0];df=lambda z:np.c_[-r*w*np.sin(w*z),r*w*np.cos(w*z),z*0]
                spline=CubicHermiteSpline(t,f(t),df(t));check=np.linspace(0,period*3,10001)
                self.assertLess(np.max(np.linalg.norm(spline(check)-f(check),axis=1)),5.)
                self.assertGreater(step,period/100.)
    def test_eccentric_periapsis_sets_conservative_spacing(self):
        mu=5793950.6;axis=5e5;e=.45;peri=axis*(1-e);y=np.array([peri,0,0,0,math.sqrt(mu*(2/peri-1/axis)),0])
        period=2*math.pi*math.sqrt(axis**3/mu);step=math.floor(orbit_sampling_step(y,mu)*1440)*60
        times=np.unique(np.r_[np.arange(0,period,step),period]);values=np.array([np.r_[*kepler(y[:3],y[3:],t,mu)] for t in times]);spline=CubicHermiteSpline(times,values[:,:3],values[:,3:])
        check=np.linspace(0,period,2001);truth=np.array([kepler(y[:3],y[3:],t,mu)[0] for t in check])
        self.assertLess(np.linalg.norm(spline(check)-truth,axis=1).max(),5.)
    def test_invalid_inputs_fail_instead_of_silently_using_bad_cadence(self):
        for state,mu,budget in [([0]*6,1,5),([1]*5,1,5),([1]*6,1,0),([1]*6,float('nan'),5)]:
            with self.assertRaises(ValueError):orbit_sampling_step(state,mu,budget)

if __name__=='__main__':unittest.main()
