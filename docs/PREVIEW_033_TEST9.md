# v0.3.3-test9 local preview

Automatic moon planning now limits each finite encounter's complete targeting correction to 100 m/s, rather than 500 m/s. Manual correction settings are unchanged. All major moons receive bounded continuous timing refinement around promising center-targeting windows; the original seeds remain available. Encounter scans, focused timing searches and clearance minima now optimize small time offsets instead of absolute Julian dates, avoiding a relative optimizer tolerance that could stop tens of minutes away from the true minimum. Refined seeds must still pass the full finite-SOI velocity match, burn and clearance checks.

The moon-insertion objective is normalized against the original captured orbit, keeping large squared radial mismatch values from overwhelming the cost of spending propellant. The total budget, elapsed mission time, reference-plane drift and verified encounter count all contribute to branch ranking. Local selection also charges an explicit absolute targeting-cost term. This is an incremental search improvement, not a guarantee of moon capture or a globally optimal tour.

The prior preview's automatic inclination caps remain removed. Manual controls, independent numerical checks, stop/keep behavior and saved tours remain available. Regression tests cover physical Lambert timing improvement, budget-aware branch selection and the new automatic correction allowance.

Storage maintenance on this computer removed only audited stale RoLaMGAS temporary builds/test folders and old identified extraction folders. Existing saved searches are preserved using transparent NTFS text-file compression. The runs directory is marked for inherited compression in new search folders. JPL caches and saved moon tours are retained. This maintenance does not require a new executable.

Local preview only; public releases remain unchanged pending a user trial.
