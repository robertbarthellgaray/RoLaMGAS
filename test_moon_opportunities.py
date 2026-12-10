"""A period ratio alone is not enough: verify the future encounter phase."""
import math
import unittest
import numpy as np
from ephemeris import BODIES,DAY
from system_ops_resonance import coast_opportunities


class OpportunityTests(unittest.TestCase):
    def test_counterrotating_circular_orbits_have_two_unpowered_passes(self):
        epoch=2460000.;radius=354759.;mu=BODIES['Neptune'][1];speed=math.sqrt(mu/radius)
        period=2*math.pi*radius/speed/DAY
        def moon(name,t):
            angle=(t-epoch)*DAY*speed/radius;c=math.cos(angle);s=math.sin(angle)
            return np.array([-radius*c,-radius*s,0,speed*s,-speed*c,0])
        trial=dict(end_jd=epoch,end_state=np.array([radius,0,0,0,-speed,0]))
        rows=coast_opportunities('Neptune',trial,epoch+period,[dict(name='Triton',gm=1427.6,radius_km=1353.4)],moon)
        self.assertEqual(len(rows),2)
        for row in rows:
            self.assertLess(row['separation_km'],.1)
            self.assertTrue(row['unpowered_sphere_intersection'])
            self.assertFalse(row['verified_encounter'])
            self.assertEqual(row['estimated_correction_mps'],0.)

    def test_different_radii_do_not_become_fictitious_free_flybys(self):
        epoch=2460000.;mu=BODIES['Neptune'][1];radius=700000.;speed=math.sqrt(mu/radius)
        def moon(name,t):
            r=354759.;n=math.sqrt(mu/r**3);angle=(t-epoch)*DAY*n
            return np.array([r*math.cos(angle),r*math.sin(angle),0,-r*n*math.sin(angle),r*n*math.cos(angle),0])
        trial=dict(end_jd=epoch,end_state=np.array([radius,0,0,0,speed,0]))
        rows=coast_opportunities('Neptune',trial,epoch+20,[dict(name='Triton',gm=1427.6,radius_km=1353.4)],moon)
        self.assertTrue(rows)
        self.assertTrue(all(row['separation_km']>300000 for row in rows))
        self.assertTrue(all(row['estimated_correction_mps']>0 for row in rows))


if __name__=='__main__':unittest.main()
