# Earth-Mars-Earth-Jupiter launch windows, 2030 through 2049

EMEJ can reach Jupiter in both decades. The sequence has several families with different solar revolution counts and timing. A shifted copy of Europa Clipper's schedule covers only part of that space.

The existing template allowed 100 to 600 days for Earth to Mars, 100 to 700 days for Mars to Earth, and zero-revolution Lambert branches. The earlier search script further restricted the first leg to at most 450 days and the return to at least 180 days. This excluded a useful 2044 route with a 570-day Mars leg and 112-day Earth return. Other opportunities need more than 700 days or an extra solar revolution.

## Representative results

All three of these have no modeled DSM and match the incoming and outgoing flyby excess speeds below 0.000001 m/s. C3 is measured in km²/s².

| Launch | Mars | Earth return | Jupiter | C3 | Flight years |
| --- | --- | --- | --- | --- | --- |
| 2031-05-20 | 2033-11-25 | 2035-08-13 | 2038-03-30 | 73.96 | 6.861 |
| 2035-11-13 | 2038-06-20 | 2039-12-24 | 2042-03-18 | 33.66 | 6.345 |
| 2044-07-10 | 2046-01-31 | 2046-05-23 | 2048-12-24 | 27.24 | 4.458 |

Increasing C3 can open additional routes, but does not guarantee a useful geometry at Mars and Earth. The 2035 and 2044 examples work below the roughly 40 km²/s² estimate used for the Clipper reconstruction in this project.

## Search and verification

The study scanned separate two-year launch windows with GPU screening and CPU refinement, then constructed prefixes by matching the Mars encounter excess speeds. Each surviving Mars encounter was extended to a Jupiter arrival by matching the Earth excess speeds. The wider scan covered Earth to Mars coasts up to 1100 days, Mars to Earth up to 1500 days, launch C3 up to 150, and a total flight time up to ten years.

The study found 399 distinct passing routes after the local duplicate checks. Independent DOP853 propagation of each solar coast reproduced its endpoint within 35 meters. Altitude screening used a floor of 200 km at Mars and Earth. The code recomputed each selected public record before publication. No velocity gap was relabeled as a free burn.

These are planet-center patched-conic designs. Finite flyby targeting, launch geometry, full n-body perturbations and Jupiter orbit insertion require further analysis. The 200 km altitude floor is a trajectory screening choice.

The default EMEJ template now includes zero and one-revolution branches on each leg and the wider timing bounds. The source bundles 42 verified starting points representing different launch seasons, lower C3, and shorter flight times. A later desktop build must include these source changes. Existing clients can import individual solution JSONs, which include their settings, or retrieve compatible solutions from the community library.

For the actual mission sequence and original duration, see [JPL's Europa Clipper mission overview](https://www.jpl.nasa.gov/press-kits/europa-clipper/mission/).
