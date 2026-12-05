# RoLaMGAS v0.3.0-test42

User-tested preview release, published with approval on 2026-12-04.

- Chemical and electric searches share the candidate gallery and inspector.
  Electric studies preserve their finite-thrust controls, engine ON/OFF schedule,
  mass history and independently replayed trajectory. GPU screening is available
  on supported NVIDIA hardware, with CPU fallback and verification.
- System exploration plans capture and moon flybys using patched conics. Saved
  tours can be continued, truncated, exported to Celestia, or transferred with
  the interplanetary cruise and original JPL tables in one complete mission JSON.
- Moon tours are published only with Share to repository. Validated electric
  candidates use the existing sharing preference and include full controls.
- Capture inputs are first; Arrival Logistics is collapsible. Import is at the
  top of the system sidebar. JSON export, Celestia export and repository sharing
  have matching sizes. Flyby rows show resulting apoapsis, periapsis and period.
- Playback has an explicit time scale, defaulting to one simulated day per real
  second. Four original Solar System Scope 2K planet maps total about 1 MB; the
  viewer keeps one active map at a time. CC BY 4.0 attribution is included.
- Missing stock moon orbits use a labeled JPL-based export fallback. Invalid
  continuation limits preserve the previous tour and edited settings for retry.
- Website electric previews, engine calendars, complete mission downloads and
  PDF reports distinguish finite-thrust studies from chemical Lambert routes.

These are preliminary trajectory-design models, not flight-qualified mission
solutions. Electric thrust, flyby patches, capture and optional disposal each
have separate assumptions and explicitly reported maneuvers. See SYSTEM_OPS.md,
ELECTRIC_PROPULSION.txt and ELECTRIC_MISSION_REBUILDS.md.

Windows: extract the entire ZIP and launch RoLaMGAS.exe; keep _internal beside it.
Mac: open the appropriate Apple Silicon or Intel DMG. Builds are unsigned.
Linux: install the Debian/Ubuntu x64 DEB (glibc 2.35 or newer).
Existing searches and cached data remain in the user's RoLaMGAS data directory.
Source is GPL-3.0-only. No AI service or API key is required.
