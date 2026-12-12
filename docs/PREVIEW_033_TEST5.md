# v0.3.3-test5 local preview

Moon mode now has an explicit Automatic / Manual selector. Manual retains the capture controls, arrival logistics, selected moons, per-burn budgets, hard orbital limits and other existing settings. Switching to Automatic saves that manual form, and switching back restores it.

Automatic asks for a goal and span, plus a selected moon for moon-specific goals. It selects major encounter moons, uses GPU coast screening when available, enables finite arrival-plane retargeting and budgeted periapsis raises, and chooses its own targeting settings. Hidden manual constraints are excluded both in the browser request and at server normalization. The wet mass, effective Isp and propellant fraction remain explicit; every maneuver still costs propellant. Internal branch searches retain the remaining budget and encounter limit rather than reapplying the initial automatic defaults.

Planet-centered circularization shows Target radius from planet center, in million km. Moon capture shows Target altitude above the moon, in km, and tries that altitude in finite target-moon encounters. Insertion offers still display the actual flyby altitude and cost for confirmation; no moon insertion is performed without acceptance.

The most recent saved Jupiter attempt had 131 finite shots rejected by the inherited 2-degree hard inclination maximum and 29 by the inherited 120 m/s per-burn cap. Automatic no longer inherits either manual setting. Manual continues to enforce both when supplied.

This remains a bounded patched-conic planner: it can legitimately find no feasible or improving tour within the selected span and fuel allowance, and does not guarantee moon orbit insertion or a global optimum. Public builds remain unchanged pending a local user trial.
