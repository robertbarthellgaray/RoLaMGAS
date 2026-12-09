"""Transcribe proposal data and build editable, explicitly unvalidated app presets.

No source PDF is bundled. Intermediate epochs absent from a table are *analyst
guesses*, and published PF burns are not silently relabeled as midcourse DSMs.
Run from source: python tools/build_neptune_titan_seeds.py
"""
from pathlib import Path
import json,re,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ephemeris import jd,calendar,atomic_json
ROOT=Path(__file__).resolve().parents[1]
NEPTUNE='https://engineering.purdue.edu/AAC/wp-content/uploads/2012/09/Ballistic_Trajectories_to_Neptune-AAS-13-805.pdf'
TITAN='https://www.lpi.usra.edu/opag/Titan_Explorer_Public_Report.pdf'
CODES=dict(E='Earth',V='Venus',M='Mars',Me='Mercury',J='Jupiter',S='Saturn',U='Uranus',N='Neptune')
# Table 3, PDF p.10. Earth launch is absent from the source notation.
# source path, launch, launch Vinf, arrival Vinf, years, impulse km/s,
# impulse type, target-body/spacecraft resonance ratios (same-body legs).
NEPTUNE_ROWS=[
 ('N','2067-08-22',12.50,7.91,13.70,0.,None,[]),
 ('M*N','2035-05-02',14.50,8.16,13.43,.21,'PF',[]),
 ('JN','2032-03-23',10.,8.70,13.46,0.,None,[]),
 ('SN','2022-04-20',12.,8.71,12.96,0.,None,[]),
 ('M*JN','2031-02-07',8.50,9.37,13.67,.02,'PF',[]),
 ('JSN','2058-06-20',11.,8.31,13.41,0.,None,[]),
 ('VVE*N','2020-01-31',8.,11.31,14.55,2.89,'PF',[2]),
 ('VV*JN','2029-08-01',7.50,10.95,13.88,2.98,'PF',[]),
 ('VV*JN','2066-09-11',7.,11.02,14.80,1.50,'PF',[2]),
 ('VEE*N','2060-03-21',4.50,11.03,14.94,2.77,'PF',[]),
 ('VEE*N','2068-06-17',8.50,10.80,14.96,2.85,'PF',[3]),
 ('VE*JN','2029-09-20',4.50,10.21,14.30,2.23,'PF',[]),
 ('ME*JN','2067-07-08',6.50,10.56,14.41,1.20,'Mid',[]),
 ('VVV*JN','2028-07-12',6.50,11.62,14.60,2.15,'PF',[]),
 ('VVV*JN','2028-08-01',6.,12.08,14.73,1.97,'PF',[2,5]),
 ('VVE*JN','2042-07-29',6.50,9.66,14.73,.41,'PF',[]),
 ('VVE*JN','2028-01-24',7.,11.94,14.90,0.,None,[2]),
 ('VEEJN','2026-07-13',4.,14.27,14.79,0.,None,[]),
 ('VEEJN','2053-11-03',5.,11.65,14.69,0.,None,[2]),
 ('VEE*SN','2053-10-29',4.,11.76,14.91,2.562,'PF',[]),
 ('VEE*SN','2053-05-17',4.,12.36,14.97,2.939,'PF',[3]),
 ('MEE*JN','2065-04-19',6.50,13.29,14.76,2.749,'PF',[]),
 ('MEE*JN','2065-05-04',6.50,13.19,14.78,.693,'PF',[2]),
 ('*EJN','2053-03-23',7.24,11.96,14.85,1.48,'Lev',[3]),
 ('*EJN','2053-05-02',8.19,12.50,14.65,1.03,'Lev',[4]),
 ('*EJN','2028-04-18',8.81,12.72,14.69,1.38,'Lev',[5]),
]
TITAN_ROWS=[
 ('VEEJ','2015-02-01','2024-10-19',12.,6.9,0.),
 ('VVEE','2015-06-25','2024-01-28',14.9,8.3,0.),
 ('VEEJ','2015-07-20','2023-07-18',16.2,6.9,0.),
 ('VEE','2016-09-15','2026-01-13',13.8,8.4,.03),
 ('VVEE','2018-09-30','2028-01-02',14.7,8.5,.10),
 ('VEE','2019-11-09','2029-01-02',15.5,8.4,.06),
 ('VEME','2020-03-01','2031-07-28',15.1,7.,0.),
 ('VEEE','2021-11-08','2032-04-15',14.2,7.6,0.),
]


def parse(sequence):
    bodies=[];dsms=[]
    for token in re.findall(r'Me|dv|[EVMJSUN]',sequence):
        if token=='dv':dsms.append(len(bodies)-1)
        else:bodies.append(CODES[token])
    return bodies,dsms


def initial_days(bodies,total,resonances):
    defaults={('Earth','Venus'):160.,('Venus','Earth'):330.,('Venus','Venus'):400.,
        ('Earth','Earth'):730.5,('Earth','Mars'):200.,('Mars','Earth'):650.,
        ('Mars','Jupiter'):650.,('Earth','Jupiter'):700.,('Venus','Jupiter'):1000.,
        ('Jupiter','Saturn'):1000.}
    result=[];res=iter(resonances)
    for index,(a,b) in enumerate(zip(bodies[:-2],bodies[1:-1])):
        value=defaults.get((a,b),500.)
        if a=='Venus' and b=='Earth' and index>=2 and bodies[index-1]=='Venus':value=70.
        if a==b:
            ratio=next(res,None)
            if ratio is not None:value=ratio*(224.701 if a=='Venus' else 365.256363004)
        result.append(value)
    result.append(total-sum(result))
    if min(result)<=0:raise ValueError('Invalid inferred initialization')
    return result


def build():
    missions=[]
    for index,(path,launch,vl,va,years,burn,kind,resonances) in enumerate(NEPTUNE_ROWS,1):
        text='E'+path.replace('*','dv' if kind in ('Mid','Lev') else '')
        bodies,dsms=parse(text);total=years*365.25
        m=dict(id=f'hughes_2013_{index:02d}',name=f'Hughes Neptune {launch} {text}'+(' · '+','.join(f'{r}:1' for r in resonances) if resonances else ''),
            sequence=text,bodies=bodies,dsm_legs=dsms,launch_start=launch,launch_end=launch,
            c3=vl**2,launch_vinf_kms=vl,vinf=va,reported_duration_years=years,reference_dsm_total_kms=burn,
            reported_path=path,source_burn_kind=kind,source_resonances=resonances,
            planet_leg_days=initial_days(bodies,total,resonances),seed_eligible=True,seed_scope='matching_prefix',
            sources=[NEPTUNE],section='Table 3, PDF page 10',
            epoch_precision='Only launch day is published; arrival is inferred from flight years rounded to 0.01 yr. Source time scale unspecified; initialization uses TDB.',
            timing_basis='Intermediate leg durations are analyst initializations, not published encounter dates.',
            powered_flybys=kind=='PF',note='Analytic-ephemeris patched-conic study; JPL solutions require independent optimization and screening.')
        if kind=='PF':m['note']+=' Source PF impulse occurs three days after the marked flyby; this app preset instead permits a periapsis-powered flyby. Reported burn magnitude is not a validated cost for that different maneuver model.'
        if kind in ('Mid','Lev'):
            m['dsm_events']=[dict(leg_index=dsms[0],fraction=.5,magnitude_kms=burn,epoch_basis='Midcourse or aphelion initialization; no exact burn date published')]
        missions.append(m)
    for index,(path,launch,arrival,c3,vinf,burn) in enumerate(TITAN_ROWS,1):
        # Unknown DSM placement is an explicit initialization, not source data.
        text='E'+path+'S'
        if burn:text=text[:2]+'dv'+text[2:]
        bodies,dsms=parse(text);total=jd(arrival)-jd(launch)
        m=dict(id=f'titan_explorer_2007_{index:02d}',name=f'Titan Explorer {launch} {text}',sequence=text,bodies=bodies,dsm_legs=dsms,
            launch_start=launch,launch_end=launch,arrival_date=arrival,c3=c3,vinf=vinf,
            planet_leg_days=initial_days(bodies,total,[]),reference_dsm_total_kms=burn,
            seed_eligible=True,seed_scope='matching_prefix',sources=[TITAN],section='Figure 6-1, PDF page 176 / printed page 6-1',
            epoch_precision='Published launch/arrival calendar days; no intermediate encounter epochs. Source time scale unspecified; initialization uses TDB.',
            timing_basis='Intermediate leg durations are analyst initializations, not published encounter dates.',
            note='Titan aerocapture concept. This seed ends at a Saturn-center heliocentric arrival; target Titan separately with parent-centered gravity. Aerocapture and system operations are not reproduced.')
        if burn:
            m['dsm_events']=[dict(leg_index=dsms[0],fraction=.5,magnitude_kms=None,epoch_basis='Unlocated source DSM allocation; selected leg and midpoint are analyst guesses')]
            m['note']+=' The reported total DSM is an allocation without a burn epoch; the initialization does not assert its location.'
        if index==1:
            m['planet_leg_days']=[370.4405950896472,400.,730.5,700.,total-2200.940595089647]
            m['branch_hint']=[[1,True],[0,True],[1,True],[0,True],[0,True]]
            m['timing_basis']+=' JPL Earth/Venus departure-energy root computed at C3=12: 370.440595 days on M=1 low path. Full chain remains unverified.'
        missions.append(m)
    # Dated diagram is internally separate from the September baseline. Never
    # attach September 30 C3 or daily flyby altitudes to the August 26 drawing.
    dates=['2018-08-26','2019-03-04','2020-04-19','2020-06-09','2024-06-11','2028-01-02']
    for index,(code,leg) in enumerate([('EVdvVEES',1),('EVVdvEES',2),('EVVEdvES',3)],1):
        bodies,dsms=parse(code)
        missions.append(dict(id=f'titan_explorer_foldout_{index}',name=f'Titan Explorer dated foldout · DSM initialization {index}',sequence=code,bodies=bodies,dsm_legs=dsms,
            dates=dates,c3=12.,c3_basis='Analyst working value only; foldout has no C3. The separate September window is not assigned to this drawing.',
            planet_leg_days=[jd(b)-jd(a) for a,b in zip(dates,dates[1:])],reference_dsm_total_kms=.12,
            dsm_events=[dict(leg_index=leg,fraction=.5,magnitude_kms=None,epoch_basis='Unlocated 120 m/s allocation; alternative midpoint initializations')],
            seed_eligible=True,seed_scope='matching_prefix',sources=[TITAN],section='Foldout 4-1A/C, PDF page 111 / printed page 4-5',
            epoch_precision='Diagram calendar days; source time scale unspecified; initialization uses TDB.',
            timing_basis='Published diagram dates; DSM placement inferred only.',
            note='Foldout launch is August 26, whereas baseline prose and Figure 6-1 specify September. Retained as a separate dated initialization, not silently corrected. Saturn-center endpoint approximates the Titan arrival for initial interplanetary search only.'))
    for m in missions:
        m['reference_kind']='Published proposal / reusable numerical initialization; not a flown mission'
        period={'Venus':224.701,'Mars':686.98,'Jupiter':4332.589,'Saturn':10759.22,'Neptune':60182.}.get(m['bodies'][1])
        m['launch_repeat_days']=1/abs(1/365.256363004-1/period) if period else 365.256363004
        m['reuse_note']='Approximate first-encounter synodic launch phase and relative leg cadence are transported inside user bounds. Later planets are independently re-solved; no annual feasibility or published future opportunity is implied. Matching prefixes can initialize intermediate destinations.'
    catalog=dict(schema_version=1,kind='Proposal search initializations, not independently reproduced or automatically accepted missions',missions=missions,
        constraints=dict(neptune=dict(max_flight_years=15,minimum_altitude_km=dict(Venus=300,Earth=300,Mars=200,Jupiter=100000,Saturn=50000,Uranus=50000)),
        titan=dict(baseline_launch_window=['2018-09-04','2018-09-30'],nominal_launch_mass_kg=4870,max_dsm_allocation_kms=.120)),
        source_notes=['Neptune source path strings omit launch Earth. Launch C3 is launch Vinf squared, not launch impulsive delta-v squared.',
        'PF means a source post-encounter impulse, Mid a midcourse impulse and Lev an aphelion leveraging impulse; these are not interchangeable.',
        'Neptune rounded years and Titan endpoint-only schedules do not provide exact flyby dates. All inferred leg durations are labeled.',
        'Neptune study found no Uranus-to-Neptune routes under its 2020–2070 launch and <=15-year-flight constraints; this is not a universal ban.'])
    atomic_json(ROOT/'departure_seeds/neptune_titan_proposals.json',catalog)
    from mission_search import normalize,load_database,resolve_route
    from search_options import export_options
    db=load_database()
    for m in missions:
        route=resolve_route(m['sequence'],db);launch=(m.get('dates') or [m['launch_start']])[0]
        arrival=m.get('arrival_date') or (m.get('dates') or [None])[-1]
        if not arrival:arrival=calendar(jd(launch)+sum(m['planet_leg_days']))[:10]
        burn=m.get('reference_dsm_total_kms',0.);powered=m.get('powered_flybys',False)
        settings=dict(target=m['bodies'][-1],sequences=[m['sequence']],launch_start=launch,launch_end=launch+'T23:59:59',
            min_c3=max(0,m['c3']*.65),max_c3=min(250,max(25,m['c3']*1.25+3)),max_years=max(10,sum(m['planet_leg_days'])/365.25+.05),
            arrival_date=arrival,arrival_tolerance_days=3,max_arrival_vinf_kms=m.get('vinf',15)*1.3,
            powered_flybys=powered,max_dsm_kms=max(.7,burn*1.25+.05),max_single_dsm_kms=max(.7,burn*1.25+.05) if not powered else .7,
            max_powered_flyby_kms=max(.2,burn*1.25+.01) if powered else .2,
            minimum_altitude_km=catalog['constraints']['neptune']['minimum_altitude_km'] if m['bodies'][-1]=='Neptune' else dict(Venus=200,Earth=200),
            max_venus_c3=None if m['bodies'][-1]=='Neptune' else 30,
            route_overrides={m['sequence']:dict(leg_days=route['leg_days'],branch_options=route['branch_options'])})
        if m.get('dates'):settings['event_windows']=[[calendar(jd(d)-2)[:19],calendar(jd(d)+2)[:19]] for d in m['dates']]
        config=export_options(normalize(settings))['document']['settings']
        mode='powered-flyby approximation of source PF' if m.get('source_burn_kind')=='PF' else 'initial guess'
        config['display_name']=m['name']+' ['+m['sequence']+'] · '+mode
        config['source_reference_note']='Paper path '+m.get('reported_path',m['sequence'])+' maps to app sequence '+m['sequence']+'. '+m.get('timing_basis','')+' '+m.get('note','')
        atomic_json(ROOT/'examples'/('proposal_'+m['id']+'.json'),config)
    print(f'{len(missions)} labeled initializations and editable presets written; none marked as passing.')


if __name__=='__main__':build()
