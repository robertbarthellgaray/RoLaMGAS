# v0.3.3-test8 local preview

Automatic moon planning no longer has user-defined hard inclination or cumulative-growth limits. Plane drift is a soft ranking cost anchored to the original captured orbit. The planner can accept a temporary inclination increase when it improves the mission goal; it still prefers lower-plane alternatives. The cost is an equivalent plane-correction ranking proxy, not an executed burn or a guarantee of a good whole tour. Physical clearances, finite-patch verification and propellant limits still apply. Manual mode retains its explicit advanced limits.

Automatic requests and child branches ignore legacy automatic inclination caps saved by earlier previews. The automatic flyby list no longer adds distant passes at 15% and 40% of the moon SOI just to fit those caps. It searches the close minimum altitude (and the requested insertion altitude where relevant); manual gentle-pass alternatives remain available when explicitly constrained.

Validation: 61 Python regression tests passed, including original-capture anchoring of the soft preference, continuation, legacy cap removal and close-altitude selection. A cached-JPL replay from the user's Jupiter capture verified eight alternative Callisto encounters at 25 km altitude, with approximately 20–22 m/s targeting corrections and 2.9 degree turns. These are alternatives at one encounter epoch, not an eight-flyby tour; they include different changes in periapsis, apoapsis and inclination. Existing user tours are not overwritten.

Local preview only. Public binaries remain unchanged pending a user trial.
