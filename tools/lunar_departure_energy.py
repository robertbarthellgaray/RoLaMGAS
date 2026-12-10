"""Optimistic energy bounds for a lunar departure assist, not a trajectory solve.

At a point-patched encounter, delta(C3) = 2 v_moon dot (u_out-u_in).
The Moon preserves selenocentric v-infinity magnitude. A finite-radius solve
must still connect the parking orbit, moving Moon and required escape vector.
"""
import json,math

MOON_GM=4902.800118
MOON_RADIUS_KM=1737.4
EARTH_GM=398600.435507
EARTH_RADIUS_KM=6378.137


def maximum_c3_gain(vinf_kms,altitude_km=100.,moon_speed_kms=1.018):
    if not all(math.isfinite(v) for v in (vinf_kms,altitude_km,moon_speed_kms)) or vinf_kms<=0 or altitude_km<0 or moon_speed_kms<0:
        raise ValueError('Positive lunar excess speed, nonnegative altitude and moon speed required')
    rp=MOON_RADIUS_KM+altitude_km
    return 4*moon_speed_kms*vinf_kms/(1+rp*vinf_kms**2/MOON_GM)


def absolute_c3_gain_bound(altitude_km=100.,moon_speed_kms=1.018):
    if altitude_km<0 or moon_speed_kms<0:raise ValueError('Invalid flyby altitude or speed')
    return 2*moon_speed_kms*math.sqrt(MOON_GM/(MOON_RADIUS_KM+altitude_km))


def c3_from_perigee_saving(c3,saving_mps,parking_altitude_km=200.):
    radius=EARTH_RADIUS_KM+parking_altitude_km
    escape2=2*EARTH_GM/radius
    if radius<=EARTH_RADIUS_KM or saving_mps<0 or c3+escape2<0:raise ValueError('Invalid parking orbit or saving')
    speed=math.sqrt(c3+escape2)-saving_mps/1000
    if speed<math.sqrt(EARTH_GM/radius):raise ValueError('Saving exceeds departure burn')
    return speed**2-escape2


if __name__=='__main__':
    print(json.dumps(dict(
        model='Optimistic point-patched lunar energy bound; no launch-window or finite-trajectory validation',
        moon_altitude_km=100.,maximum_c3_gain_km2_s2=absolute_c3_gain_bound(),
        bounds_by_lunar_vinf_kms={str(u):maximum_c3_gain(u) for u in [.5,1.,2.,4.,8.,12.]},
        illustrative_150_mps_departure_saving_at_200_km={str(c3):c3_from_perigee_saving(c3,150.) for c3 in [6.25,30.,80.,158.]},
        caution='The 150 m/s illustration does not establish that all listed C3 savings are attainable; the lunar energy bound, phase, parking-plane and escape-vector constraints must also pass.'),indent=2))
