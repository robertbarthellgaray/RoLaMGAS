import unittest
from unittest.mock import Mock
import numpy as np
from scipy.integrate import solve_ivp
from dynamics import kepler
from system_tour_checkpoint import search_with_checkpoints


class RecoveryTests(unittest.TestCase):
    def test_trial_kepler_failure_retains_last_connected_checkpoint_for_final_audit(self):
        def search(publish):
            publish(dict(encounters=[{'body':'Callisto'}],burns=[]))
            raise ValueError('Kepler iteration failed')
        result=search_with_checkpoints(search,None,lambda:False,Mock())
        self.assertEqual(result['encounters'],[{'body':'Callisto'}])
        self.assertEqual(result['_numerical_recovery'],'Kepler iteration failed')
        self.assertNotIn('complete',result)  # Final clearance/continuity audit is still required.

    def test_unrelated_error_is_not_silenced(self):
        def search(publish):
            publish(dict(encounters=[]))
            raise ValueError('Wrong ephemeris frame')
        with self.assertRaisesRegex(ValueError,'Wrong ephemeris frame'):
            search_with_checkpoints(search,None,lambda:False,Mock())

    def test_eccentric_long_coast_agrees_with_independent_integrator(self):
        mu=126686531.9;radius=80000.;a=2000000.
        y=np.array([radius,0.,0.,0.,np.sqrt(mu*(2/radius-1/a)),0.])
        period=2*np.pi*np.sqrt(a**3/mu);dt=17.23*period
        r,v=kepler(y[:3],y[3:],dt,mu)
        def rhs(t,z):return np.r_[z[3:],-mu*z[:3]/np.linalg.norm(z[:3])**3]
        check=solve_ivp(rhs,[0,.23*period],y,method='DOP853',rtol=3e-13,atol=1e-9)
        self.assertTrue(check.success)
        self.assertLess(np.linalg.norm(r-check.y[:3,-1]),.01)
        self.assertLess(np.linalg.norm(v-check.y[3:,-1]),1e-6)


if __name__=='__main__':unittest.main()
