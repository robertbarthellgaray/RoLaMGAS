# 67P rendezvous study

The two supplied candidates reproduce against the existing JPL cache. These are local refinements, not global optima. Original candidates were preserved.

| Candidate | C3 km²/s² | Cruise DSM km/s | Arrival relative speed km/s | DSM + ideal rendezvous km/s | Years |
|---|---:|---:|---:|---:|---:|
| Original EdvEX | 24.765 | 0.700 | 2.298 | 2.998 | 5.887 |
| Refined EdvEX | 24.856 | 0.700 | 2.119 | 2.819 | 5.738 |
| Original EVEEX | 14.670 | 0.000 | 3.963 | 3.963 | 9.719 |
| Refined EVEEdvX | 13.986 | 0.700 | 1.439 | 2.139 | 9.483 |
| Two-DSM trial | 13.851 | 0.886 | 1.208 | 2.094 | 9.393 |

![Comparison](comparison.png)

## Interpretation

Minimize the complete relative velocity vector, and count both cruise DSMs and the final matching maneuver. A smaller semi-major axis gives a shorter period for a bound Kepler orbit, but this alone does not ensure a low-speed encounter: perihelion, aphelion, orbital plane, orientation and phase all matter. A final Earth flyby constrains the outgoing orbit to pass near 1 AU, whereas 67P has perihelion near 1.287 AU at these arrivals. A later burn can remove that constraint.

The original EVEEX arrives with a 7.09° relative plane angle; the refined EVEEdvX reduces it to 3.25°. The 700 m/s final-leg DSM is explicitly charged. Its arrival speed is still 1.4395 km/s and must also be removed for a rendezvous. The resulting 2.1395 km/s onboard total is 46.0% below the original 3.9626 km/s. C3 changes from 14.6696 to 13.9858 km²/s².

Date-only refinement lowered the first candidate from 2.2976 to 2.1190 km/s arrival speed with its 700 m/s DSM cap unchanged. Another trial with a second DSM gave a lower onboard total around 2.660 km/s, but slightly higher C3 and an iteration-limit termination; the conservative exported EdvEX comparison uses the date-only improvement.

An additional DSM before the final Earth assist lowered the best feasible trial to 0.8857 km/s of cruise DSMs plus 1.2083 km/s at rendezvous, or 2.0941 km/s total. C3 is 13.851 km²/s². This solver reached its iteration cap; it is a feasible preliminary candidate, not a converged optimum. Its largest flyby speed mismatch is below 0.01 m/s. Failure to improve further locally does not prove no better assist sequence exists.

## Refined EVEEdvX itinerary

| Event | Calendar TDB | JD TDB | Altitude km / Δv m/s |
|---|---|---:|---:|
| Earth | 2031-03-30T19:46:21 TDB | 2462956.323864940 | — |
| Venus | 2032-06-09T12:13:36 TDB | 2463393.009455522 | 1113.35 |
| Earth | 2033-08-30T05:59:00 TDB | 2463839.749316029 | 13479.05 |
| Earth | 2036-01-05T06:57:38 TDB | 2464697.790030951 | 4188.29 |
| 67P/Churyumov-Gerasimenko | 2040-09-22T10:31:29 TDB | 2466419.938535270 | — |
| DSM | 2037-10-29T22:47:58 TDB | 2465361.449987836 | 700.000 m/s |

## Checks and limits

Each exported record was round-tripped through the app options importer and numerical trajectory materializer. Each coast was independently integrated using DOP853 under Sun-only gravity and compared to its encounter endpoint. Flyby speed matches and altitude limits were checked. This does not validate finite-SOI transitions, n-body perturbations, operational maneuver design, comet gravity, activity or station keeping. The final cancellation is an ideal impulsive rendezvous at the nominal comet ephemeris, not a close-orbit design. The onboard-cost comparison excludes launch injection; C3 is reported separately.

## Rosetta reference

Rosetta used three Earth gravity assists and one Mars assist. ESA describes about 775 m/s of relative-speed adjustment during the final May–August 2014 rendezvous sequence, not the whole mission delta-v. This study has not reproduced Rosetta’s exact route or achieved its final approach cost.

- https://blogs.esa.int/rosetta/2014/08/01/how-rosetta-arrives-at-a-comet/
- https://www.esa.int/Science_Exploration/Space_Science/Rosetta/Rosetta_arrives_at_comet_destination

## Reuse

Import `refined_eveedvx.options.json` or `refined_edvex.options.json` through the app’s import-options control to load the selected trajectory. The files contain the exact numeric coast records as well as settings. Original records are included for comparison.

From the RoLaMGAS source checkout with scientific dependencies installed:

```powershell
python tools/study_67p_rendezvous.py --inputs studies/67p_rendezvous_20261128/inputs.json --cache "$env:LOCALAPPDATA/RoLaMGAS/cache" --terminal-dsm --extra-assist-dsm
```

Use `--cache PATH` for another JPL cache, `--windows 30 180 365` to select date neighborhoods, and `--iterations 300` to adjust the local solve. The saved inputs replace any need for the original run folders. No uploads occur. The ephemeris cache must cover the requested date windows; otherwise prepare/download that coverage in the app first.

## Public candidates

- [67P rendezvous â€” Earth return](https://robertbarthellgaray.github.io/RoLaMGAS/#mission=1e26ea96408b0f9af6e2c865490e2001aaececafd0473eb9c92ee8641e01e693)
- [67P rendezvous â€” Venus and Earth assists](https://robertbarthellgaray.github.io/RoLaMGAS/#mission=596b7a1551d36b4fcfd014f91f42128e29fedffce2ddbcf0abaaaf060574e00d)
- [67P rendezvous â€” two DSMs (preliminary)](https://robertbarthellgaray.github.io/RoLaMGAS/#mission=5c35cf96d356b372d30943fd224fccde9dadc1612220c935edc949d93d36f627)
