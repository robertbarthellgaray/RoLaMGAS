# v0.3.3-test6 local preview

Automatic moon planning searches finite moon-assist branches before considering discretionary periapsis-raise burns. A raise is only a fallback when that branch has no connected flyby option; its magnitude is capped at the smaller of 50 m/s, 5% of the branch’s remaining targeting allowance and the actual required impulse. Manual settings retain the previous paid-raise behavior. Capture and moon-targeting impulses remain explicitly charged.

The verified trial pool retains at least one candidate per moon (within its bounded capacity), even if many outer-moon candidates have better immediate scores. The beam can therefore test Io/Europa as intermediate steps toward Ganymede/Callisto. The existing preference for less inner-Jupiter exposure remains a preference, not an exclusion, and is not a radiation-dose calculation. All retained encounters still need finite patch, clearance and maneuver-budget checks.

Independent system previews now accept positive saved-tour ranges through 100 years, rather than rejecting cumulative tours longer than ten years. A single-state checkpoint receives a 20-day display-only interval. Very short positive ranges remain valid; reversed/nonfinite dates and more than 100 years are rejected. The stored spacecraft tour is unchanged.

This is a local preview. Public released binaries are unchanged pending a user trial.
