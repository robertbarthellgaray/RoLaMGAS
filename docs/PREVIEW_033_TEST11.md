# RoLaMGAS 0.3.3-test11

## Jupiter via a lunar assist and a solar burn

Open **Search Jupiter.json** with **Import options / website trajectory**, then start a chemical search. The preset covers 2030-01-01 through 2040-01-01, caps C3 at 30 km²/s², limits a single burn to 700 m/s and allows five years to Jupiter. You can also type the sequences under **Additional sequences**.

| Sequence | Order | Where the Moon fits |
| --- | --- | --- |
| EdvEJ | Earth, burn, Earth, Jupiter | Control case |
| EModvEJ | Earth, Moon, burn, Earth, Jupiter | On departure from Earth |
| EdvMoEJ | Earth, burn, Moon, Earth, Jupiter | Before the Earth return |
| EdvEMoJ | Earth, burn, Earth, Moon, Jupiter | After the Earth return |

The local Earth and Moon events must fit within the selected separation limit of up to 48 hours. The burn divides the solar loop into two coasts of roughly a year each. Their exact lengths are free. For a specific schedule, use a single sequence and supply the event windows in the order in the table. The original EMoEJ still means a coupled Moon and Earth return after an initial solar cruise.

### Reading the comparison

Open **Compare Jupiter.html** in a browser. Select a point to inspect dates and costs. The **Jupiter routes** folder contains 37 importable JSON files and an index in **Jupiter.csv**. The comparison includes six EdvEJ controls and 31 lunar routes. One lunar case is fractionally over C3 30 and falls outside the preset.

For December 2039, the early flyby on 2039-12-09 raises the spacecraft’s Earth-relative orbital energy expressed as C3 from 26.46 to 28.18 km²/s². The solar burn on 2040-12-02 costs 482.7 m/s. The spacecraft returns to Earth on 2042-01-31 and reaches Jupiter on 2044-06-06. A nearby optimized EdvEJ has C3 28.66, a 484.9 m/s burn and arrival on 2044-06-01.

### Model and limits

The app replays compatible saved controls with JPL vectors. **Find better seeds** tries additional launch seasons from EdvEJ. The search uses the existing burn and departure direction to estimate the lunar alignment, then fits the timing, lunar encounter and impulse. A new solution must pass the normal limits and an independent two-body arc replay.

The Moon is moving and the spacecraft follows an unpowered hyperbola inside its sphere of influence. The return variants track Earth periapsis on the correct side of the Moon. The early variant starts at a 200 km Earth parking orbit by default and screens the later Earth gravity assist for turn and speed. Other variants estimate launch C3 using the Sun-centered departure velocity relative to Earth. The comparison is approximate. Finite launch and flyby targeting, n-body corrections and Jupiter orbit insertion can change the overall cost.

The application is a local preview. Public data and the community validator have been updated separately.
