# v0.3.1-test9 local preview

Saved moon tours can be sorted by actual modification time or flyby count in
the tour library and in the selected candidate's study list. Old studies retain
their identity; ordering does not rename or alter source trajectories.

Playback keeps its own floating-point time. The previous implementation read
time back from a stepped range input on every frame; slow playback on long
tours could be rounded back to the same slider position indefinitely.

Moon-tour playback and the website accept a specific TDB date/time, including
seconds, within the selected trajectory's coverage. Calendar fields are TDB
labels rather than the browser's local time zone. Date seeking stops playback.
Bodies lacking cached coverage are not extrapolated to invented positions.

The app's interplanetary inspector returns to simple markers. Real planet
textures are instead loaded by the website's 3D renderer, with mean rotation
at the selected epoch. Jupiter's displayed longitude direction is reversed
to correct the reported horizontal mirroring; the source JPEG is unchanged.

Capture and targeting counters now offer a mission-budget information button:
Galileo planned JOI 643 m/s; Cassini SOI 626 m/s and periapsis raise 393 m/s;
2021 UOP study total 2708 m/s, insertion 1087 m/s, tour 47 m/s. Individual
maneuvers are distinguished from a full-mission budget and from propellant
mass. Primary-author source links accompany the figures.

The references additionally include JUICE, Europa Clipper, Juno, T-OWS,
MESSENGER, Venus Express and MRO. Tianwen-4 is listed with its official CNSA
source and an explicit unverified-budget notice, without an invented figure.
Only examples for the current destination are shown. If no verified orbiter
budget is bundled for that body, the panel says so instead of showing other
planets' missions.

A chemical rocket-equation calculator accepts wet or retained mass, Isp and
an added delta-v allowance. It estimates fuel plus oxidizer for the saved
capture and correction impulses. It does not silently add cruise burns,
attitude control, tank mass, staging, finite-burn losses or reserves.

Website changes remain local for review. No public build or website was
deployed by preparing this preview.
