# RoLaMGAS 0.3.2

Promoted from the user-tested and approved 0.3.2-test6 preview. Only the version labels changed for the stable Windows build.

- Search finite-radius lunar departure and closely paired Moon/Earth encounters using `Mo` in the sequence. Includes lunar seeds and JUICE date-window examples, with optional solar DSMs.
- Keep the accepted moon-tour branch visible as new flybys are found, including after continuing a previously kept tour.
- Stop retains the last connected checkpoint and runs its final clearance checks before re-enabling Continue and Undo.
- Improve long-duration Kepler propagation and recover a connected saved branch when a later numerical forecast fails.
- Import lunar candidates with their follow-up export, refinement and capture controls available.

The Windows package passed the frozen scientific self-check and browser regression, including Keep → Continue → live updates → Stop → Continue/Undo. The source is published under GPLv3.

Known limitation: automatic community publication of finite lunar-departure candidates, including a moon tour attached to one, needs the new shared-record format. Existing curated lunar gallery entries remain downloadable.
