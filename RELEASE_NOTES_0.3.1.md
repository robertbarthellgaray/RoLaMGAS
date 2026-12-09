# RoLaMGAS 0.3.1

This release carries the local 0.3.1 preview improvements into a stable desktop build.

- Chemical search can batch Lambert discovery on supported NVIDIA GPUs, with CPU refinement and scientific checks.
- Expanded capture/body models and paper-derived route seeds; improved electric/nuclear-electric study tools.
- More efficient cached JPL moon sampling, physical 3D bodies, updated textures and mean planetary rotation.
- Saved moon-tour sorting by modification time or flyby count, reliable playback, and click-to-edit TDB date with a shorter timeline.
- Compact candidate moon-tour indicators, a public-repository shortcut, cleaner event diagnostics, and collapsible flyby/burn history expanded by default.
- Propellant/payload mass information and launch-capability screening using selected launch C3, calculated capture mass, and an editable allowance for cruise propellant/stages. Estimated curves retain their source labels.
- Smaller Celestia playback files and state-matched encounter Keplerian patches. Destination patching is optional; cruise planets can be selected independently. Unpatched Celestia frame handoffs are marked unverified.
- Updated same-destination real-mission budget comparisons; no unsupported Tianwen-4 or Juno tour-budget figures.

Extract the complete Windows ZIP and keep `_internal` next to `RoLaMGAS.exe`. Saved searches remain in the existing RoLaMGAS data directory. macOS packages are unsigned; Linux packages require glibc 2.35 or newer. GPU discovery requires supported NVIDIA CUDA hardware and otherwise uses CPU.

The patched-conic and electric trajectory models are preliminary mission-design studies. Texture/body rotation is for visualization; source ephemerides and exported trajectory states retain their original frame and TDB epochs.
