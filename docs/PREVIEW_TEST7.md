# v0.3.1-test7: lighting, supplied textures and Saturn seeds

System lighting loads independently from dense moon ephemerides. Initial
capture checkpoints include Sun direction before Phobos/Deimos downloads.
Saved previews with missing/short Sun coverage recover lighting from the
local heliocentric baseline, without network requests or changing spacecraft
states. Deselecting all moons still produces a lit planet preview.

Mars, Jupiter, Neptune, Saturn and Uranus use the five supplied `zula` texture
files, copied byte-for-byte at their original 1k/2k sizes. PNG textures retain
their format. Source filenames and the distinction from the existing Solar
System Scope license are recorded in `gui_assets/planet_textures/ATTRIBUTION.txt`.

Nine original 2040s Saturn solutions are now packaged as replayable references
and importable examples. They are independent constrained optimizations using
cached JPL geometric states, not historical mission reconstructions. Each
must pass the current user's limits when reused. Every Sun-only arc passed
independent DOP853 replay with worst endpoint error below 12 m. This does not
validate finite-SOI flyby exports or n-body navigation.

Highlights:

| Sequence | Launch TDB | C3 km²/s² | DSM km/s | Flight years |
|---|---|---:|---:|---:|
| EVEES | 2040-09-30 22:40:00 | 17.1905 | 0 | 9.7939 |
| EVEEdvS | 2040-09-23 04:04:15 | 15.7820 | 0.7000 | 9.8574 |
| EVdvEES | 2043-11-18 18:47:02 | 15.6714 | 0.5711 | 11.3174 |

The zero-DSM example reaches Saturn on 2050-07-18 04:05:17 TDB with arrival
V∞ 6.850 km/s. Its screened Venus altitude is about 1,117 km; its Earth flybys
are about 4,556 and 1,586 km above the reference surface. The largest excess
speed mismatch is below 0.000001 m/s. Its first Earth→Venus and Venus→Earth
legs both use M=1 branches. Continuous launch/date refinement found a narrow
family that the previous selected-energy, first-of-month survey missed.

The user's recent broad 2040–2046 settings (C3≤40, Venus cap≤30, ≤13 years,
arrival V∞≤10 km/s, EVEES/EVdvEES included) now independently replay four
passing references before local optimization. More passing seeds are available
when EVEEdvS and EVEdvES are selected too. DSM-bearing seeds preserve their
actual departure-offset controls and DSM-leg indices.

Local preview only; no app release or website upload is performed by this work.
