# Paper reconstructions and finite moon onward transfers

This preview adds actual audited trajectory records alongside the earlier
unvalidated proposal initializations. No website upload or release is performed.

Six chemical reference reconstructions were solved with local JPL geometric
vectors and independently integrated with DOP853: Hughes EJN (2032), ESN (2022),
EJSN (2058), an EMJN unpowered alternative (2031), Titan Explorer EVEEJS (2015-07),
and the CALYPSO EJU cruise prefix (2035). Three additional original EVEES Saturn
examples from the 2040s survey are included separately. The original EN check
from the preceding preview also remains available.

## Use the results

Open the accompanying **Reconstructed studies/index.html**, inspect a plot and
click its **Import this trajectory JSON** link. In the app use **Import options /
website trajectory** to load that downloaded JSON. This imports the full physical
record, rather than starting over from estimated flyby dates. The new
`reconstructed_*` example entries also load appropriate settings; a search
re-evaluates the bundled physical records when their dates fit the user's limits.

New launch windows use the corresponding timing/branch references as guesses;
neither repeated feasibility nor a passing classification is inherited. All
planet velocities, flyby speed matches, turns and costs are recomputed.

## What was wrong with the initializations

The Hughes report omits launch Earth from its printed path. The app includes it.
`*` denotes different source maneuver types, not a universal DSM token. Source
PF impulses occur three days after encounter; the previous presets explicitly
initialize an approximate powered-periapsis model instead. They are not exact
reproductions of the source impulse location. A name change cannot change
encounter identities, maneuver placement, revolution count or dates.

Existing route templates could allow a long Earth/Venus leg but still expose
only the zero-revolution Lambert branch. Inner-planet proposal templates now
include one-revolution choices. At the February 2015 Titan Explorer launch and
C3=12, the computed Earth/Venus root is approximately 370.440595 days on an M=1
low-path branch. Its complete chain has **not** been reproduced yet. The July
2015 EVEEJS case **has** been reproduced: its passing physical record is bundled.

The new export scripts preserve microsecond epoch strings and full JD floats.
Tests import every completed record through the app's actual numeric verifier,
then check all flybys and costs using offline copies of the JPL event states.

## CALYPSO: a finite moon assist followed by a KBO

The independent demonstration preserves a finite Earth/Jupiter cruise up to one
charged correction, continues in the Sun frame to Uranus SOI, propagates about
Uranus to Ariel SOI, resolves a 450 km Ariel hyperbola, returns to the Uranus
frame, and then coasts heliocentrically to (229762) G!kun||'homdima.

Launch, finite Jupiter flyby, Ariel flyby and KBO encounter fall on the source
calendar days (2035-07-11, 2036-11-16, 2041-11-01, 2052-09-09). The finite
reconstruction uses about 22 m/s additional cruise correction; this is not a
claim to reproduce the source's zero deterministic delta-v. Its KBO endpoint is
offset by 1000 km from the JPL center. SOI velocity residuals are far below
1 mm/s, and independent conic replay differs by less than a metre.

In an inspected candidate open **Arrival and beyond → Target another body →
Fly through a moon before the next target**. Choose the intermediate moon,
encounter date if needed, next object/planet, arrival date window, moon altitude,
and correction cap. **Search follow-on target** starts a cancellable local solve
and provides its own CSV/XYZV and validation report. The CALYPSO settings button
prefills its onward stage; use it with the matching 2035 EJU reconstruction.

The general app bridge currently ends at the next target's center; it is an
onward-transfer design boundary, not a simulated landing or capture there.
The separate CALYPSO demonstration applies the 1000 km KBO aimpoint described
above. Other moons, Sun tides within the parent SOI and n-body perturbations are
not included. A physical moon assist conserves moon-relative hyperbolic energy;
it is never represented as a free heliocentric velocity discontinuity. The same
bridge supports Earth/Moon geometry, but JUICE itself has not yet been recreated
with this new bridge.

## Freedom and Mars-assist research

The GPU-connected Freedom-inspired first Mars flyby uses C3 approximately 9.59,
12,000 kg departure mass, about 173 kg xenon and 0.369 km/s integrated electric
delta-v. Its adaptive replay misses the specified endpoint by about 1.8 km and
0.0002 m/s. Those are numerical checks of an assumed model, not agreement with
unpublished NASA flight vectors. The optimizer reached its iteration cap after
finding a connected history; the result is not claimed fuel-optimal.

NASA's current architecture includes nuclear/solar power phases. The preview
models a configurable reactor activation interval on CPU and GPU, retains
solar power outside it, and prevents coast acceleration from skipping a later
reactor startup. Nuclear hardware mass closure and a second reactor episode
remain outside this model. The example is available among electric presets.

The Ceres Habitability study supplies a useful new Mars-assist reference:
Earth 2030-12-20, Mars 2031-08-13 (500 km, Vinf 4.85 km/s), Ceres 2037-04-07;
C3 about 13.4, a 27.5 kW array and two NEXT thrusters. The attempted fixed-node
reconstruction did not connect either leg, and is **not** bundled as a passing
seed or exported XYZV. Diagnostics and a rerunnable script remain in research.
Its missing thrust directions require joint flyby/steering optimization rather
than treating the published calendar as a complete physical seed.

## Saturn in the early 2040s

The diagnostic sampled first-of-month launches, not every launch day. There
were 216 queries for 2039–2044 at C3 12/20/28 and a 12-year cap, with no passing
chains. Another 96 queries for 2040–2043 at C3 40/50 found five chains, reduced
to three sequence/launch-month representatives. Direct-to-Saturn and routes via
Jupiter were checked for EVEE/EVVE architectures. The passing representatives
are EVEES, with approximately 10.5–12-year flight times.

These are limited numerical results, not a proof that cheaper routes do not
exist. User searches also have a separate **maximum Venus departure C3** cap;
the higher-energy diagnostic explicitly disabled that cap. New branch choices
address a real missing search family but do not remove planetary phasing.

## Reproduce the local experiments

```text
python tools/reconstruct_proposal_catalog.py --ids titan_explorer_2007_03 --attempts 160
python tools/reconstruct_calypso.py --attempts 12 --iterations 450
python tools/reconstruct_freedom.py --backend gpu --iterations 90
python tools/reconstruct_ceres_sep.py --iterations 100
python tools/pack_reconstructed_proposals.py
python -m unittest test_proposal_reconstructions test_moon_flyby_bridge test_nuclear_electric
```

These scripts use local JPL caches. Download missing coverage with the app's
normal preparation step. No credentials, AI service or community upload is used.

Sources:

- [Hughes et al., ballistic Neptune trajectories, AAS 13-805](https://engineering.purdue.edu/AAC/wp-content/uploads/2012/09/Ballistic_Trajectories_to_Neptune-AAS-13-805.pdf), Table 3.
- [Titan Explorer 2007 report](https://www.lpi.usra.edu/opag/Titan_Explorer_Public_Report.pdf), Figure 6-1 and Foldout 4-1.
- [CALYPSO decadal-survey report](https://science.nasa.gov/wp-content/uploads/2023/10/calypso-ariel-kbo-flyby.pdf), Exhibits 3-17/3-18.
- [Ceres Habitability decadal-survey report](https://science.nasa.gov/wp-content/uploads/2023/11/exploration-of-ceres-habitability.pdf), Figure 2-1 and detailed mission design.
- [NASA SR-1 Freedom](https://www.nasa.gov/mission/space-reactor-1-freedom/) and [November 24, 2026 architecture update](https://www.nasa.gov/general/nasa-locks-in-sr1-freedom-mission-architecture/).
- [NASA Common Probe trajectory study](https://ntrs.nasa.gov/api/citations/20180004128/downloads/20180004128.pdf), additional source schedules retained for subsequent work.
- [ESA JUICE lunar–Earth assist](https://www.esa.int/media/juice-s-lunar-earth-flyby-the-movie), Moon 2024-08-19 then Earth 2024-08-20.
