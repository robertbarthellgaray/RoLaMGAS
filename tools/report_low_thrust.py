"""Replay saved controls at finer steps; write research report and mission timeline."""
from pathlib import Path
from dataclasses import asdict
import csv,html,json,sys
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from ephemeris import AU,DAY,MU_SUN,atomic_json
from low_thrust import ElectricVehicle,initial_state,_propagate,integrate_adaptive

SOURCES={
 'bepi_flight_2019':'https://www.issfd.org/ISSFD_2019/ISSFD_2019_AIAC18_Budnik-Frank.pdf',
 'bepi_ops_2019':'https://electricrocket.org/2019/305.pdf',
 'bepi_t6':'https://resilience.esa.int/archives/projects/t6-ion-propulsion-system-predevelopment-activities-alphabus',
 'bepi_timeline':'https://www.esa.int/media/bepicolombo-journey-timeline',
 'dawn_propulsion':'https://science.nasa.gov/mission/dawn/technology/ion-propulsion/',
 'dawn_events':'https://science.nasa.gov/mission/dawn/toolkit/quick-facts/',
 'dawn_departure':'https://sbnarchive.psi.edu/pds4/dawn/grand/dawn-grand-ancillary_1.0/document/Dawn_GRaND_archive_description.pdf',
 'uop_2026':'https://ntrs.nasa.gov/citations/20260004996',
 'uop_manuscript':'https://ntrs.nasa.gov/api/citations/20260004996/downloads/SimonUranusSTI.pdf',
 'uop_figure':'https://content.cld.iop.org/journals/2632-3338/7/6/143/revision2/psjae680cf1_lr.jpg'}

def main():
    out=ROOT/'studies/low_thrust_prototype';b=json.loads((out/'boundaries.json').read_text());c=json.loads((out/'broad_controls.json').read_text());r=json.loads((out/'broad_report.json').read_text())
    v=ElectricVehicle(**r['vehicle']);start=np.array(b['start_state_km_kms']);target=np.array(b['target_state_km_kms']);edges=np.array(c['edges_days']);controls=np.array(c['controls'])
    _,h=integrate_adaptive(start,edges,controls,v);truth=h[-1];checks=[]
    for step in [1.,.5,.25,.125]:
        y,_,_=_propagate(initial_state(start,v),edges,controls,v.vector(),step,MU_SUN*DAY**2/AU**3)
        checks.append(dict(step_days=step,position_difference_from_dop853_km=float(np.linalg.norm(y[:3]*AU-truth[:3])),velocity_difference_from_dop853_mps=float(np.linalg.norm(y[3:6]*AU/DAY-truth[3:6])*1000)))
    assert checks[-1]['position_difference_from_dop853_km']<.02
    assert checks[-1]['position_difference_from_dop853_km']<checks[-2]['position_difference_from_dop853_km']/10
    atomic_json(out/'mesh_replay.json',dict(note='Same saved controls, no reoptimization. Agreement is numerical verification, not physical model accuracy.',checks=checks))
    atomic_json(out/'sources.json',SOURCES)
    # Table 1 is a 2019 baseline, not the final flown history. Duplicate arc #6
    # and truncated year in the paper are preserved in the notes, not silently
    # treated as exact flight commands.
    windows=[('2018-12-17','2019-02-19'),('2019-09-21','2019-11-26'),('2021-06-20','2021-07-01'),('2021-08-17','2021-08-25'),('2021-10-09','2021-10-10'),('2021-12-10','2021-12-16'),('2022-02-07','2022-02-25'),('2022-06-30','2022-07-03'),('2022-08-20','2022-08-25'),('2022-12-01','2023-01-03'),('2023-03-22','2023-05-07'),('2023-08-10','2023-09-14'),('2023-12-17','2024-01-02'),('2024-01-19','2024-02-18'),('2024-04-24','2024-06-12'),('2024-09-12','2024-09-25'),('2024-10-13','2024-10-25'),('2025-01-17','2025-02-17'),('2025-02-26','2025-04-02'),('2025-04-22','2025-07-04'),('2025-08-13','2025-09-27')]
    with (out/'bepi_2019_planned_windows.csv').open('w',newline='') as f:
        w=csv.writer(f);w.writerow(['start_date','end_date','status','source','note'])
        for i,(a,z) in enumerate(windows):w.writerow([a,z,'2019 baseline plan; not flown telemetry',SOURCES['bepi_flight_2019'],'Date-only; source repeats arc #6 and truncates end year to 202 for Feb 2022' if i==6 else 'Date-only boundaries'])
    import matplotlib;matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import matplotlib.dates as dates
    from datetime import datetime
    fig,axes=plt.subplots(3,1,figsize=(14,9));fig.suptitle('Electric propulsion reference timelines — different missions, different time scales')
    def num(s):return dates.date2num(datetime.fromisoformat(s))
    def marker(ax,date,text,y=.12):
        x=num(date);ax.plot(x,y,'o',ms=4);ax.annotate(text,(x,y),xytext=(0,12),textcoords='offset points',rotation=35,fontsize=8)
    ax=axes[0]
    for a,z in windows:ax.broken_barh([(num(a),num(z)-num(a))],(.4,.2),facecolors='darkorange')
    for date,label in [('2018-10-20','Launch'),('2020-04-10','Earth'),('2020-10-15','Venus 1'),('2021-08-10','Venus 2'),('2021-10-02','Mercury 1'),('2022-06-23','M2'),('2023-06-20','M3'),('2024-09-05','M4'),('2024-12-02','M5'),('2025-01-09','M6'),('2025-12-04','Planned arrival')]:marker(ax,date,label)
    ax.set_title('BepiColombo: 2019 baseline plan only; orange = planned SEP windows (later schedule changed)',fontsize=10);ax.set_xlim(num('2018-08-01'),num('2026-05-01'))
    ax=axes[1]
    for date,label in [('2007-09-27','Launch'),('2009-02-17','Mars'),('2011-07-16','Vesta arrival'),('2012-09-05','Vesta departure'),('2015-03-06','Ceres arrival')]:marker(ax,date,label)
    ax.text(.02,.70,'Long thrust campaigns spiral outward and match asteroid velocity; exact on/off windows not reconstructed here.',transform=ax.transAxes,fontsize=10)
    ax.set_title('Dawn: actual encounter dates; no invented firing schedule',fontsize=10);ax.set_xlim(num('2007-06-01'),num('2015-12-01'))
    ax=axes[2]
    ax.broken_barh([(num('2035-10-14'),num('2040-01-10')-num('2035-10-14'))],(.4,.2),facecolors='orange',alpha=.35)
    for date,label in [('2035-10-14','Launch'),('2036-10-24','Earth 1'),('2039-08-23','Earth 2'),('2040-01-10','SEP cutoff'),('2049-07-17','Uranus arrival')]:marker(ax,date,label)
    ax.text(.43,.7,'Coast to Uranus',transform=ax.transAxes,fontsize=11)
    ax.set_title('UOP 2026 concept: shaded = SEP-stage phase, not continuous firing; individual on/off dates unavailable',fontsize=10);ax.set_xlim(num('2035-03-01'),num('2050-01-01'))
    for ax in axes:ax.set_ylim(0,1.2);ax.set_yticks([]);ax.xaxis_date();ax.xaxis.set_major_formatter(dates.DateFormatter('%Y'));ax.grid(axis='x',alpha=.2)
    fig.tight_layout();fig.savefig(out/'mission_timelines.png',dpi=160);plt.close(fig)
    reports={name:json.loads((out/(name+'_report.json')).read_text()) for name in ['coast','planned','broad']}
    table=''.join('<tr><td>'+name+'</td><td>'+str(q['feasible'])+'</td><td>'+f"{q['position_error_km']:,.3f}"+'</td><td>'+f"{q['velocity_error_mps']:,.6f}"+'</td><td>'+f"{1000*q['integrated_thrust_delta_v_kms']:.3f}"+'</td><td>'+f"{q['propellant_kg']:.3f}"+'</td></tr>' for name,q in reports.items())
    links=''.join('<li><a href="'+html.escape(url)+'">'+html.escape(key)+'</a></li>' for key,url in SOURCES.items())
    doc='''<!doctype html><html lang="en"><meta charset="utf-8"><title>RoLaMGAS electric propulsion research</title>
<style>body{font:18px/1.55 system-ui;background:#171717;color:#eee;max-width:1100px;margin:40px auto;padding:0 24px}a{color:#8edbd0}img{width:100%;background:white}table{border-collapse:collapse;width:100%;font-size:15px}td,th{padding:8px;border:1px solid #555;text-align:left}code,pre{background:#292929}pre{padding:15px;white-space:pre-wrap}h2{margin-top:2em}.note{color:#ffd78d}</style>
<h1>Finite-thrust solar electric propulsion: first numerical experiment</h1><p>Local research prototype, 30 November 2026. This is a Bepi-inspired, fixed-date Venus–Venus cruise, not a reconstructed spacecraft flight or a released v0.3.0 feature.</p>
<h2>What the historical designs teach us</h2>
<p><b>BepiColombo:</b> the early design stays near Earth's orbit, using two long thrust arcs to phase an Earth return. Earth and Venus assists lower heliocentric energy; repeated Mercury encounters shrink aphelion. The 2019 plan lists two roughly two-month early arcs, then shorter arcs between assists. Its planned arrival and later windows changed; the timeline below deliberately uses the 2019 plan throughout. <a href="'''+SOURCES['bepi_flight_2019']+'''">Flight-dynamics paper, Fig. 3 and Table 1</a>.</p>
<p>The operations paper describes nominal 75–250 mN thrust, up to 11 kW demand, weekly navigation interruptions, and thermal array off-pointing near the Sun. Those constraints make a simple inverse-square power law insufficient for a flight reconstruction. <a href="'''+SOURCES['bepi_ops_2019']+'''">ESA operations paper</a>. The separate <a href="'''+SOURCES['bepi_t6']+'''">T6 qualification reference</a> supports an Isp around 4,000 s, not an exact throttle map.</p>
<p><b>Dawn:</b> long low-thrust campaigns expand the orbit and match velocity with Vesta and Ceres; Mars supplies an intermediate assist. Its engine operated one at a time, up to 91 mN, with 425 kg xenon carried. This is a rendezvous trajectory problem, rather than ballistic flyby chaining. <a href="'''+SOURCES['dawn_propulsion']+'''">NASA propulsion description</a>; <a href="'''+SOURCES['dawn_events']+'''">encounter dates</a>.</p>
<p><b>UOP SEP concept:</b> the supplied figure gives launch 2035-10-14, Earth returns 2036-10-24 and 2039-08-23, SEP cutoff 2040-01-10, Uranus arrival 2049-07-17. The SEP stage boosts the spacecraft in the inner system, followed by a long coast. The paper discusses a 35 kW end-of-life array at 1 AU and a separable stage; power becomes limiting around 4 AU. Exact individual firing intervals are not supplied by that figure. <a href="'''+SOURCES['uop_manuscript']+'''">Accepted manuscript</a>; <a href="'''+SOURCES['uop_figure']+'''">published figure</a>.</p>
<img src="mission_timelines.png" alt="Reference mission timelines">
<h2>What was actually solved</h2>
<p>The prior ballistic seed has Venus V-infinity speed gaps of 274.764 and 185.693 m/s. Those are diagnostics, not electric delta-v requirements. We changed the Venus–Venus boundary asymptotes to equal speeds at each encounter, adjusting the second incoming direction to allow a safe, unpowered turn. The neighboring ballistic legs provide asymptote seeds only; the whole Bepi sequence is not being certified.</p>
<p>Two-body hyperbolas define finite Venus sphere-of-influence exit and entry states. JPL geometric Sun-centered ECLIPJ2000 states supply the planet translation at those actual patch epochs. Venus periapsis altitudes are 10,703.7 and 562.9 km. The 297.677-day Sun-centered arc must join both boundary positions and velocities, with seven-day coasts at either end. No instantaneous junction correction is applied.</p>
<p>Assumed vehicle: 4,000 kg initial mass at Venus 1, 3,500 kg minimum mass, 0.25 N hardware cap, 4,000 s Isp, 62% efficiency, 10 kW solar array at 1 AU, 11 kW array power cap, 500 W bus load, 500 W minimum available EP power, 90% averaged duty cycle. These are a declared surrogate, not BepiColombo's actual state or full engineering model.</p>
<pre>r_dot = v
v_dot = -mu_sun r / |r|^3 + T / m
m_dot = -|T| / (g0 Isp)
P_EP = max(0, min(P_1AU / r_AU^2, P_array_cap) - P_bus)
T_capacity = duty * min(T_hardware, 2 efficiency P_EP / (g0 Isp))
T = T_capacity * u,  |u| &lt;= 1
T = 0 if available EP power is below the minimum or a coast window applies</pre>
<p>Controls are inertial vectors constant over each segment. SLSQP varies these vectors to minimize xenon while enforcing six endpoint equalities, throttle bounds, minimum mass and solar clearance. RK4 supplies fast evaluations; a separately stepped adaptive DOP853 propagation checks the saved controls.</p>
<table><tr><th>Case</th><th>Endpoint matched?</th><th>Position error km</th><th>Velocity error m/s</th><th>Thrust delta-v m/s</th><th>Xenon kg</th></tr>'''+table+'''</table>
<p class="note">The flexible-window solution meets endpoint tolerances but reached the optimizer iteration limit: it is a feasible local result within this model, not a proven minimum-fuel solution. The eleven-day June 2021 case did not find a connection. Its failure is not proof of infeasibility, and it is not a test of the flown Bepi trajectory.</p>
<img src="venus_sep_experiment.png" alt="Trajectory, thrust, mass, and accumulated delta-v comparison">
<h2>Verification and limits</h2>
<p>Eight tests cover analytic mass loss and the rocket equation, coast agreement with Kepler propagation, hardware/power caps, exact coast boundaries, input validation, RK4 step convergence, and optimizer recovery of an independently generated endpoint. The saved solution was also replayed at 1, 0.5, 0.25 and 0.125-day RK4 steps against DOP853; see <a href="mesh_replay.json">mesh_replay.json</a>. Numerical closure is not physical navigation accuracy.</p>
<p>Not modeled yet: actual throttle/Isp tables, minimum stable throttle and engine switching, attitude/gimbal constraints, eclipses, detailed thermal geometry, navigation margins, solar radiation pressure, n-body perturbations, other-body collision audit, or a fit to spacecraft telemetry. Commands below stable engine throttle represent an ideal averaged control, not a validated firing command schedule. Planetary flyby patches have unpowered geometry, but the surrounding complete mission has not been optimized.</p>
<h2>Run it without AI</h2><pre>python tools/audit_bepicolombo.py
python tools/study_low_thrust.py --case all --segment-days 3 --maxiter 200
python tools/report_low_thrust.py
python -m unittest test_low_thrust -v

# Generic, offline run from explicit boundary states and a vehicle definition:
python tools/run_low_thrust.py --config studies/low_thrust_prototype/example_config.json --output studies/my_sep_arc</pre>
<p>The audit and study cache JPL requests on first use. The generic runner makes no network requests. All optimization and propagation run locally on the CPU. Ctrl+C stops the command. No research candidate or trajectory is automatically uploaded.</p>
<p>The saved broad result used 20-day control segments, 0.25-day RK4 steps, and 180 optimizer iterations. The restricted-window case used 3-day segments and 100 iterations. To reproduce each saved setup, run those cases separately with the corresponding options. The example configuration uses the broad setup; changing windows, vehicle mass or power produces a new experiment.</p>
<h2>Path toward an app feature</h2><p>Use loose Lambert screening only to propose seeds. Introduce flyby dates, asymptotes and periapsis geometry as shared variables, then solve neighboring low-thrust arcs jointly with mass carried forward and no junction impulse. Add throttle maps, thrust/coast schedules and global multiple shooting for long or sensitive arcs. The GUI can then expose spacecraft mass, xenon, power, engine and allowed firing periods, with separate statuses for ballistic screening, low-thrust endpoint closure, and higher-fidelity validation. This prototype is the numerical foundation; it has not been wired into search, Celestia export, sharing, or a release.</p>
<h2>Saved files</h2><p><a href="broad_trajectory.csv">Matched trajectory CSV</a> · <a href="broad_thrust_schedule.csv">Control schedule CSV</a> · <a href="broad_report.json">Numerical report</a> · <a href="example_config.json">Editable configuration</a> · <a href="bepi_2019_planned_windows.csv">2019 planned thrust windows</a></p>
<h2>Sources</h2><ul>'''+links+'''</ul></html>'''
    (out/'REPORT.html').write_text(doc,encoding='utf-8')
    print(json.dumps(checks,indent=2),flush=True);print('Saved',out/'REPORT.html',flush=True)

if __name__=='__main__':main()
