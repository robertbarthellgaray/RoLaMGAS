# Nuclear electric cruise studies

The electric solver supports solar arrays, constant electrical generation, or a
combination. In the electric sidebar, open **Spacecraft hardware and fuel
allowance** and select a nuclear reference. Edit reactor output, bus load, the
combined electrical output cap, thrust, specific impulse, wet mass and xenon.
Set solar-array power to zero for a purely nuclear stage.

The available thruster power is
`max(0, min(solar_power + constant_power, output_cap) - bus_load)`.
Solar power falls with inverse square of Sun distance and may degrade with age.
Constant output does neither while the reactor is active. Startup/shutdown days
can be specified relative to departure, with one-day smooth ramps; blank fields
mean already running/no scheduled shutdown. Thrust remains bounded by the hardware cap and
`2 * efficiency * available_power / (g0 * Isp)`, with the entered duty cycle.
The CPU and NVIDIA GPU use the same expression. A DOP853 CPU replay independently
checks every accepted arc. An electric stage does not inherit a solar seed's
default power cutoff or coast schedule; user-specified windows still apply.

## Dwarf-planet orbiters

Resolve the body through Horizons. Select **Orbit-capable arrival** and specify
arrival altitude, maximum arrival V-infinity, maximum flight time, and the
allowed circular capture burn. These restrict the incoming speed during the
search. The circularization estimate is
`sqrt(vinf² + 2*mu/rp) - sqrt(mu/rp)`.

The estimate is a **separate chemical impulse**, not an applied maneuver or
part of xenon use. The exported cruise ends on the incoming trajectory. Use
System ops for a propagated capture and orbit. This is not yet continuous
low-thrust spiraling inside the target's sphere of influence. A measured positive
GM and radius are required; the software does not invent gravity for an asteroid.
Pluto/Charon and other binary systems need a higher-fidelity check before low
orbits can be considered safe or stable.

Shared giant-assist routes remain the first source of guesses. Nuclear searches
also have direct braking guesses at 8, 12, 16 and 20 years, subject to the entered
flight-time limit. These guesses have **no inherited feasibility**. A local
failure says the numerical search did not connect; it does not prove impossibility.

## Reference hardware and source dates

- Paper-like reference: 20,000 kg, 95 kWe allocated to propulsion, 6,000 s Isp,
  70% efficiency, 2.26 N. The **6,000 kg fuel allowance is a software assumption**,
  not a reported engineering mass closure.
- Hypothetical explorer: 10,000 kg, 102 kWe electrical generation, 2 kW bus load,
  6,000 s Isp, 70% efficiency, 95% duty cycle, 5,000 kg fuel allowance.
  This is not a flight-qualified reactor/spacecraft design.

Reactor, radiator, conversion system, shielding and thruster mass must fit in dry
mass. Reactor degradation, service life, eclipse operations, thermal
limits and component mass sizing are not modeled. No extra power is inferred
from choosing a larger xenon budget. Scaling the entire reference design scales
power and thrust as well as mass; fixed-hardware mode does not.

The SR-1 Freedom-inspired hybrid reference uses NASA's approximately 12 t,
20 kWe reactor, and 48 kW PPE solar-array figures. The initial 30–120-day reactor
episode, 1 t xenon allowance, Isp, efficiency, bus load and active thruster count
are analyst assumptions. NASA's November 24, 2026 update describes an initial
reactor run, shutdown/solar cruise, and later restart; no official continuous
thrust history is available here. The connected 2028/2029 Mars example models
only the first flyby, not SkyFall deployment, later Mars passes or that restart.

[Okutsu, Yam and Longuski (AIAA 2006-6745)](https://doi.org/10.2514/6.2006-6745)
provides the paper-like hardware and EVEJ initialization cadence. Table 4 sample 1
starts 2018-08-22 with 188, 347 and 1,115-day legs. This is explicitly an
**intermediate unconstrained solution**, not a demonstrated reproduction of the
paper's final nuclear mission. The paper does not specify the calendar time scale;
initialization treats it as TDB. The caption years differ from the row dates and
sample 2's durations disagree with its stated total: sample 2 is not an executable
seed. Final EMJ/EVVJ examples lack flyby dates and remain reference notes in
`departure_seeds/nuclear_reference_studies.json`.

[NASA's NEP mission-benefits study](https://ntrs.nasa.gov/citations/19930041857)
discusses Pluto orbiters in the 50–100 kW class with an 11-year example. That
supports investigating such designs; it is not evidence that a particular
RoLaMGAS input spacecraft will achieve the same flight time.

## Independent searches

From the source checkout:

```powershell
python tools/study_nuclear_rendezvous.py --target Pluto --launch 2030-06-01 --years 14 --c3 30 --backend gpu --output studies/nep_pluto
```

The tool writes search settings, progress, per-attempt diagnostics and reports.
Only independently connected trajectories receive joined CSV/XYZV files. It
does not upload or publish results. `tools/polish_nep_direct.py` is an optional
research initializer requiring CasADi; the installed app does not require it.
