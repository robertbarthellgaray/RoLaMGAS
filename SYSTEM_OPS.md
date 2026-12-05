# Local system-exploration preview

`system_ops.py` starts from a checked finite interplanetary export. It preserves
the actual planet-relative arrival position and incoming velocity. A requested
different arrival altitude rebuilds the upstream finite export; it does not move
the existing spacecraft to a different periapsis.

The initial insertion creates a bound, highly elliptical orbit. When requested,
the solver chooses the lowest equatorial inclination available at that position
within the insertion burn cap. The entire vector change, including any plane
change, appears in `burns.csv`. This inclination cannot generally be zero.

The bounded moon search first looks at close approaches of the unforced captured
orbit, then compares small maneuvers at the current state and at apoapsis. A
planet-centered Lambert transfer targets an actual finite moon-SOI entry point.
A nonlinear solve matches all three entry-velocity components to an unpowered
moon hyperbola. The moon-relative incoming/outgoing excess speeds are equal.
The moon-only conic is independently replayed with an adaptive integrator.
Every remaining velocity residual is an explicit, budgeted patch impulse.
Only bounded post-flyby orbits with lower apoapsis and a safe planetary periapsis
are accepted. Inclination and correction cost influence the selection among
shrinking assists. Subsequent encounters begin at the preceding finite exit
state, without any velocity reset.

All supported regular moons are audited for closest approaches, even when the
user selects only some as assist targets. No qualifying assist produces an
honest capture-only result. A completed computation does not imply a feasible,
optimized moon tour. Clearance minima use samples plus continuous local
refinement, not exhaustive root isolation.

Outputs include `report.json`, a live `preview.json`, planet-centered `trajectory.csv`
and `trajectory.xyzv`, plus `burns.csv`, `encounters.csv`, and `attempts.json`.
Coordinates are Ecliptic J2000, km and km/s; times are Julian dates TDB. System
delta-v is **additional** to the original interplanetary burns, whose totals and
source report are retained in the final report. The XYZV is a local-system file;
its Celestia frame must use the parent planet as the center.

This preview supports Jupiter, Saturn, Uranus and Neptune. It omits simultaneous
multiple gravity sources, solar tides, J2, rings, atmosphere, radiation and
operational constraints. A weakly captured orbit with a distant apoapsis is
especially sensitive to these omissions. Promising tours need an n-body check
before stronger physical accuracy claims.

Scientific tests cover exact finite-patch matching, equal excess speeds,
independent moon-only integration, explicit plane-change costs, burn limits,
surface floors, monotonic export epochs and unsupported inputs. An additional
real-JPL demonstration uses the original Tianwen arrival state and all four
Galilean moon tables. Those results and source hashes are retained separately
as local preview evidence; no trajectory or application release is published.

The moon encounter limit is optional. Leave it blank to continue until the tour
time, correction budget or feasible shrinking assists run out. Zero requests
capture only. There is no fixed eight-encounter ceiling; saved tour histories
remain available when a longer search is started.

The incoming-condition reminder distinguishes an estimated ideal B-plane from
a verified finite exported arrival. Incoming V-infinity is not a capture delta-v
floor. The parabolic threshold at radius r is sqrt(Vinf^2 + 2*mu/r) - sqrt(2*mu/r);
a bound orbit needs slightly more. A finite apoapsis and any plane change cost
extra. The UI recomputes the threshold and the no-plane-change insertion
estimate as the chosen periapsis and apoapsis change. Authoritative actual
incoming conditions are included in each new report; older reports can recover
them from their saved incoming capture state.

Continue this tour
------------------
Select a finished, validated study, enter additional days, and choose Continue
this tour. The new branch starts from the final exported position and velocity.
All earlier CSV/XYZV samples are retained verbatim; the original folder remains
unchanged. No second capture burn is added. The encounter limit is for the added
portion. The total correction cap covers the entire mission: the amount already
spent is subtracted before searching the added portion. Earlier encounters,
clearances and burns remain in the combined report, with parent hashes and the
continuation state recorded for audit. Each addition may span up to ten years.
A continuation may find no further useful assist; its connected unpowered coast
is still retained and labeled honestly.

System-tour Celestia packages
----------------------------
Export this tour provides CSV, XYZV, burn/encounter tables and a ZIP containing
the selected Panels/RTG mesh, the full tour, reports, and an SSC explicitly
centered on Sol/<planet>. These packages begin at system capture; the upstream
heliocentric cruise is exported separately. A continued package includes the
full prefix and the added portion.

Patch planet and individual moon checkboxes use the original solver's saved JPL
tables, verified by checksum. Extensions retain those original interpolants.
Patches cover the full tour plus optional padding (default three days each side),
and at least one orbital period for every selected moon. Patch moons are planet-
relative; the planet patch is Sun-relative; both position and velocity are
transformed. Playback samples use checked cubic Hermite thinning (50 m position,
1 mm/s velocity tolerance) instead of an unnecessarily dense fixed cadence.
The optional maximum sample spacing can request denser playback. Source solver
cadence is unchanged. Original Celestia orbital and rotation definitions resume
outside the patch window; conflicting addons should be disabled.

Packaging runs as a separate cancellable-on-app-close worker, shows progress,
and leaves the tour untouched if a model, JPL table or source catalog is missing.
Saved ZIP downloads reappear when the study is reopened. This preview is local
only; no tour or executable is automatically published by these controls.


test20: references, repeated encounters and one-moon focus
-------------------------------------------------------
Focus on one moon selects a single assist target. Choosing Titania defaults to
Reduce inclination and an Automatic reference derived from Titania's geometric
JPL state at the original tour start. This directed orbital plane remains fixed
for comparisons throughout the study and a continuation. All main moons still
enter the collision audit. All selected moons restores a mixed tour; selecting
More frequent moon encounters instead can trade tilt reduction for more visits.

At Uranus, regular satellites move opposite the IAU north pole. The default
regular-moon reference now follows their angular momentum. An old 119-degree
IAU-north orbit is about 61 degrees from the moons' direction. The B-plane
lower bound is a separate geometric limit, not an actual attained inclination.
Automatic Triton-only tours use Triton's retrograde JPL plane at Neptune.

The beam search retains several connected branches instead of committing to
the first feasible assist. It tries moon-period return dates, period-ratio
B-plane seeds, and inclination-minimizing B-plane orientations. Period-ratio
labels are nearest-ratio diagnostics; a physical return must still solve the
finite patches and actual moon phase. Focused encounter dates minimize the
actual targeting impulse, rather than merely minimizing unforced distance.

GPU/Auto uses the FP64 RTX/CUDA propagator for batches of coast screening,
checks representative results against CPU Kepler propagation, and falls back
if that comparison fails. The device and screened state count appear in the
workspace and report. Finite-patch matching and independent numerical replay
remain on CPU. This is a hybrid solver, not an end-to-end GPU tour optimizer.

Unknown small-moon masses are not invented: selected moons with a measured
radius but no GM are budgeted parent-only observation passes, labeled without
gravity assist. Major moons are selected by default, smaller moons separately.
Tour elapsed time is live. Encounter count, correction limits and duration
remain independent controls; empty encounter count removes that limit.

Local Uranus evidence (999 days, 1100 m/s capture, 150 m/s per correction,
500 m/s total corrections, 200 km moon altitude floor):
- Mixed search: 8 encounters, 7 gravitational assists + 1 observation,
  497.862 m/s corrections, inclination 60.732 to 56.887 degrees.
- Titania focus: 4 Titania gravitational assists, 329.422 m/s corrections,
  inclination 60.796 to 53.930 degrees relative to Titania's JPL plane.
Both passed continuous-refined moon clearance and numerical join checks.
The small difference in initial angle is due to the named reference planes.
These are bounded two-body studies, not a global optimum or n-body validation.

Search around this candidate supports Minimize arrival inclination for chemical
and electric candidates. Chemical search minimizes the incoming-asymptote
B-plane lower bound relative to the regular-moon equator. Electric search uses
the actual finite arrival orbit, starting from the selected validated thrust
controls with bounded date variations. Hardware, mass, burn and energy limits
remain; every electric candidate must independently replay before it passes.

The Titania inclination-first example raises apoapsis from 6.0 to 27.47 million
km, lengthening the later returns. Inclination-only and circularization goals
can conflict; the inclination result is not a compact or circularized orbit.
Use the circularization or balanced objective when orbit contraction matters.


test21: preserve the selected trajectory during electric refinement
-----------------------------------------------------------------
Search around this candidate independently replays the original unchanged
nodes and thrust-switch times first and retains it as Original baseline in the
new gallery. A failed neighbor cannot remove it. Its source remains untouched.

Minimize arrival inclination first tries terminal B-plane rotations toward the
regular-moon plane, keeping dates, launch energy, incoming V-infinity and every
earlier encounter fixed. Each alternative re-solves continuous thrust and must
pass the normal independent replay and mass/throttle constraints. These trials
do not inherit a passing flag from the selected seed. The best attainable plane
with that incoming direction can still be far from equatorial.

The neighborhood starts at the selected epoch and uses the full permitted C3
range; broad-search lower-energy exploration does not apply. Date-window bounds
retain the original feasible point, exact transport avoids gratuitous rotations,
endpoint matching takes priority over inclination in subsequent date fits, and
full-arc polishing no longer inherits a one-iteration replay-only setting.

Reproduction of f00320261201 in the 2035 Uranus study: baseline arrival i=60.875825
degrees; connected alternative i=54.005214 degrees, using unchanged launch and
arrival dates, C3=20.3 km^2/s^2 and V-infinity=6.180930 km/s. Xenon increases by
1.085233 kg. One GPU refinement trial plus baseline replay took 10.45 seconds.
The reduced two-body model and its normal physical omissions still apply.
# Preview test22 changes

The system map now has an interactive perspective camera. Left-drag rotates
the 3D view, right-drag or Shift-drag pans, and the wheel zooms. The time slider
and Play button trace the saved trajectory up to the selected JD TDB and show
the spacecraft there. New previews carry the actual sample epochs. Legacy
previews without epochs explicitly mark their approximate playback timing;
continuing a tour upgrades its historical preview from the preserved CSV.
The yellow arrow points **toward the Sun**, using JPL geometric vectors. Its
depth label distinguishes a Sun in front of the viewing plane from one behind.
Illumination vectors are display data and do not add solar perturbations.

Moon downloads use geometric Ecliptic J2000, KM-S, TDB vectors relative to the
parent center (for example, `CENTER='500@799'` at Uranus). They are stored apart
from Sun-centered cruise tables. Completed chunks survive interrupted downloads;
only missing extensions are fetched, with two retries for interrupted responses.
Earlier heliocentric moon/planet tables remain valid: their exact relative
interpolant is reconstructed from the union of their knots before extension.
No new planet table is required by the moon search. A Sun-centered planet table
is loaded separately when a Celestia planet patch is requested. Moon package
vectors are already relative and are never subjected to a second subtraction.

Progress identifies the body being downloaded and the current beam-branch
epoch. This search epoch may move backward when another branch is examined;
it is separate from the playback slider and the saved trajectory's end date.
Starting a new study clears the old map, camera, report, and download links.

Per-moon flyby counts include the preserved prefix of a continued tour. The
default preference for less-visited selected moons adds a small ranking penalty
to repeated visits. It cannot bypass altitude, correction-budget, continuity,
or other feasibility checks. Disable it to favor repeated visits freely, or
choose a focused moon (which ignores this balancing preference).

The inspector labels a geometric arrival-inclination lower bound for the
current incoming direction/date, relative to the planet equator (the regular
moons' direction at Uranus). It is not a guaranteed capture result or a global
minimum across dates. Electric inclination refinement retains the original
validated baseline, tries two B-plane changes, and reserves three additional
trials for arrival-date variations within the requested encounter windows.
Old thrust-switch durations seed those trials without stretching thrust through
an extended terminal coast. Each retained alternative requires independent
finite-thrust replay.

# Preview test23 changes

`Saved moon tours` on the top bar lists local saved system studies across search
runs. Exact candidate ID owns a tour; a nearby launch date, similar geometry or
a small xenon difference never transfers ownership. The gallery also shows tour
badges. Other cruise variants with successful tours are offered as explicit
links, showing their ID, arrival plane and xenon mass. Capture-only and failed
studies are available in the library's optional diagnostic view.

The system viewer loads the major moons in the background while capture options
are being chosen. This preview needs no capture burn or successful encounter.
JPL-dated moon tracks move with the time slider. Bodies are diffuse-shaded from
the planet-to-Sun vector in the camera frame; the old arrow is removed. Body
sizes are enlarged for readability. Simultaneous eclipse shadows are not modeled.
Preview and solver downloads share a request lock and reuse completed chunks.

Once a connected leg is saved, Continue appears above Capture and search. The
duration, moon selections, objective, per-burn limit and correction allowance
above apply to the added leg. The displayed allowance is an ADDITIONAL correction
budget when continuing in this UI. Historical capture/encounters remain fixed;
cumulative actual corrections are still reported. Old clients and requests
without `correction_budget_scope=additional_leg` keep the older cumulative-budget
meaning. The previous graph remains visible until replacement results arrive.

Single checked moons now get the continuous epoch refinement previously reserved
for the focus dropdown. Searches can also wait until later apoapses before their
targeting puff. No-result reports retain rejection reasons and the best center-
targeting estimate found, and say capture only rather than imply a successful
moon tour. A center estimate is not a proof of the global minimum finite burn.

Moon table spacing follows the periapsis angular rate estimated from a JPL state,
using local cubic Hermite interpolation of position AND velocity. The nominal
circular-error target is 25 m, at least 96 samples per angular period, with a
six-hour maximum spacing. Fast inner moons get smaller steps. Existing original
tables remain unchanged. Downloads allow up to 180 days but stay bounded to about
1,800 records per chunk. A live Titania check used 130-minute samples versus an
independent 30-minute JPL table for two days: maximum difference 20.49 m and
0.008164 m/s. This check does not establish that accuracy for every moon or date.

