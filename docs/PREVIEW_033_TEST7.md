# v0.3.3-test7 local preview

Automatic moon planning has its own visible hard inclination limits: a 10 degree absolute ceiling and at most 2 degrees of cumulative growth relative to the original captured orbit. Both are editable. The effective ceiling is the smaller of those two bounds, measured in the selected fixed reference plane. For a 2.47 degree capture, the default effective ceiling is 4.47 degrees. Neither search branches nor tour continuations reset the original-capture allowance; continuation recomputes that capture inclination from its saved state in the current reference plane. A saved starting state already above the ceiling fails explicitly instead of silently widening it.

The limits are enforced after capture, during parent-centered targeting coasts, at moon exits, and in the final leg audit. Transient osculating elements inside a moon SOI retain their existing exclusion. Automatic searching adds plane-friendly B-plane guesses and more distant, gentler flyby alternatives, while keeping the selected objective, physical patch checks and paid maneuvers. Manual limits remain separate.

The previous cheap Europa encounter alone was not sufficient evidence of a good whole tour: the saved four-flyby Jupiter tour spent about 705 m/s and drifted from roughly 2.5 to 20 degrees. That tour is outside the new default plane bounds. Start a new automatic search or undo to an allowed state; existing saved history is not rewritten.

Local preview; public binaries remain unchanged pending a user trial.
