# RoLaMGAS 0.3.3-test10

## Find better seeds

Check **Find better seeds** above **Start search** for a chemical search, including routes with a Moon assist. You can also open an eligible finished, stopped or failed run and click **Find better seeds** in its results. RoLaMGAS creates a separate search and preserves the original.

The new search keeps your dates, C3 range, altitude floors, burn limits and selected sequences. If a search found no passes, **Review wider limits** remains a separate choice. Guided search adds CPU work and can run alongside the usual GPU screening. It runs locally without an AI service. Missing JPL coverage still needs a download.

## How the search works

- Keep the useful legs of a near miss. Try other arrival dates where the incoming and outgoing speeds relative to the last flyby planet match. Check whether gravity can turn the spacecraft far enough at the allowed altitude.
- Reuse matching legs from other destinations, build forward one flyby at a time, and solve backward for an earlier Earth return when a matching onward route exists.
- On Moon-assisted routes, retry promising Moon and Earth encounters even when the initial planetary solution fell short. If saved starters fail, search fresh dates where the event windows allow it.
- Refit the complete route and apply the normal checks. A close approach that still breaks a limit cannot become a pass just because it was a useful starting point.

## Reuse and sharing

When a guided search finishes or you stop it normally, the app saves up to 96 representative passing starting points in that run's guided_starters.json. Later guided searches look through the latest 128 such files and recheck compatible routes under the current settings. This works with community access disabled. Deleting a run also removes its local starting points.

Public sharing follows your existing community settings and duplicate filters. The local starting point files stay on your computer.

## Recovered trajectories

In this preview folder, open **Recovered trajectories / Index.csv** for dates, C3, arrival speed, flight time and website links. Choose **Import options / website trajectory** in the app and open the corresponding JSON to load a particular solution.

The broader 2030 to 2040 replays recovered Moon-assisted Jupiter and Saturn routes. A separate Saturn search ending on 2035-01-01 tried new starting points but found no passing Moon-assisted route. The search is bounded and cannot prove a route impossible. These results passed the trajectory screening and arc checks. Full n-body validation remains a separate step.

This preview covers interplanetary chemical searches. Electric propulsion and in-system moon tours keep their existing solvers.
