# Reusable Neptune and Titan Explorer proposal seeds

The next preview also includes full audited physical records, branch fixes and a
finite moon-to-next-body solver. See [the reconstruction report](PAPER_RECONSTRUCTIONS_20261208.md).

The automatic chemical-search reference loader includes 37 proposal initializations
and two independently checked JPL reconstructions. Selecting the relevant assist
sequence is enough; a user does not need to run a historical example first.

- `departure_seeds/neptune_titan_proposals.json`: 26 cases from Neptune Table 3,
  eight Titan Explorer launch alternatives, and three alternative DSM initializations
  for its dated foldout. Their source citations, energy budgets, resonances and
  uncertainty notes are preserved.
- `departure_seeds/neptune_titan_verified.json`: JPL-recomputed EN and EJN cases,
  including offline replay states. Their past passing status is never inherited by
  a new search.
- `examples/proposal_*.json`: editable settings for investigating individual rows.
  These are search presets, not ready-made passing trajectories.

Matching body prefixes are reusable: an EVEEJN reference can seed EVEEJ. Designed
DSM locations must agree along the shared prefix. Approximate synodic phasing of
the first encounter transports launch timing into another requested window.
Relative leg durations and explicitly reported repeated-flyby resonances then
initialize the dates. All dates remain inside user bounds; planetary positions,
Lambert branches, C3, flyby turns, excess-speed gaps and burns are evaluated again.
Neither annual repeatability nor feasibility at an arbitrary future year is implied.

The Neptune source omits Earth launch from its path notation, so its VEEJN is
RoLaMGAS EVEEJN. C3 is the square of **launch V-infinity**, not the square of the
LEO departure impulse listed beside it. A source PF impulse is placed three days
after a flyby; the app's powered-periapsis model is a different initialization.
PF cases explicitly enable powered flybys with an appropriately disclosed budget;
they are not silently encoded as unpowered chains or midcourse DSMs. Source Mid
and Lev cases initialize an in-leg DSM. Exact burn times are not supplied.

Most tables give only launch date, total duration and energy. Intermediate leg
durations in those cases are **analyst guesses**, identified in the catalog.
Neptune flight years are rounded, so they do not supply exact arrival days.
The Titan foldout's August 26 launch disagrees with the September baseline window;
these are separate initializations. Its unreported C3 is not fabricated from the
September table. Titan examples initialize a Saturn-center arrival; actual Titan
targeting and aerocapture require separate modeling.

The EJN check gives launch 2032-03-23, Jupiter 2033-09-13, Neptune 2045-09-07,
C3 100.0043 km²/s² and arrival V-infinity 8.6998 km/s. The paper gives C3 100
and arrival 8.70. The computed Jupiter epoch is a reconstruction, not a date
printed in the paper. Independent DOP853 coast replay agrees within 0.002 km.
This checks the planet-center Lambert chain, not a resolved finite flyby or capture.

Sources:

- [Hughes, Moore and Longuski, AAS 13-805](https://engineering.purdue.edu/AAC/wp-content/uploads/2012/09/Ballistic_Trajectories_to_Neptune-AAS-13-805.pdf), Table 3, PDF page 10.
- [2007 Titan Explorer public report](https://www.lpi.usra.edu/opag/Titan_Explorer_Public_Report.pdf), Foldout 4-1 (PDF page 111) and Figure 6-1 (PDF page 176).

Rebuild the transcribed proposal catalog and presets with
`python tools/build_neptune_titan_seeds.py`. This leaves the separately checked
JPL reference file intact. Tests require no internet or private ephemeris cache:
`python -m unittest test_neptune_titan_seeds test_historical_seeds`.
