Electric mission reconstructions in test20
=========================================
The bundled BepiColombo and Dawn seeds are independently connected reduced-model
surrogates. They are initial guesses for future searches, not real flown throttle
histories. Solar-only finite-thrust cruise joins finite planetary two-body patches.
Real vehicle staging, attitude constraints, n-body dynamics and asteroid capture
are excluded. Every retargeted or date-shifted seed must solve and replay again.

BepiColombo full cruise: Earth, Earth, Venus, Venus, six Mercury flybys, Mercury
approach. Ten cruise legs independently replayed; 4074 kg initial mass,
432.750 kg xenon, 4.405 km/s integrated thrust delta-v, 0.375 km/s terminal
Mercury V-infinity. The terminal state is an explicit 200 km incoming hyperbola,
not the real spacecraft's captured ellipse or chemical capture phase.
https://www.esa.int/media/bepicolombo-timeline
https://www.esa.int/media/bepicolombo-arrival-at-mercury-timeline

Dawn-inspired Earth-Mars-Vesta cruise: JPL spacecraft reference initializes
launch and Mars geometry and thrust controls. Both legs independently replayed
within 10 km and 1 m/s; 1217.7 kg initial mass, 286.887 kg xenon. A 1000 km
geometric Vesta approach replaces real low-thrust capture; asteroid gravity is
not invented. The 91 mN/3100 s propulsion parameters are representative, and
power cap, duty cycle and thrust pointing use the documented surrogate model.
https://science.nasa.gov/mission/dawn/objectives/
https://science.nasa.gov/mission/dawn/technology/spacecraft/
https://www.jpl.nasa.gov/missions/dawn/

Reproduce with Python and the source dependencies:
python electric_mission_rebuild.py --mission bepicolombo --cache <cache> --output <study> --backend gpu --maxiter 80
python electric_mission_rebuild.py --mission dawn --cache <cache> --output <study> --backend gpu --maxiter 80
The independent tool writes calendar/JD events, thrust/coast intervals, reports,
controls and XYZV only for joined feasible studies. Failed legs remain diagnostics.
Repeated calls reuse saved optimized controls and independently replay again.

Psyche is also supported as a research attempt, with asteroid 16 resolved by JPL
separately from the spacecraft and the time-limited mission-target SPK. Current
Horizons spacecraft coverage ended 2029-Feb-24 in this test; an August 2029 full
cruise reconstruction could not be attempted and no passing Psyche seed is bundled.
https://science.nasa.gov/mission/psyche/spacecraft/
