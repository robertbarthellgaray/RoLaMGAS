# RoLaMGAS 0.3.3

Promoted from the user-tested 0.3.3-test12 preview.

- When a chemical search finishes with zero passing results, the app offers a deeper search. Review proposed changes to coast-time ranges and Lambert revolution choices before starting. C3, burn budgets, altitude floors, total flight time and explicit encounter dates retain their values.
- The deeper search works through launch windows separately, matches flyby excess speeds before extending a route, and refines promising missed joins. Supported NVIDIA GPUs screen the initial grids. CPU solves and verifies the final trajectories, with a CPU-only fallback.
- Progress identifies the current window and search step. Stop preserves reported candidates, and completed windows retain compact checkpoints.
- Save successful starting guesses for later local searches, independently of community sharing.
- Expand future Earth-Mars-Earth-Jupiter timing and revolution choices and bundle verified references from the 2030s and 2040s.
- Support an early Moon assist followed by a solar DSM and Earth return, or a Moon flyby immediately before or after a DSM-assisted Earth return. Preserve the finite encounter order in imports and exports.
- Improve moon-tour targeting and branch selection to favor lower correction costs and consistent encounter timing.
- Retain the latest public-gallery archive, body names and mission downloads.

The deep retry uses the existing Lambert and patched-conic models and cached JPL vectors. It requires no AI service. Electric propulsion and in-system moon tours retain their existing search methods.

The local Windows preview passed numerical checks and browser checks for the automatic offer, reviewed settings, GPU progress, Stop and retained candidates. A search with seeds and repository access disabled found three new EMEJ routes in 111 seconds. CPU discovery and checkpoint reuse were also verified.

Windows is distributed as a ZIP containing RoLaMGAS.exe and its _internal folder. Extract the entire ZIP before launching. Saved searches remain in the existing RoLaMGAS data directory. Source code is provided under GPLv3.
