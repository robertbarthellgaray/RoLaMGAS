/* Finite-thrust sidebar and inspector in the shared mission workspace. */
(() => {
let catalog=null,job=null,timer=null,started=null,scaledVehicle=null,selectedCase=null,initialized=false,referenceManual=false;
const field=id=>document.getElementById(id);
const chemicalInclinationHelp=field('arrivalInclinationBox').querySelector('.hint').textContent;
const planets=['Mercury','Venus','Earth','Mars','Jupiter','Saturn','Uranus','Neptune'];
let objectTarget=null;
function destination(){return field('electricDestination').value==='__horizons__'?(objectTarget?.name||'__unresolved__'):field('electricDestination').value;}
function objectVisibility(){field('electricObjectControls').hidden=field('electricDestination').value!=='__horizons__';}
async function resolveObject(){
 const button=field('electricResolveObject');button.disabled=true;objectTarget=null;field('electricObjectChoices').replaceChildren();field('electricObjectInfo').textContent='Resolving with JPL Horizons…';
 try{const d=await api('/api/resolve',{query:field('electricObjectName').value,epoch:field('epLaunchStart').value});
  if(d.ambiguous){field('electricObjectInfo').textContent='Choose the intended Horizons identity:';for(const c of d.choices){const b=document.createElement('button');b.type='button';b.textContent=c.name+' · '+c.designation;b.onclick=()=>{field('electricObjectName').value=c.designation;resolveObject();};field('electricObjectChoices').append(b);}return;}
  if(d.kind==='natural_satellite'||d.parent_body)throw Error(d.model_limitation||'Search the parent body, then use Target a moon on an arrival.');
  objectTarget=d;field('electricObjectInfo').textContent=d.name+' · Horizons '+d.id+'. Repository gas-giant routes are tried first. The powered trajectory must independently connect; its source route’s passing status is not inherited.';missionOptions(null);applyAutomaticReference();
 }catch(e){field('electricObjectInfo').textContent=e.message;}finally{button.disabled=false;}
}
function routeFamily(p){const b=p.events.map(e=>e.body);if(b.length===2)return 'direct';if(b.length===3&&b[0]==='Earth'&&b[1]==='Earth')return 'EEX';if(b.length===4&&b.slice(0,3).every(x=>x==='Earth'))return 'EEEX';if(b.length===3&&b[0]==='Earth'&&b[1]==='Jupiter')return 'EJX';if(b.length===4&&b[0]==='Earth'&&b[1]==='Earth'&&b[2]==='Jupiter')return 'EEJX';return 'other';}
function missionOptions(preferred,choose=false){
  const target=destination(),family=field('electricFamily').value;
  const available=catalog.missions.filter(p=>(!target||p.events.at(-1).body===target)&&(!family||routeFamily(p)===family));
  const select=field('electricMission'),search=field('electricMode').value==='search';select.replaceChildren(new Option(search?(objectTarget&&field('electricDestination').value==='__horizons__'?`Automatic · repository giant-assist routes first · ${available.filter(p=>p.warm_plan).length} electric seeds`:`Automatic · ${available.filter(p=>p.warm_plan).length} connected seeds`):'Selected candidate',search?'automatic':'selected'));
  for(const [connected,label]of [[true,'Connected examples — independently checked on replay'],[false,'Experimental seeds — may not converge']]){
    const group=document.createElement('optgroup');group.label=label;
    for(const p of available.filter(p=>!!p.warm_plan===connected))group.append(new Option(p.name,p.id));
    if(group.children.length)select.append(group);
  }
  select.value=available.some(p=>p.id===preferred)?preferred:search?'automatic':choose&&available.length?(available.find(p=>p.warm_plan)||available[0]).id:'selected';
  if(choose)missionChanged();
}
function reportTable(target,headings,rows){
  target.replaceChildren();if(!rows.length)return;
  const table=document.createElement('table'),header=table.createTHead().insertRow();
  for(const label of headings){const th=document.createElement('th');th.textContent=label;header.append(th);}
  const body=table.createTBody();for(const row of rows){const tr=body.insertRow();for(const value of row)tr.insertCell().textContent=value;}
  target.append(table);
}
function epoch(q,prefix=''){const date=q[prefix+'calendar_tdb'],jd=q[prefix+'jd_tdb'];return date?`${date} · JD ${Number(jd).toFixed(9)}`:jd?`JD ${Number(jd).toFixed(9)} TDB`:'Pending replay';}
function showReport(result){
  const report=result.report;
  reportTable(field('electricResults'),['Leg','Cruise start','Cruise end','Endpoint','Position error km','Velocity error m/s','Xenon kg','Thrust Δv m/s'],(report?.legs||result.reports||[]).map(q=>[`${q.index+1}: ${q.from_body} → ${q.to_body}`,epoch(q,'start_'),epoch(q,'end_'),q.feasible?'Matched':'Not connected',q.position_error_km.toFixed(3),q.velocity_error_mps.toFixed(4),q.propellant_kg.toFixed(2),(q.integrated_thrust_delta_v_kms*1000).toFixed(2)]));
  const encounters=(report?.events||[]).filter(q=>q.event.includes('periapsis'));
  reportTable(field('electricItinerary'),['Encounter','Body','Calendar TDB','JD TDB','Altitude km'],encounters.map(q=>[q.event,q.body,q.calendar_tdb,Number(q.jd_tdb).toFixed(9),q.altitude_km==null?'—':Number(q.altitude_km).toFixed(1)]));
  const timeline=report?.propulsion_timeline||[];field('electricTimelineBox').hidden=!timeline.length;
  reportTable(field('electricTimeline'),['Leg','Engine','Start · calendar / JD TDB','End · calendar / JD TDB','Days','Reason'],timeline.map(q=>[q.leg,q.engine_state,epoch(q,'start_'),epoch(q,'end_'),q.duration_days.toFixed(4),q.reason]));
}
function number(id){const value=Number(field(id).value);if(!Number.isFinite(value)||field(id).value==='')throw Error('Enter a finite value for '+id);return value;}
function setVehicle(key,override=null){const v=override||catalog.vehicles[key].vehicle;scaledVehicle=override;field('electricVehicle').value=key;for(const [id,value] of Object.entries({epMass:v.initial_mass_kg,epXenon:v.initial_mass_kg-v.minimum_mass_kg,epThrust:1000*v.thrust_limit_n,epIsp:v.isp_s,epPower:v.array_power_1au_w/1000,epConstantPower:(v.constant_power_w||0)/1000,epReactorStart:(v.reactor_start_days??-1e9)<=-1e8?'':v.reactor_start_days,epReactorStop:(v.reactor_stop_days??1e9)>=1e8?'':v.reactor_stop_days,epBusPower:v.bus_power_w/1000,epPowerCap:v.array_power_cap_w/1000,epEfficiency:v.efficiency,epDuty:v.duty_cycle,epSolarFloor:v.minimum_solar_radius_au}))field(id).value=value;if(!override)field('electricScalingNote').textContent='Wet mass and xenon are editable. Scaling the reference also scales thrust and all power levels to preserve acceleration and fuel fraction. Changing mass alone keeps the hardware fixed and requires a new solve.';}
function scaleVehicle(){try{const key=field('electricVehicle').value,v={...catalog.vehicles[key].vehicle},mass=number('epMass');if(mass<=0)throw Error('Enter a positive wet mass.');const factor=mass/v.initial_mass_kg;for(const key of catalog.mass_scaled_fields)v[key]*=factor;setVehicle(key,v);field('epAutoSize').checked=true;field('electricScalingNote').textContent=`Assumed hardware for ${mass.toLocaleString()} kg: ${((v.constant_power_w||0)/1000).toFixed(2)} kWe constant + ${(v.array_power_1au_w/1000).toFixed(2)} kW solar at 1 AU, ${(v.thrust_limit_n*1000).toFixed(1)} mN thrust cap, ${(v.initial_mass_kg-v.minimum_mass_kg).toFixed(1)} kg xenon allowance. Engines and power are sized with mass; engineering mass closure is not modeled.`;}catch(e){field('electricScalingNote').textContent=e.message;}}
function recommendedReference(){
  const recommended=catalog.recommended_vehicles?.[destination()];if(recommended)return recommended;
  if(field('electricDestination').value==='__horizons__')return 'flagship';
  const target=destination(),c3=field('epC3Mode').value==='exact'?Number(field('epInitialC3').value):(Number(field('epSearchC3Min').value)+Number(field('epSearchC3Max').value))/2;
  const matches=catalog.missions.filter(p=>p.warm_plan&&p.events.at(-1).body===target);
  matches.sort((a,b)=>Math.abs(Math.sqrt(a.launch_c3_km2_s2)-Math.sqrt(c3))-Math.abs(Math.sqrt(b.launch_c3_km2_s2)-Math.sqrt(c3)));
  return matches[0]?.vehicle_preset||'probe';
}
function applyAutomaticReference(){
  if(!catalog||!field('epAutoSize').checked||field('electricMode').value!=='search')return;
  if(!referenceManual)field('electricVehicle').value=recommendedReference();
  scaleVehicle();
}
function missionChanged(){
  const search=field('electricMode').value==='search',p=catalog.missions.find(q=>q.id===field('electricMission').value);
  if(search){applyAutomaticReference();field('epCutoff').value='';field('electricMissionNote').textContent=p?'Use this example only as an initial guess; solve again at the entered mass, C3 and dates.':'Choose relevant starting guesses automatically by destination, launch dates, launch energy and propulsion performance. Previous local connected results are reusable too.';return;}
  if(p){setVehicle(p.vehicle_preset,p.recommended_vehicle||null);field('epMethod').value=p.recommended_method||'joint';field('epCutoff').value=p.cutoff_jd_tdb?new Date((p.cutoff_jd_tdb-2440587.5)*86400000).toISOString().slice(0,10):'';field('electricMissionNote').textContent=(p.warm_plan?'Previously connected example; this run independently checks the stored controls. ':'Experimental starting guess; a connected trajectory has not yet been demonstrated. ')+p.notes;}
  else{field('epCutoff').value='';field('electricMissionNote').textContent=state.card?`${state.card.sequence} · ${state.selected}. Constructs a new unpowered-flyby variant; the original candidate is preserved.`:'Open a trajectory in the candidate inspector, or choose a bundled mission study.';}
}
async function loadCatalog(){catalog=await api('/api/electric/presets');const old=field('electricMission').value,destination=field('electricDestination').value||'Jupiter',vehicle=field('electricVehicle').value;field('electricDestination').replaceChildren(new Option('All planets',''));for(const planet of planets)field('electricDestination').add(new Option(planet,planet));field('electricDestination').add(new Option('Horizons object / dwarf planet','__horizons__'));field('electricDestination').value=destination;missionOptions(old);field('electricVehicle').replaceChildren();for(const [key,p]of Object.entries(catalog.vehicles))field('electricVehicle').add(new Option(p.label,key));if(catalog.vehicles[vehicle])field('electricVehicle').value=vehicle;field('electricJobs').replaceChildren(new Option('Choose a saved study',''));for(const p of catalog.jobs)field('electricJobs').add(new Option(p.label,JSON.stringify(p)));}
async function open(selected=false){try{if(!catalog)await loadCatalog();const first=!initialized;if(!initialized){field('electricVehicle').value=recommendedReference();applyAutomaticReference();initialized=true;}switchMode('electric');if(selected){field('electricMode').value='single';field('electricDestination').value='';field('electricFamily').value='';missionOptions('selected');field('detail').close();}searchVisibility();if(first||selected)missionChanged();}catch(e){message(e.message,true);}}
function selectedCutoff(){const value=field('epCutoff').value;if(!value)return null;const p=catalog.missions.find(q=>q.id===field('electricMission').value);if(p?.cutoff_jd_tdb&&new Date((p.cutoff_jd_tdb-2440587.5)*86400000).toISOString().slice(0,10)===value)return p.cutoff_jd_tdb;return Date.parse(value+'T00:00:00Z')/86400000+2440587.5;}
function options(){applyAutomaticReference();const key=field('electricVehicle').value,v={...(scaledVehicle||catalog.vehicles[key].vehicle)};Object.assign(v,{initial_mass_kg:number('epMass'),minimum_mass_kg:number('epMass')-number('epXenon'),thrust_limit_n:number('epThrust')/1000,isp_s:number('epIsp'),array_power_1au_w:number('epPower')*1000,constant_power_w:number('epConstantPower')*1000,reactor_start_days:field('epReactorStart').value===''?-1e9:number('epReactorStart'),reactor_stop_days:field('epReactorStop').value===''?1e9:number('epReactorStop'),bus_power_w:number('epBusPower')*1000,array_power_cap_w:number('epPowerCap')*1000,efficiency:number('epEfficiency'),duty_cycle:number('epDuty'),minimum_solar_radius_au:number('epSolarFloor')});return {compute_backend:field('epComputeBackend').value,cpu_workers:number('epCpuWorkers'),method:field('epMethod').value,vehicle_preset:key,vehicle:v,segment_days:number('epSegment'),step_days:number('epStep'),maxiter:number('epIterations'),coast_days:number('epCoast'),cutoff_jd_tdb:selectedCutoff()};}
function c3Visibility(){const exact=field('epC3Mode').value==='exact';field('epExactC3Box').hidden=!exact;field('epC3MinBox').hidden=exact;field('epC3MaxBox').hidden=exact;}
function searchVisibility(){const search=field('electricMode').value==='search';field('electricSearchInputs').hidden=!search;field('startElectric').textContent=search?'Search electric trajectories':'Solve electric trajectory';field('epCutoff').disabled=search;field('epMethod').disabled=search;field('electricSeedOptions').open=!search;c3Visibility();}
function searchOptions(){const target=destination();if(target==='__unresolved__')throw Error('Resolve and confirm the Horizons destination first.');if(!target)throw Error('Choose one destination planet for the launch-window search.');const family=field('electricFamily').value,seed=field('electricMission').value;const result={target,arrival_goal:field('epArrivalGoal').value,max_capture_dv_kms:number('epCaptureBudget')/1000,target_object:field('electricDestination').value==='__horizons__'?objectTarget:null,arrival_altitude_km:number('electricObjectAltitude'),launch_start:field('epLaunchStart').value,launch_end:field('epLaunchEnd').value,compute_backend:field('epComputeBackend').value,cpu_workers:number('epCpuWorkers'),launch_step_days:number('epLaunchStep'),max_attempts:number('epSearchAttempts'),search_iterations:number('epSearchIterations'),polish_iterations:number('epSearchPolish'),wet_mass_kg:number('epMass'),xenon_mass_kg:number('epXenon'),spacecraft_mode:field('epAutoSize').checked?'scaled_reference':'fixed_hardware',reference_vehicle:field('electricVehicle').value,max_flight_years:number('epSearchYears'),max_arrival_vinf_kms:number('epSearchVinf'),objective:field('epSearchRank').value,families:family?[family]:[],seed_id:['automatic','selected'].includes(seed)?null:seed};if(field('epC3Mode').value==='exact')result.launch_c3=number('epInitialC3');else Object.assign(result,{minimum_c3:number('epSearchC3Min'),maximum_c3:number('epSearchC3Max')});return result;}
async function start(){try{const search=field('electricMode').value==='search',selected=field('electricMission').value==='selected';if(!search&&selected&&!state.card)throw Error('Open a chemical candidate first or choose an example.');const request={options:options()};if(search)request.search=searchOptions();else if(selected)Object.assign(request,{run:state.run,candidate:state.selected});else request.preset=field('electricMission').value;field('startElectric').disabled=true;field('electricStatus').textContent='Starting local electric solver…';job=await api('/api/electric/start',request);selectedCase=null;try{sessionStorage.setItem('rolamgas-electric-job',JSON.stringify(job));}catch{}await refreshRuns();await openRun(job.run);}catch(e){field('electricStatus').textContent=e.message;field('startElectric').disabled=false;}}
function switchMode(mode){state.propulsionMode=mode;field('requestForm').hidden=mode==='electric';field('electricControls').hidden=mode!=='electric';field('chemicalMode').setAttribute('aria-pressed',String(mode==='chemical'));field('electricalMode').setAttribute('aria-pressed',String(mode==='electric'));}
async function stop(){if(!job)return;await api('/api/electric/cancel',job);await poll();}
function update(snapshot){
 const mode=snapshot.propulsion_mode||'chemical';state.activePropulsion=mode;
 if(state.electricRun!==snapshot.run){state.electricRun=snapshot.run;switchMode(mode);if(mode==='electric')open().catch(()=>{});}
 if(mode==='electric')job={run:snapshot.run,job:snapshot.electric_job};
 field('runTitle').textContent=mode==='electric'?'Electric trajectory candidates':'Trajectory candidates';
 const sortOption=[...field('sort').options].find(o=>o.value==='total_dsm_kms');if(sortOption)sortOption.textContent=mode==='electric'?'Lowest xenon use':'Lowest modeled Δv';
 const modelNote=document.querySelector('main .model-note');if(modelNote)modelNote.textContent=mode==='electric'?'Finite-thrust Sun-only cruise and unpowered planetary patches. Only independently connected candidates enter the gallery; capture and n-body validation are separate.':'Sun-only Lambert / patched-conic screening. Capture burns and continuous n-body validation are separate.';
 const active=mode==='electric'&&snapshot.active;field('startElectric').disabled=active;field('cancelElectric').hidden=!active;field('cancelElectric').disabled=false;
 if(mode==='electric')field('electricStatus').textContent=snapshot.status.message||snapshot.status.state;
 field('electricProgress').hidden=true;
}
const chemicalOnly=['appendFlyby'];
async function inspectElectric(q){
 const electric=q.propulsion_mode==='electric';field('electricDetail').hidden=!electric;field('electricDownloads').hidden=!electric;
 for(const id of chemicalOnly){const control=field(id);const menu=control.closest('details')||(id==='refineCandidate'?control.closest('.export-bar'):null);(menu||control).hidden=electric;}
 field('exportPowered').closest('label').hidden=electric;field('patchEpochShiftBox').hidden=electric;
 const refineLabel=field('refinePatches').closest('label');refineLabel.lastChild.textContent=electric?' Optimize correction timing in the final unpowered coast':' Reduce patch burns by jointly targeting legs and flybys';
 for(const option of field('refineObjective').options)option.disabled=electric&&['dsm','balanced','outer_time'].includes(option.value);
 if(electric&&(!field('refineObjective').value||field('refineObjective').selectedOptions[0]?.disabled))field('refineObjective').value='c3';
 if(electric){field('refineHint').textContent='Start from this validated thrust history; vary nearby dates, arrival geometry and steering. Every new candidate must independently connect.';field('refineCandidate').disabled=state.busy;}
 if(!electric){field('arrivalInclinationBox').querySelector('.hint').textContent=chemicalInclinationHelp;return;}
 const objectArrival=!planets.includes(q.bodies.at(-1));field('arrivalInclinationBox').hidden=objectArrival;
 field('maneuverStatus').textContent='Electric thrust history is preserved. Continuous Δv and xenon are separate from any explicit chemical arrival correction. No chemical capture burn has been applied.';
 field('arrivalDistanceHelp').textContent='Blank keeps the validated approach distance. Unknown-radius targets use center distance. Unknown-GM targets use a geometric approach with target gravity omitted.  Changing altitude or inclination targets the arrival with an explicit burn in the final unpowered coast. Its chemical propellant is separate from xenon.';
 field('arrivalInclinationBox').querySelector('.hint').textContent='Optional inclination to the planet equator (90° = polar). The final coast and arrival B-plane are retargeted together; added chemical correction Δv is reported. Capture is estimated, not applied.';
 field('detailMetrics').replaceChildren();for(const [value,label] of [[q.launch_c3_km2_s2,'Launch C3 · km²/s²'],[q.initial_mass_kg,'Initial wet mass · kg'],[q.propellant_kg,'Xenon used · kg'],[q.electric_delta_v_kms,'Continuous thrust Δv · km/s'],[q.arrival_vinf_kms,'Arrival V∞ · km/s']]){const box=element('div');box.append(element('strong',fmt(value,3)),element('span',label));field('detailMetrics').append(box);}
 if(q.capture_estimate?.available){const box=element('div');box.append(element('strong',fmt(q.capture_estimate.delta_v_kms*1000,1)),element('span','Estimated circular capture · m/s · not applied'));field('detailMetrics').append(box);}
 const source=q.electric_source;const result=await api('/api/electric/status?run='+encodeURIComponent(source.run)+'&job='+source.job+(source.case?'&candidate='+source.case:''));
 if(state.selected!==q.id)return;showReport(result);field('electricCandidates').hidden=true;
 const base='/files/'+encodeURIComponent(source.run)+'/electric/'+source.job+'/'+(result.output_subdir||'');field('electricDownloads').replaceChildren();
 for(const [file,label] of [['electric_report.html','Electric report'],['propulsion_timeline.csv','Engine ON / OFF dates CSV'],['mission_events.csv','Mission events CSV'],['thrust_history.csv','Thrust / mass history CSV'],['trajectory.xyzv','Original electric XYZV'],['trajectory.csv','Original electric CSV']])if(result.files?.includes(file)){const a=element('a',label+' ↓');a.href=base+file;a.download=file;field('electricDownloads').append(a);}
 field('electricPlot').hidden=true;
}
async function restore(config){
 await open();const c=config.electric_search||{},o=config.electric_options||{};field('electricMode').value=Object.keys(c).length?'search':'single';
 objectTarget=c.target_object||config.target_object||o.target_object||null;if(objectTarget){field('electricDestination').value='__horizons__';field('electricObjectName').value=objectTarget.query||objectTarget.name;field('electricObjectInfo').textContent=objectTarget.name+' · Horizons '+objectTarget.id;if(c.arrival_altitude_km!=null)field('electricObjectAltitude').value=c.arrival_altitude_km;}else if(c.target)field('electricDestination').value=c.target;else if(config.target)field('electricDestination').value=config.target;objectVisibility();
 field('electricFamily').value=c.families?.length===1?c.families[0]:'';missionOptions(config.electric_preset||c.seed_id||null);searchVisibility();
 if(o.vehicle){setVehicle(o.vehicle_preset,o.vehicle);referenceManual=true;}
 field('epArrivalGoal').value=c.arrival_goal||'flyby';field('epCaptureBudget').value=1000*(c.max_capture_dv_kms??.5);field('epCaptureBudgetBox').hidden=field('epArrivalGoal').value!=='capture';
 field('epAutoSize').checked=c.spacecraft_mode==='scaled_reference';
 for(const [id,key] of [['epComputeBackend','compute_backend'],['epCpuWorkers','cpu_workers'],['epSegment','segment_days'],['epStep','step_days'],['epIterations','maxiter'],['epCoast','coast_days'],['epMethod','method']])if(o[key]!=null)field(id).value=o[key];
 field('epCutoff').value=o.cutoff_jd_tdb?new Date((o.cutoff_jd_tdb-2440587.5)*86400000).toISOString().slice(0,10):'';
 if(Object.keys(c).length){
  for(const [id,key] of [['epComputeBackend','compute_backend'],['epCpuWorkers','cpu_workers'],['epLaunchStep','launch_step_days'],['epSearchAttempts','max_attempts'],['epSearchIterations','search_iterations'],['epSearchPolish','polish_iterations'],['epSearchC3Min','minimum_c3'],['epSearchC3Max','maximum_c3'],['epSearchYears','max_flight_years'],['epSearchVinf','max_arrival_vinf_kms'],['epSearchRank','objective']])if(c[key]!=null)field(id).value=c[key];
  field('epLaunchStart').value=new Date((c.start_jd_tdb-2440587.5)*86400000).toISOString().slice(0,10);field('epLaunchEnd').value=new Date((c.end_jd_tdb-2440587.5)*86400000).toISOString().slice(0,10);
  field('epC3Mode').value=c.launch_c3!=null?'exact':'range';if(c.launch_c3!=null)field('epInitialC3').value=c.launch_c3;c3Visibility();
 }
}
field('epArrivalGoal').onchange=()=>{const capture=field('epArrivalGoal').value==='capture';field('epCaptureBudgetBox').hidden=!capture;if(capture){field('epSearchVinf').value=Math.min(number('epSearchVinf'),.5);field('epSearchRank').value='vinf';}};
window.ElectricUI={update,inspect:inspectElectric,stop,restore};
field('chemicalMode').onclick=()=>switchMode('chemical');field('electricalMode').onclick=()=>open();
field('electricMission').onchange=missionChanged;field('electricResolveObject').onclick=resolveObject;field('electricObjectName').oninput=()=>{objectTarget=null;missionOptions(null);field('electricObjectInfo').textContent='Resolve this designation to confirm the target.';};
field('electricDestination').onchange=()=>{objectVisibility();field('electricFamily').value='';missionOptions(null,true);};field('electricFamily').onchange=()=>missionOptions(null,true);field('electricVehicle').onchange=()=>{referenceManual=true;if(field('epAutoSize').checked)scaleVehicle();else{const mass=number('epMass');setVehicle(field('electricVehicle').value);field('epMass').value=mass;field('electricScalingNote').textContent='Reference engine hardware is held fixed. Check the xenon allowance for the entered wet mass.';}};field('startElectric').onclick=start;
field('cancelElectric').onclick=async()=>{try{await stop();}catch(e){field('electricStatus').textContent=e.message;}};
field('electricJobs').onchange=async()=>{if(field('electricJobs').value){try{job=JSON.parse(field('electricJobs').value);selectedCase=null;await api('/api/electric/status?run='+encodeURIComponent(job.run)+'&job='+job.job);await refreshRuns();await openRun(job.run);}catch(e){message(e.message,true);}}};
try{job=JSON.parse(sessionStorage.getItem('rolamgas-electric-job')||'null');}catch{}
field('scaleElectricVehicle').onclick=scaleVehicle;field('electricMode').onchange=()=>{searchVisibility();missionOptions(null);missionChanged();};
field('epMass').onchange=applyAutomaticReference;field('epAutoSize').onchange=()=>{if(field('epAutoSize').checked)applyAutomaticReference();else field('electricScalingNote').textContent='Engine thrust and electrical power stay fixed. Changing the wet mass requires another trajectory solve.';};
field('epC3Mode').onchange=()=>{c3Visibility();applyAutomaticReference();};for(const id of ['epInitialC3','epSearchC3Min','epSearchC3Max'])field(id).onchange=applyAutomaticReference;
for(const id of ['epXenon','epThrust','epIsp','epPower','epConstantPower','epReactorStart','epReactorStop','epBusPower','epPowerCap','epEfficiency','epDuty','epSolarFloor'])field(id).onchange=()=>{field('epAutoSize').checked=false;field('electricScalingNote').textContent='Using your edited hardware and fuel allowance. Automatic sizing is off; thrust and power stay fixed when mass changes.';};
})();
