# v0.3.3-test3 local preview

New system captures enable incoming B-plane retargeting by default. Saved explicit choices survive imports and continuation; continuing does not recapture the spacecraft.

Jupiter searches prefer Ganymede and Callisto to Io/Europa when comparing alternatives. This optional preference leaves every selected moon eligible and honors an explicit priority/focus. It is not a radiation-dose calculation.

“Match priority moon’s orbit” compares periapsis/apoapsis, mutual plane tilt and estimated relative speed. “Minimize priority moon insertion Δv” ranks a prospective circular insertion at the chosen moon altitude plus the targeting Δv already spent. Its diagnostic relaxes phase/node geometry and approximates the moon orbit as circular at its semimajor axis. Non-crossing orbits are flagged and penalized. This is a search estimate, not a performed insertion or proof of a rendezvous. The real finite-encounter relative speed also supplies a conditional circular-insertion estimate in encounter records.

The beam can consider one explicit prograde apoapsis maneuver per new leg to raise periapsis. Each maneuver obeys the per-burn and remaining total correction caps, orbit limits and parent/moon clearance checks. Its impulse appears in burn history and exported states; it does not count as a moon encounter.

Playback starts at the end of each loaded/current simulation and follows new revisions at 100% until the user scrubs, enters a date or starts playback. A fresh tour resets this behavior.

The release remains a local preview pending the user's trial. The public release has not changed.
