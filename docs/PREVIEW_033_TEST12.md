# RoLaMGAS 0.3.3-test12

## Deep retry after zero passing results

After an eligible chemical search finishes with zero passes, the app offers **Try a deeper search**. The offer appears once per search per browser session. Choose **Keep current results** to dismiss it. The same button remains available on finished, failed or stopped searches.

The review shows proposed changes to intermediate coast-time ranges and Lambert revolution choices. You can switch those changes off. The deeper algorithm then searches the existing ranges. Your launch dates, explicit event windows, arrival-date requirement, C3 range, total flight-time limit, arrival speed limit, minimum altitudes and burn caps keep their current values.

The retry creates a new saved search. Its activity display identifies the launch window, Lambert family, departure pairs screened and flyby-date fitting step. Stop keeps candidates already reported. Completed launch windows save compact optimizer controls for reuse and are checked again when restored.

## What changed

The normal search samples the complete route and refines selected starting points. A route family outside its allowed timings or revolution choices cannot appear from additional random samples.

The deep retry splits the launch range into windows of about two years. It scans the first two transfers, finds dates where incoming and outgoing speeds relative to the assist planet match, and checks the available gravity-assist turn. It then grows the surviving routes toward the destination. Promising missed joins receive a joint date fit. The completed route must pass the normal mission limits and a separate numerical propagation of the solar coasts.

GPU screening uses double precision and checks sample results against CPU Lambert calculations. CPU solves the roots, refines dates and verifies completed routes. CPU-only operation is available. A supported GPU can speed up the initial grids, but the later fitting and checking still uses CPU time.

The existing **Find better seeds** action remains available. **Review wider mission limits** separately proposes larger energy, flight-time or maneuver allowances and additional DSM layouts.

## Verification

With saved seeds and the repository disabled, a 2044-2046 EMEJ search at C3 at most 50 and no DSM found three passing trajectories in about 111 seconds. One departs in July 2044 with C3 29.08 and reaches Jupiter in 4.49 years. A CPU test with specified event windows also connected a route and reused its completed checkpoint.

The packaged Windows preview passed its numerical self-check and browser checks covering the automatic offer, dismissal, settings review, retry, GPU progress, Stop, retained candidates and dialog width on a narrow screen. Regression checks covered the retry configuration and existing chemical and lunar search behavior.

The retry uses the existing Lambert and patched-conic models and cached JPL vectors. It needs no AI service. It is a bounded search and cannot prove a trajectory impossible. The implementation covers chemical interplanetary searches. Electric propulsion and in-system moon tours keep their current search methods.

This executable is a local preview pending a user trial. Published app downloads remain unchanged.
