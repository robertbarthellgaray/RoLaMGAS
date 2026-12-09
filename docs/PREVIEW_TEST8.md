# v0.3.1-test8 local preview

Moon tables now use a conservative cubic-Hermite sampling estimate with a
5 km planning budget, rather than forcing 96 samples per orbit. The estimate
targets about 1 km and keeps at least 16 samples per revolution. Existing
finer caches remain usable. Planet-relative downloads request larger batches.
An offline comparison with six existing finer JPL caches measured maximum
errors of 0.51-1.54 km. This is an interpolation check, not a guarantee of
physical ephemeris accuracy or navigation performance.

New moon-tour studies have no encounter-count cap by default. Duration and
correction budgets still apply. Explicit limits in saved studies are preserved.

Structured diagnostics in status responses no longer become `[object Object]`
request failures. Transient progress polling errors retry after three seconds,
leaving the last preview and active computation intact.

The interplanetary inspector now uses shaded, textured encounter markers.
System playback textures rotate at the simulation epoch using mean IAU
orientation constants from NAIF pck00011.tpc. Periodic terms and libration are
omitted; this is a display model, not a landing-longitude calculation. Static
interplanetary markers show orientation at their encounter dates.

Jupiter uses the supplied upscaled map. The supplied zula maps credit James
Hastings-Trew. Europa and Callisto use unchanged 1024 x 512 USGS global-map
previews, including unmapped polar areas. One link opens the combined
TEXTURE_CREDITS.txt, retaining individual source/license distinctions.

## Saturn arrival geometry

Moving the B-plane changes where a spacecraft passes the planet. It can
switch a retrograde passage to the best prograde branch without a comparable
change of the distant incoming velocity. It cannot select every inclination
for a fixed asymptote: the angular-momentum vector must be perpendicular to
that asymptote. The geometric minimum is asin(abs(unit(v_inf) dot pole)).
For 939bf829fdc2 the approximately 26 degree bound is a direction constraint,
whereas 153.564 degrees describes the particular current arrival/capture plane.

Use Arrival Logistics > Retarget incoming B-plane toward the reference plane
when creating a new capture. Targeting and plane-change impulses remain
charged to the budgets; geometry alone does not guarantee a connected tour.

For Titan, select it as the focused moon and enable resonant returns. The
existing search seeds post-flyby period ratios and repeat-encounter dates,
then verifies finite encounters. This update does not add automatic initial
Titan-resonant capture selection. Setting an initial period ratio alone would
not guarantee a Titan encounter: radius crossing, plane and phase must also
match. Those requirements are not bypassed.

No public build, release tag, website or community trajectory has been changed.
