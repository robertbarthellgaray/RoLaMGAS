/* Planet-centered capture and patched-conic moon-tour workspace. */
(() => {
 'use strict';
 const byId=id=>document.getElementById(id),dates=window.SystemTourDates;
 const ui={card:null,source:null,info:null,job:null,timer:null,preview:null,report:null,zoom:1,pan:[0,0],drag:null,lastRevision:null,renderQueued:false,incoming:null,settingsJob:null,active:false,finished:false,packageTimer:null,packageExport:null,packageSource:null,elapsed:0,elapsedAt:0,generation:0,starting:false,scene:null,sceneKey:null,sceneTimer:null,sceneJob:null};
 const getNumber=(id,min,max)=>{const value=Number(byId(id).value);if(byId(id).value===''||!Number.isFinite(value)||value<min||value>max)throw Error('Check '+byId(id).closest('label').textContent.trim());return value;};
 const vec=(x)=>Array.isArray(x)&&x.length>=3&&x.slice(0,3).every(Number.isFinite)?x.slice(0,3):null;
 const norm=a=>Math.hypot(...a),dot=(a,b)=>a.reduce((s,v,i)=>s+v*b[i],0),cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
 const unit=a=>{const n=norm(a);return n>1e-10?a.map(v=>v/n):[0,0,1];};
 const num=(v,n=2)=>Number.isFinite(v)?v.toLocaleString(undefined,{maximumFractionDigits:n}):'—';
 function inspect(q){
  const parent=q.bodies?.at(-1),button=byId('systemOpsEnter');
  button.disabled=!parent;
  button.title='Plan capture or moon flybys. The model checks the destination’s known GM and radius.';
 }
 const recoverButton=document.createElement('button');recoverButton.id='sysRecoverTour';recoverButton.type='button';recoverButton.textContent='Return to last saved tour';recoverButton.hidden=true;byId('sysUndoLast').after(recoverButton);
 recoverButton.onclick=()=>{if(!recoverButton.dataset.job||ui.active)return;clearView();ui.job=recoverButton.dataset.job;ui.settingsJob=null;ui.finished=false;recoverButton.hidden=true;refresh();};
 function setStatus(message,error=false){byId('sysStatus').textContent=dates.text(window.RoLaMGASApiErrors.message(message));byId('sysStatus').className=error?'error':'';}
 function eligible(){return ui.finished&&ui.report?.complete===true&&ui.report?.numerical_validation_passed===true&&ui.report?.passes_moon_altitude_floor!==false&&ui.report?.leg_limits?.passed!==false;}
 function updateActions(){for(const id of ['sysTransfer','sysShareMission'])byId(id).disabled=ui.active||!eligible();byId('sysUndoLast').hidden=!ui.report?.complete||!ui.report?.encounters?.length;byId('sysUndoLast').disabled=ui.active||!eligible();for(const b of byId('sysReport').querySelectorAll('[data-keep-encounters]'))b.disabled=ui.active||!eligible();byId('sysContinue').hidden=!ui.report?.complete;byId('sysContinuationHint').hidden=!ui.report?.complete;byId('sysContinue').disabled=ui.active||!eligible()||(!!ui.report?.disposal?.completed||!!ui.report?.moon_capture?.completed);byId('sysDispose').disabled=ui.active||!eligible()||(!!ui.report?.disposal?.completed||!!ui.report?.moon_capture?.completed);byId('sysPackage').disabled=ui.active||!eligible()||!!ui.packageExport;byId('sysStopPackage').hidden=!ui.packageExport;byId('sysKeepCurrent').hidden=!ui.active;byId('sysKeepCurrent').disabled=!ui.active||!ui.report?.checkpoint_id||!ui.report?.encounters?.length||!!ui.keeping||['clearance_audit','retained_tour_audit'].includes(ui.phase);}
 function setRunning(active){ui.active=active;if(!active)ui.keeping=false;updateActions();byId('sysStart').disabled=active||!ui.info?.supported||ui.info?.ready===false;byId('sysStop').hidden=!active;byId('sysProgress').hidden=!active;if(active)byId('sysProgress').removeAttribute('value');}
 function setDefaults(options={}){
  options={...(ui.info?.defaults||{}),...options};
  byId('sysAutoMaxInclination').value=options.automatic_max_inclination_deg??10;byId('sysAutoInclinationGrowth').value=options.automatic_inclination_growth_deg??2;
  for(const [id,key,factor] of [['sysWetMass','wet_mass_kg',1],['sysIsp','chemical_isp_seconds',1],['sysPropellantFraction','max_propellant_fraction',100],['sysMoonInsertionCap','moon_capture_max_burn_mps',1],['sysAutoDays','duration_days',1],['sysAutoRadius','target_orbit_radius_km',1e-6],['sysManualRadius','target_orbit_radius_km',1e-6],['sysAutoAltitude','moon_capture_altitude_km',1]])if(options[key]!=null)byId(id).value=options[key]*factor;
  byId('sysPlannerMode').value=options.planner_mode||(options.automatic_goal&&options.automatic_goal!=='manual'?'automatic':'manual');if(options.automatic_goal&&options.automatic_goal!=='manual')byId('sysAutoGoal').value=options.automatic_goal;const chosen=options.priority_moon_id||options.focus_moon_id;if(chosen)byId('sysAutoMoon').value=chosen;
  for(const [id,key] of [['sysReference','reference_plane'],['sysObjective','tour_objective'],['sysBackend','compute_backend']])if(options[key]!=null)byId(id).value=options[key];
  for(const [id,key] of [['sysMaxInclination','max_inclination_deg'],['sysMaxApoapsis','max_apoapsis_km']])byId(id).value=options[key]??'';
  byId('sysFocusMoon').value=options.focus_moon_id||'';byId('sysRetargetArrival').checked=options.retarget_arrival_plane!==false;
  byId('sysOuterJovian').checked=options.prefer_outer_jovian_moons!==false;byId('sysOuterJovian').closest('label').hidden=(ui.info?.parent||options.parent)!=='Jupiter';byId('sysPeriapsisRaise').checked=options.allow_periapsis_raise!==false;byId('sysMoonCaptureAltitude').value=options.moon_capture_altitude_km??25;
  if(options.reference_plane==='Triton')byId('sysReference').value='target_moon';
  byId('sysReferenceMoon').value=String(options.reference_moon_id||(options.reference_plane==='Triton'?'801':options.focus_moon_id)||byId('sysReferenceMoon').options[0]?.value||'');
  byId('sysEncounterIncChange').value=options.max_encounter_inclination_change_deg??'';
  referenceChanged(false);
  byId('sysMoonDisposal').checked=options.allow_moon_disposal===true;byId('sysResonances').checked=options.resonant_returns!==false;byId('sysPriorityMoon').value=options.priority_moon_id||'';priorityChanged();
  for(const [id,key] of [['sysPeriapsis','capture_periapsis_altitude_km'],['sysApoapsis','capture_apoapsis_km'],['sysCaptureCap','capture_burn_cap_mps'],['sysDuration','duration_days'],['sysEncounters','max_encounters'],['sysCorrectionCap','correction_cap_mps'],['sysTotalCap','max_total_correction_mps'],['sysMoonFloor','min_moon_altitude_km']])if(Object.hasOwn(options,key)&&(options[key]!=null||key==='max_encounters'))byId(id).value=options[key]??'';
  plannerChanged();
 }
 function plannerChanged(event){
  const automatic=byId('sysPlannerMode').value==='automatic',goal=byId('sysAutoGoal').value;
  if(event?.target?.id==='sysPlannerMode'){
   const fields=[...byId('sysManualControls').querySelectorAll('input,select')];
   if(automatic)ui.manualDraft=fields.map((e,index)=>({id:e.id,index,value:e.value,checked:e.checked}));
   else if(ui.manualDraft){for(const saved of ui.manualDraft){const field=saved.id?byId(saved.id):fields[saved.index];if(field){field.value=saved.value;if(field.type==='checkbox')field.checked=saved.checked;}}focusChanged(false);}
  }
  byId('sysAutomaticPanel').hidden=!automatic;byId('sysManualControls').hidden=automatic;
  byId('sysAutoMoonLabel').hidden=!['priority','moon_capture'].includes(goal);
  byId('sysAutoAltitudeLabel').hidden=goal!=='moon_capture';byId('sysAutoRadiusLabel').hidden=goal!=='radius_match';
  byId('sysManualRadiusLabel').hidden=byId('sysObjective').value!=='radius_match';
  byId('sysAutoGoalNote').textContent=goal==='moon_capture'?'Altitude is measured above the selected moon’s surface. The search tries that encounter altitude; the insertion offer shows the actual altitude and burn before you accept.':goal==='radius_match'?'This is a planet-centered orbit, measured from the planet’s center. To orbit a moon instead, choose Prepare an orbit around a moon.':'The planner considers the system’s major moons and searches for connected encounters throughout the selected time span.';
 }
 byId('sysPlannerMode').onchange=plannerChanged;byId('sysAutoGoal').onchange=plannerChanged;byId('sysObjective').onchange=plannerChanged;
 function options(){
  const automatic=byId('sysPlannerMode').value==='automatic',auto=automatic?byId('sysAutoGoal').value:'manual';
  const common={planner_mode:automatic?'automatic':'manual',automatic_goal:auto,parent:ui.info.parent,wet_mass_kg:getNumber('sysWetMass',1,1e9),chemical_isp_seconds:getNumber('sysIsp',1,10000),max_propellant_fraction:getNumber('sysPropellantFraction',1,99)/100,moon_capture_max_burn_mps:getNumber('sysMoonInsertionCap',0,20000)};
  if(automatic){
   const priority=['priority','moon_capture'].includes(auto)?byId('sysAutoMoon').value:null;
   if(['priority','moon_capture'].includes(auto)&&!priority)throw Error('Choose a moon for this automatic goal.');
   return {...common,duration_days:getNumber('sysAutoDays',1,3652.5),priority_moon_id:priority,automatic_max_inclination_deg:getNumber('sysAutoMaxInclination',0,180),automatic_inclination_growth_deg:getNumber('sysAutoInclinationGrowth',0,180),
    ...(auto==='radius_match'?{target_orbit_radius_km:getNumber('sysAutoRadius',.000001,1000)*1e6}:{}),
    ...(auto==='moon_capture'?{moon_capture_altitude_km:getNumber('sysAutoAltitude',1,100000)}:{})};
  }
  const focus=byId('sysFocusMoon').value,priority=byId('sysPriorityMoon').value;
  const ids=focus?[focus]:[...document.querySelectorAll('#sysMoons input:checked,#sysSmallMoons input:checked')].map(e=>e.value);
  if(priority&&!ids.includes(priority))ids.push(priority);
  const count=byId('sysEncounters').value.trim()===''?null:getNumber('sysEncounters',0,Infinity);if(count!==null&&!Number.isInteger(count))throw Error('Moon encounter limit must be a whole number or blank.');if(count!==0&&!ids.length)throw Error('Select at least one moon for the encounter search.');
  const optional=(id,min,max)=>byId(id).value.trim()===''?null:getNumber(id,min,max),objective=byId('sysObjective').value;
  return {...common,...(objective==='radius_match'?{target_orbit_radius_km:getNumber('sysManualRadius',.000001,1000)*1e6}:{}),prefer_outer_jovian_moons:byId('sysOuterJovian').checked,allow_periapsis_raise:byId('sysPeriapsisRaise').checked,moon_capture_altitude_km:getNumber('sysMoonCaptureAltitude',1,100000),retarget_arrival_plane:byId('sysRetargetArrival').checked,allow_moon_disposal:byId('sysMoonDisposal').checked,max_inclination_deg:optional('sysMaxInclination',0,180),max_apoapsis_km:optional('sysMaxApoapsis',1,1e9),focus_moon_id:focus||null,reference_plane:byId('sysReference').value,reference_moon_id:byId('sysReferenceMoon').value||null,max_encounter_inclination_change_deg:optional('sysEncounterIncChange',0,180),tour_objective:objective,compute_backend:byId('sysBackend').value,resonant_returns:byId('sysResonances').checked,balance_moon_visits:false,priority_moon_id:priority||null,capture_periapsis_altitude_km:getNumber('sysPeriapsis',1,1e7),capture_apoapsis_km:getNumber('sysApoapsis',1,1e8),capture_burn_cap_mps:getNumber('sysCaptureCap',1,20000),duration_days:getNumber('sysDuration',1,3652.5),max_encounters:count,correction_cap_mps:getNumber('sysCorrectionCap',0,2000),max_total_correction_mps:getNumber('sysTotalCap',0,10000),min_moon_altitude_km:getNumber('sysMoonFloor',1,100000),moon_ids:ids,prefer_low_inclination:true};
 }
 async function open(owner=null){
  if(!state.run||!state.selected||!state.card)return;
  clearView();clearTimeout(ui.timer);ui.manualDraft=null;ui.source={run:state.run,candidate:state.selected};ui.card=structuredClone(state.card);ui.info=null;ui.job=owner?.job||null;ui.scene=null;ui.sceneKey=null;ui.sceneJob=null;ui.preview=null;ui.report=null;ui.zoom=1;ui.pan=[0,0];ui.lastRevision=null;ui.incoming=null;ui.settingsJob=null;ui.finished=false;ui.active=false;ui.keeping=false;clearTimeout(ui.packageTimer);ui.packageExport=null;ui.packageSource=null;
  byId('detail').close();document.body.classList.add('system-workspace-open');byId('systemWorkspace').hidden=false;
  byId('sysOwner').textContent='Exact candidate '+state.selected+(Number.isFinite(state.card.propellant_kg)?' · xenon '+num(state.card.propellant_kg,3)+' kg':' · launch C3 '+num(state.card.launch_c3_km2_s2,3))+' · incoming equatorial i '+num(state.card.arrival_inclination_deg,3)+'°';byId('sysSceneStatus').textContent='Loading the system independently of the tour search…';
  const epoch=state.card.dates_jd_tdb?.at(-1)||state.card.events?.at(-1)?.julian_date_tdb;if(Number.isFinite(epoch))ui.scene={parent:state.card.bodies.at(-1),scene_only:true,start_jd_tdb:epoch,end_jd_tdb:epoch+20,paths:[],moon_orbits:[],moon_tracks:[],sunlight:[]};
  byId('sysCruisePatchPlanets').replaceChildren();for(const name of [...new Set(ui.card.bodies.slice(0,-1))].filter(name=>name!==ui.card.bodies.at(-1)&&Object.hasOwn(MissionMetrics.bodies,name))){const label=element('label',undefined,'check'),input=element('input');input.type='checkbox';input.value=name;input.checked=true;label.append(input,document.createTextNode(name));byId('sysCruisePatchPlanets').append(label);}
  byId('sysBudgetInfo').disabled=true;
  byId('sysTitle').textContent=state.card.bodies.at(-1)+' · system exploration';byId('sysSource').textContent=(candidateName(state.card)||state.card.sequence)+' · '+state.selected;
  byId('sysReferenceMoon').replaceChildren();byId('sysViewMoons').replaceChildren();byId('sysViewMoonMenu').open=false;byId('sysFocusMoon').replaceChildren(new Option('All selected moons',''));byId('sysPriorityMoon').replaceChildren(new Option('No priority',''));byId('sysSmallMoons').replaceChildren();byId('sysReferenceNote').textContent='';ui.elapsed=0;ui.elapsedAt=Date.now();byId('sysPatchMoons').replaceChildren();byId('sysPackageLinks').replaceChildren();byId('sysPackageStatus').textContent='';byId('sysMoons').replaceChildren();byId('sysSummary').replaceChildren();byId('sysReport').replaceChildren();byId('sysFiles').replaceChildren();byId('sysHistory').replaceChildren();byId('sysWarnings').replaceChildren();
  byId('sysIncomingMetrics').replaceChildren();byId('sysIncomingNote').textContent='Reading incoming conditions…';byId('sysCaptureEstimate').textContent='';setStatus('Reading the selected arrival geometry…');setRunning(false);scheduleDraw();
  try{
   const info=await api('/api/system-ops/info?run='+encodeURIComponent(ui.source.run)+'&candidate='+encodeURIComponent(ui.source.candidate));ui.info=info;
   byId('sysTitle').textContent=(info.parent||state.card.bodies.at(-1))+' · system exploration';setDefaults(info.defaults);
   const moons=info.moons||[];byId('sysAutoMoon').replaceChildren(new Option('Choose a moon',''));for(const moon of moons)if(moon.targeting_available!==false)byId('sysAutoMoon').add(new Option(moon.name,moon.id));byId('sysAutoMoon').value=({Jupiter:'504',Saturn:'606',Uranus:'703',Neptune:'801'}[info.parent]||moons[0]?.id||'');for(const moon of moons){if(moon.targeting_available!==false){byId('sysFocusMoon').add(new Option(moon.name,moon.id));byId('sysPriorityMoon').add(new Option(moon.name,moon.id));}const label=element('label',undefined,'check'),input=document.createElement('input');input.type='checkbox';input.value=moon.id;input.disabled=moon.targeting_available===false;input.checked=!input.disabled&&(info.defaults?.moon_ids||moons.map(m=>m.id)).map(String).includes(String(moon.id));label.append(input,document.createTextNode(moon.name+(moon.observation_only?' · observation':'')));label.dataset.moonId=String(moon.id);label.title='Double-click to prioritize '+moon.name;label.addEventListener('dblclick',event=>{event.preventDefault();if(!input.disabled){input.checked=true;byId('sysPriorityMoon').value=byId('sysPriorityMoon').value===String(moon.id)?'':String(moon.id);priorityChanged();}});byId(moon.group==='small'?'sysSmallMoons':'sysMoons').append(label);const patchLabel=element('label',undefined,'check'),patchInput=document.createElement('input');patchInput.type='checkbox';patchInput.value=moon.id;patchInput.checked=!input.disabled&&moon.group!=='small';patchInput.disabled=input.disabled;patchLabel.append(patchInput,document.createTextNode(moon.name));byId('sysPatchMoons').append(patchLabel);}
   for(const moon of info.display_moons||moons){
    byId('sysReferenceMoon').add(new Option(moon.name,moon.id));
    const label=element('label',undefined,'check'),input=document.createElement('input');input.type='checkbox';input.value=String(moon.id);input.checked=moon.group!=='small'||(info.defaults?.moon_ids||[]).map(String).includes(String(moon.id));label.append(input,document.createTextNode(moon.name));byId('sysViewMoons').append(label);
   }
   updateViewMoonSummary();
   byId('sysReferenceNote').textContent=(info.inclination_reference?.name||'Regular-moon equator')+' · '+(info.inclination_reference?.note||'0° follows the moons; 90° is polar.');
   setDefaults(info.defaults);focusChanged(false);updatePatchSummary();
   const bounds=info.inclination_bounds_deg||info.inclination_bounds||info.arrival?.inclination_bounds||info.arrival?.inclination_bounds_deg;
   byId('sysInclination').textContent=Array.isArray(bounds)?'Initial asymptote bound: '+num(bounds[0],3)+'° relative to '+(info.inclination_reference?.name||'the regular-moon equator')+'. This assumes B-plane retargeting; it is not a promised capture inclination at the saved arrival position or burn budget.':'Choose the lowest equatorial inclination possible at the actual arrival position within the insertion burn cap.';
   byId('sysArrival').textContent=info.arrival?.date||info.arrival?.calendar_tdb||'';renderIncoming({...info.arrival,vinf_kms:info.arrival?.vinf_kms??state.card.arrival_vinf_kms});
   const ready=info.supported&&info.ready!==false;setRunning(false);setStatus(ready?'Ready to plan capture and search moon encounters.':info.reason||info.message||'This arrival has no supported moon-tour model.',!ready);scheduleDraw();
   if(ready){loadScene(ui.job);await refresh();}
  }catch(error){setStatus(error.message,true);setRunning(false);}
 }
 function referenceChanged(user=true){
  const choice=byId('sysReference').value,focus=byId('sysFocusMoon').value;
  byId('sysReferenceMoonLabel').hidden=choice!=='target_moon';
  const ref=choice==='target_moon'?byId('sysReferenceMoon').value:(choice==='auto'?focus:null);
  const moon=(ui.info?.display_moons||ui.info?.moons||[]).find(m=>String(m.id)===ref);
  byId('sysReferenceNote').textContent=moon?moon.name+' orbital plane · JPL at the original tour start, held fixed. Other encounter moons remain selectable.':ui.info?.inclination_reference?.estimated?(ui.info.inclination_reference.name+' · '+ui.info.inclination_reference.note):byId('sysReference').selectedOptions[0]?.textContent||'';
  if(user)byId('sysInclination').textContent='The incoming state is retained. Inclination is measured in the selected fixed plane; changing the reference does not select or exclude encounter moons.';
 }
 function focusChanged(user=false){
  const focus=byId('sysFocusMoon').value;
  for(const input of document.querySelectorAll('#sysMoons input,#sysSmallMoons input')){const m=ui.info?.moons?.find(m=>String(m.id)===input.value);input.disabled=!!focus||m?.targeting_available===false;}
  byId('sysPriorityMoon').disabled=!!focus;if(focus)byId('sysPriorityMoon').value='';priorityChanged();
  if(user&&focus){byId('sysReference').value='auto';byId('sysReferenceMoon').value=focus;byId('sysObjective').value='inclination';}
  referenceChanged(user);
 }
 function displayedMoonIds(){return [...byId('sysViewMoons').querySelectorAll('input:checked')].map(e=>e.value);}
 function updateViewMoonSummary(){byId('sysViewMoonSummary').textContent='Moons shown in viewer · '+displayedMoonIds().length+' selected';ui.combined=null;scheduleDraw();}
 function displayPreview(){
  const base=ui.preview||ui.scene;if(!base)return null;
  const ids=displayedMoonIds(),key=ids.join(',');
  if(ui.combined?.original===ui.preview&&ui.combined?.scene===ui.scene&&ui.combined?.ids===key)return ui.combined.value;
  const merge=name=>{const map=new Map();for(const m of [...(ui.scene?.[name]||[]),...(ui.preview?.[name]||[])]){const id=String(m.id??(ui.info?.display_moons||ui.info?.moons||[]).find(q=>q.name===m.name)?.id??'');if(ids.includes(id))map.set(id,{...m,id});}return [...map.values()];};
  const value={...base,planet_pole_vector:base.planet_pole_vector||ui.scene?.planet_pole_vector,moon_orbits:merge('moon_orbits'),moon_tracks:merge('moon_tracks'),sunlight:ui.preview?.sunlight?.length?ui.preview.sunlight:(ui.scene?.sunlight||[])};
  ui.combined={original:ui.preview,scene:ui.scene,ids:key,value};return value;
 }
 function useArrivalPlane(){
  try{
   const angle=getNumber('sysArrivalTargetInclination',0,180),selection={angle_deg:angle,reference_plane:byId('sysReference').value,reference_moon_id:byId('sysReferenceMoon').value||null,focus_moon_id:byId('sysFocusMoon').value||null};
   const moonId=selection.reference_plane==='target_moon'?selection.reference_moon_id:(selection.reference_plane==='auto'?selection.focus_moon_id:null);
   const moon=(ui.info?.display_moons||ui.info?.moons||[]).find(m=>String(m.id)===moonId);
   const label=moon?moon.name+' orbital plane':selection.reference_plane==='iau_north'?'the planet equator (IAU north)':'the regular-moon equator';
   close();selectRefinementPlane(selection,label);byId('refineObjective').scrollIntoView({block:'center'});
  }catch(error){setStatus(error.message,true);}
 }
 byId('sysSearchArrivalPlane').onclick=useArrivalPlane;
 byId('sysTransfer').onclick=async()=>{try{byId('sysTransfer').disabled=true;byId('sysTransferStatus').textContent='Packing cruise, tour and JPL data…';const q=await api('/api/system-ops/transfer',{...ui.source,job:ui.job});const a=element('a','Download complete mission JSON ↓');a.href='/files/'+encodeURIComponent(ui.source.run)+'/'+q.file;a.download='RoLaMGAS-moon-mission-'+ui.job+'.json';byId('sysTransferStatus').replaceChildren(a);a.click();}catch(e){byId('sysTransferStatus').textContent=e.message;}finally{updateActions();}};
 function importProgress(message,percent=null){
  byId('sysImportProgressPanel').hidden=false;byId('sysImportStatus').textContent=message;
  const bar=byId('sysImportProgress');if(percent===null)bar.removeAttribute('value');else bar.value=percent;
 }
 const paint=()=>new Promise(resolve=>requestAnimationFrame(()=>setTimeout(resolve,0)));
 function readImport(file){return new Promise((resolve,reject)=>{const reader=new FileReader();reader.onprogress=e=>importProgress('Reading mission JSON… '+Math.round(100*e.loaded/file.size)+'%',100*e.loaded/file.size);reader.onload=()=>resolve(reader.result);reader.onerror=()=>reject(Error('Could not read the selected file.'));reader.readAsText(file);});}
 byId('sysImportMission').onclick=()=>byId('sysMissionFile').click();byId('sysMissionFile').onchange=async e=>{
  const file=e.target.files[0];if(!file)return;byId('sysImportMission').disabled=true;
  try{
   if(file.size>110000000)throw Error('Mission JSON exceeds 110 MB.');
   importProgress('Reading complete mission…',0);await paint();const text=await readImport(file);
   importProgress('Checking JSON format…');await paint();const document=JSON.parse(text);
   importProgress('Restoring cruise, saved tour and ephemeris cache…');await paint();
   const owner=await api('/api/system-ops/import',{document});
   importProgress('Loading restored trajectory…');await paint();
   await refreshRuns();close();await openSystemTourOwner(owner);
   importProgress('Mission imported.',100);byId('sysTransferStatus').textContent='Mission imported.';
  }catch(error){importProgress('Import failed: '+error.message,0);byId('sysTransferStatus').textContent=error.message;}
  finally{e.target.value='';byId('sysImportMission').disabled=false;}
 };
 function priorityChanged(){
  const id=byId('sysPriorityMoon').value;
  for(const label of document.querySelectorAll('[data-moon-id]')){const active=label.dataset.moonId===id;label.classList.toggle('priority-moon',active);if(active)label.querySelector('input').checked=true;}
 }
 byId('sysPriorityMoon').onchange=priorityChanged;
 byId('sysMoons').addEventListener('change',()=>{const id=byId('sysPriorityMoon').value;if(id&&!document.querySelector('#sysMoons input[value="'+id+'"]:checked')){byId('sysPriorityMoon').value='';priorityChanged();}});
 byId('sysKeepCurrent').onclick=async()=>{
  if(!ui.job||!ui.report?.checkpoint_id||ui.keeping)return;
  const checkpoint=ui.report.checkpoint_id;ui.keeping=true;updateActions();clearTimeout(ui.timer);
  setStatus('Stopping exploration and retaining the displayed branch; final checks will run…');
  try{await api('/api/system-ops/stop',{...ui.source,job:ui.job,keep_checkpoint:checkpoint});await refresh();}
  catch(error){ui.keeping=false;setStatus(error.message,true);updateActions();ui.timer=setTimeout(refresh,1000);}
 };

 function autoInclinationNote(report=ui.report){
  const origin=report?.options?._automatic_inclination_start_deg,reference=report?.inclination_reference?.name||'the selected fixed reference plane';
  const cap=Number(byId('sysAutoMaxInclination').value),growth=Number(byId('sysAutoInclinationGrowth').value);
  byId('sysAutoInclinationNote').textContent=Number.isFinite(origin)?'Hard limit: '+num(Math.min(cap,origin+growth),3)+'° relative to '+reference+'. Original capture: '+num(origin,3)+'°; allowed cumulative growth: '+num(growth,3)+'°. Continuation does not reset this allowance.':'Both are hard limits, measured in '+reference+'. Growth is measured from original capture; continuation does not reset it. A saved orbit already outside these limits must be undone or its automatic limits explicitly changed.';
 }
 for(const id of ['sysAutoMaxInclination','sysAutoInclinationGrowth'])byId(id).addEventListener('input',()=>autoInclinationNote());
 function updateFuel(report=ui.report){
  autoInclinationNote(report);
  if(!report)return;
  try{const mass=getNumber('sysWetMass',1,1e9),isp=getNumber('sysIsp',1,10000),dv=report.total_system_delta_v_mps??((report.capture_burn_mps||0)+(report.total_correction_mps||0));const fraction=1-Math.exp(-dv/(9.80665*isp)),style=fraction>=.65?'propellant-orange':fraction>=.5?'propellant-warning':'';
   for(const box of [...byId('sysSummary').children].slice(0,2)){box.classList.remove('propellant-warning','propellant-orange');if(style)box.classList.add(style);box.title=(100*fraction).toFixed(1)+'% wet mass consumed · '+num(mass*fraction,1)+' kg propellant at '+num(isp)+' s Isp';}
   const text=byId('sysFuelStatus');text.className='hint '+style;text.textContent='Capture + system maneuvers: '+num(mass*fraction,1)+' kg propellant ('+num(100*fraction,1)+'% of '+num(mass)+' kg wet mass) at '+num(isp)+' s Isp. Cruise propellant and staging are separate.';
  }catch(error){byId('sysFuelStatus').textContent=error.message;}
 }
 function renderInsertionOffer(report){
  const box=byId('sysMoonInsertionOffer');box.hidden=true;if(report.moon_capture?.completed||report.numerical_validation_passed!==true)return;
  let opts;try{opts=options();}catch{return;}
  const available=ui.info?.moons||[],choices=[];
  for(const [index,event] of (report.encounters||[]).entries()){
   const moon=available.find(m=>String(m.id)===String(event.moon_id));if(!moon?.gm||!event.state_km_kms||event.kind!=='moon_assist'||(opts.priority_moon_id&&String(moon.id)!==opts.priority_moon_id))continue;
   const radius=moon.radius_km+event.altitude_km,vinf=event.vinf_in_kms;if(!(radius>0&&Number.isFinite(vinf)))continue;
   const burn=1000*(Math.sqrt(vinf*vinf+2*moon.gm/radius)-Math.sqrt(moon.gm/radius)),spent=(report.burns||[]).filter(b=>b.julian_date_tdb<=event.julian_date_tdb).reduce((sum,b)=>sum+b.magnitude_mps,0),fraction=1-Math.exp(-(spent+burn)/(9.80665*opts.chemical_isp_seconds));
   if(burn<=opts.moon_capture_max_burn_mps&&fraction<=opts.max_propellant_fraction)choices.push({index,event,moon,burn,fraction,spent});
  }
  choices.sort((a,b)=>a.spent+a.burn-b.spent-b.burn);const offer=choices[0];if(!offer)return;
  const key=ui.job+':'+offer.event.julian_date_tdb;if(ui.declinedInsertion===key)return;
  box.hidden=false;box.replaceChildren(element('p','Insert into orbit around '+offer.moon.name+'? '+num(offer.burn,1)+' m/s at '+num(offer.event.altitude_km,1)+' km altitude; total propellant estimate '+num(100*offer.fraction,1)+'% ('+num(opts.wet_mass_kg*offer.fraction,1)+' kg). Later planned flybys will be replaced by the moon orbit.'));
  const yes=element('button',ui.active?'Yes · stop, keep plan & insert':'Yes · build moon insertion','primary'),no=element('button','No · keep flyby plan');yes.type=no.type='button';yes.disabled=!!ui.pendingAction;yes.onclick=()=>queueFollowup({type:'capture',index:offer.index});no.onclick=()=>{ui.declinedInsertion=key;box.hidden=true;};box.append(yes,no);
 }
 function planHistory(rows,current=ui.report?.checkpoint_id){
  const select=byId('sysPlanHistory'),previous=select.value;select.replaceChildren();
  for(const row of rows.filter(r=>r.token!==current)){const option=new Option(row.flybys+' flybys · '+row.moons.slice(-3).join(' → ')+' · '+dates.text(row.date),row.token);select.add(option);}
  if([...select.options].some(o=>o.value===previous))select.value=previous;else if(select.options.length>1)select.selectedIndex=select.options.length-2;
  select.hidden=!select.options.length;byId('sysRestorePlan').hidden=select.hidden;byId('sysRestorePlan').disabled=!!ui.pendingAction||ui.starting;
 }
 async function queueFollowup(action){
  try{if(!ui.job)throw Error('Select a saved tour first.');if(ui.pendingAction)return;
   if(ui.active){const token=action.type==='plan'?action.token:ui.report?.checkpoint_id;if(!token)throw Error('Wait for a connected plan checkpoint first.');ui.pendingAction=action;ui.keeping=true;await api('/api/system-ops/stop',{...ui.source,job:ui.job,keep_checkpoint:token});await refresh();}
   else await runFollowup(action);
  }catch(error){ui.pendingAction=null;ui.keeping=false;setStatus(error.message,true);updateActions();}
 }
 async function runFollowup(action){
  try{if(!eligible())throw Error('The retained tour must finish its safety checks first.');const request={...ui.source,continue_from_job:ui.job,options:action.type==='plan'?ui.report.options:options()};
   if(action.type==='plan')request.restore_checkpoint=action.token;else request.capture_moon_options={event_index:action.index};
   ui.starting=true;setRunning(true);setStatus(action.type==='plan'?'Restoring and auditing the superseded plan…':'Building the confirmed moon insertion…');
   const result=await api('/api/system-ops/start',request);ui.job=result.job;ui.settingsJob=null;ui.finished=false;ui.starting=false;ui.keeping=false;ui.pendingAction=null;await refresh();
  }catch(error){ui.starting=false;ui.pendingAction=null;setRunning(false);setStatus(error.message,true);}
 }
 byId('sysRestorePlan').onclick=()=>queueFollowup({type:'plan',token:byId('sysPlanHistory').value});
 for(const id of ['sysWetMass','sysIsp','sysPropellantFraction','sysMoonInsertionCap'])byId(id).addEventListener('input',()=>{updateFuel();if(ui.report)renderInsertionOffer(ui.report);});
 byId('sysShareMission').onclick=async()=>{try{byId('sysShareMission').disabled=true;byId('sysShareStatus').textContent='Sharing the selected mission…';const q=await api('/api/system-ops/share',{...ui.source,job:ui.job});byId('sysShareStatus').textContent=q.message||q.state;}catch(error){byId('sysShareStatus').textContent=error.message;}finally{updateActions();}};
 function close(){clearTimeout(ui.sceneTimer);if(ui.sceneKey)api('/api/system-ops/scene-stop',{key:ui.sceneKey}).catch(()=>{});viewer.pause();ui.generation++;clearTimeout(ui.timer);byId('systemWorkspace').hidden=true;document.body.classList.remove('system-workspace-open');if(state.selected&&state.card&&!byId('detail').open)byId('detail').showModal();resetPlot();}
 async function start(continuing=false){
  const previous={job:ui.job,finished:ui.finished,settingsJob:ui.settingsJob};
  try{const request={...ui.source,options:options()};if(continuing){if(!eligible())throw Error('Select a completed, validated tour to continue.');request.continue_from_job=ui.job;request.options.correction_budget_scope='additional_leg';}if(!continuing){request.options.correction_budget_scope='tour_total';clearView();ui.scene=null;ui.sceneKey=null;scheduleDraw();}ui.generation++;clearTimeout(ui.timer);clearTimeout(ui.sceneTimer);ui.elapsed=0;ui.elapsedAt=Date.now();ui.settingsJob=null;ui.keeping=false;ui.starting=true;ui.job=null;ui.finished=false;setRunning(true);setStatus(continuing?'Continuing from the saved final state… Previous tour remains visible while new data loads.':'Starting a new capture study… Waiting for the new trajectory.');const result=await api('/api/system-ops/start',request);ui.job=result.job;ui.starting=false;ui.lastRevision=null;await refresh();}
  catch(error){Object.assign(ui,previous);ui.starting=false;setStatus(error.message+' Your selected tour and settings are retained; adjust the limits and retry.',true);setRunning(false);}
 }
 async function disposeTour(){
  const previous=ui.job;
  try{if(!eligible())throw Error('Select a finished tour first.');const opts=options();opts.correction_budget_scope='additional_leg';const disposal={periapsis_altitude_km:getNumber('sysDisposalPeriapsis',-5000,0),burn_cap_mps:getNumber('sysDisposalCap',.001,5000),entry_altitude_km:1000,contact_date_tdb:byId('sysDisposalDate').value||null};
   ui.generation++;clearTimeout(ui.timer);ui.starting=true;setRunning(true);setStatus('Targeting atmospheric disposal from the saved tour…');
   const result=await api('/api/system-ops/start',{...ui.source,options:opts,continue_from_job:previous,disposal_options:disposal});ui.job=result.job;ui.settingsJob=null;ui.starting=false;ui.finished=false;await refresh();
  }catch(error){ui.starting=false;ui.job=previous;setRunning(false);setStatus(error.message,true);}
 }
 async function stop(){if(!ui.job)return;byId('sysStop').disabled=true;const checkpoint=ui.report?.checkpoint_id;ui.keeping=!!checkpoint;updateActions();setStatus('Stopping exploration; retaining the connected tour and running its final checks…');try{await api('/api/system-ops/stop',{...ui.source,job:ui.job,...(checkpoint?{keep_checkpoint:checkpoint}:{})});await refresh();}catch(error){ui.keeping=false;setStatus(error.message,true);updateActions();ui.timer=setTimeout(refresh,1000);}finally{byId('sysStop').disabled=false;}}
 async function truncateTour(keep){
  if(ui.active||!eligible())return;
  let limits;try{const optional=(id,min,max)=>byId(id).value.trim()===''?null:getNumber(id,min,max);limits={max_inclination_deg:optional('sysMaxInclination',0,180),max_apoapsis_km:optional('sysMaxApoapsis',1,1e9)};}catch(error){setStatus(error.message,true);return;}
  ui.keeping=false;const previousJob=ui.job,generation=++ui.generation;clearTimeout(ui.timer);clearTimeout(ui.sceneTimer);ui.starting=true;setRunning(true);setStatus('Saving a separate branch without the later flybys and their burns…');
  try{
   const result=await api('/api/system-ops/truncate',{...ui.source,job:previousJob,keep_encounters:keep,limits});
   if(generation!==ui.generation)return;ui.job=result.job;ui.settingsJob=null;ui.starting=false;ui.packageExport=null;ui.packageSource=null;byId('sysPackageLinks').replaceChildren();byId('sysPackageStatus').textContent='';
   await refresh();
  }catch(error){ui.starting=false;ui.job=previousJob;setRunning(false);setStatus('Could not save branch: '+error.message,true);}
 }
 function histories(items=ui.histories||[]){
  ui.histories=items;items=[...items].sort(window.RoLaMGASTours.compare(byId('sysHistorySort').value));
  const select=byId('sysHistory'),current=ui.job;select.replaceChildren();for(const item of items){const option=document.createElement('option');option.value=item.job||item.id;option.textContent=(Number.isFinite(item.modified_unix)?'Modified '+dates.utc(item.modified_unix):dates.text(item.created_utc||item.started_utc||item.date||option.value))+' · '+(item.state||'saved')+(item.focus_moon?' · '+item.focus_moon:'')+(Number.isFinite(item.flybys)?' · '+item.flybys+' flybys':'')+(item.capture_only?' · capture only':'')+(Number.isFinite(item.final_inclination_deg)?' · i '+num(item.final_inclination_deg,2)+'°':'');select.append(option);}if(current&&[...select.options].some(o=>o.value===current))select.value=current;select.hidden=!items.length;
 }
 async function refresh(){
  if(!ui.source||ui.starting||byId('systemWorkspace').hidden)return;clearTimeout(ui.timer);const generation=ui.generation;
  try{
   const query=new URLSearchParams(ui.source);if(ui.job)query.set('job',ui.job);
   const result=await api('/api/system-ops/status?'+query);if(generation!==ui.generation||byId('systemWorkspace').hidden)return;
   if(result.job)ui.job=result.job;histories(result.histories||[]);planHistory(result.plan_checkpoints||[],result.report?.checkpoint_id);recoverButton.hidden=!result.recovery_job;recoverButton.dataset.job=result.recovery_job||'';
   ui.elapsed=Number(result.elapsed_seconds)||0;ui.elapsedAt=Date.now();
   ui.phase=result.phase;const active=['running','starting','preparing','stopping'].includes(result.state);ui.finished=result.state==='finished';setRunning(active);if(attemptUI.job&&attemptUI.job!==ui.job)resetAttempts();if(byId('sysAttemptLog').open&&(active||attemptUI.job!==ui.job))loadAttempts();
   if(result.state!=='none')setStatus(result.message||result.state,['failed','error'].includes(result.state));
   if(result.preview&&(!ui.keeping||!active)){ui.preview=result.preview;scheduleDraw();}
   if(result.report&&(!ui.keeping||!active||result.report.checkpoint_id===ui.report?.checkpoint_id)){ui.report=result.report;if(result.state==='finished'&&ui.sceneJob!==ui.job)loadScene(ui.job);if(result.report.inclination_reference)byId('sysReferenceNote').textContent=result.report.inclination_reference.name+' · '+result.report.inclination_reference.note;if(ui.settingsJob!==ui.job&&result.report.options){setDefaults(result.report.options);for(const input of document.querySelectorAll('#sysMoons input,#sysSmallMoons input'))input.checked=(result.report.options.moon_ids||[]).map(String).includes(input.value);ui.settingsJob=ui.job;if(result.report.restored_checkpoint?.remaining_days>0){byId('sysDuration').value=byId('sysAutoDays').value=Math.min(3652.5,Math.max(1,result.report.restored_checkpoint.remaining_days));}focusChanged(false);}renderReport(result.report);updateActions();}
   if(ui.pendingAction&&ui.finished&&eligible()){const action=ui.pendingAction;ui.pendingAction=null;await runFollowup(action);return;}
   if(result.file_base&&result.files)downloads(result);
   if(result.package&&!ui.packageExport){const pkg=result.package;if(pkg.state==='finished'&&pkg.package_filename){byId('sysPackageStatus').textContent=pkg.message||'Celestia package ready.';showPackageLink(pkg,ui.source.run);}else if(pkg.state==='running'){ui.packageSource={...ui.source,job:ui.job};ui.packageExport=pkg.export;refreshPackage();}}
   const detail=result.progress||result.details||result;
   if(Number.isFinite(detail.current_jd_tdb))byId('sysEpoch').textContent='Searching branch at '+dates.text(detail.current_date_tdb||dates.tdb(detail.current_jd_tdb))+' · JD '+detail.current_jd_tdb.toFixed(8);
   if(ui.finished&&Number.isFinite(result.report?.end_jd_tdb))byId('sysEpoch').textContent='Tour ends at '+dates.tdb(result.report.end_jd_tdb)+' · JD '+result.report.end_jd_tdb.toFixed(8);
   if(detail.flybys_by_moon&&!result.report)renderCounts(detail.flybys_by_moon);
   const backend=result.report?.counters?.coast_screening||detail.backend;if(backend)byId('sysCompute').textContent='Coast screening: '+String(backend.selected||'CPU').toUpperCase()+(backend.device?' · '+backend.device:'')+(backend.trials?' · '+num(backend.trials,0)+' states':'')+(backend.fallback_reason?' · '+backend.fallback_reason:'')+' · accepted flybys verified on CPU';byId('sysStep').textContent=detail.stage||detail.phase||detail.step||'';
   if(active)ui.timer=setTimeout(refresh,1000);
  }catch(error){if(generation!==ui.generation||byId('systemWorkspace').hidden)return;setStatus('Could not read system-tour progress: '+window.RoLaMGASApiErrors.message(error)+'. Retrying in 3 seconds; the last preview is retained.',true);ui.timer=setTimeout(refresh,3000);}
 }
 async function loadScene(job=null){
  clearTimeout(ui.sceneTimer);const generation=ui.generation,request=ui.sceneRequest=(ui.sceneRequest||0)+1;ui.sceneJob=job;
  try{const result=await api('/api/system-ops/scene',{...ui.source,job,display_moon_ids:displayedMoonIds()});if(generation!==ui.generation||request!==ui.sceneRequest)return;ui.sceneKey=result.key;acceptScene(result);if(result.state==='running')ui.sceneTimer=setTimeout(()=>pollScene(generation,result.key),650);}
  catch(error){if(generation===ui.generation)byId('sysSceneStatus').textContent='System preview: '+error.message;}
 }
 function acceptScene(result){byId('sysSceneStatus').textContent=result.message||'';if(result.preview){ui.scene=result.preview;scheduleDraw();}}
 async function pollScene(generation,key){
  if(generation!==ui.generation||byId('systemWorkspace').hidden)return;
  try{const result=await api('/api/system-ops/scene-status',{key});if(generation!==ui.generation||key!==ui.sceneKey)return;acceptScene(result);if(result.state==='running')ui.sceneTimer=setTimeout(()=>pollScene(generation,key),650);}
  catch(error){if(generation===ui.generation)byId('sysSceneStatus').textContent='System preview: '+error.message;}
 }
 function showPackageLink(result,run){const a=element('a','Download complete Celestia mission · '+result.job.slice(0,6)+' ↓');a.href='/files/'+encodeURIComponent(run)+'/'+result.file_base.split('/').map(encodeURIComponent).join('/')+'/'+encodeURIComponent(result.package_filename);a.download=result.package_filename;byId('sysPackageLinks').replaceChildren(a);}
 async function packageTour(){
  try{if(!eligible())throw Error('Finish a validated tour before exporting.');clearTimeout(ui.packageTimer);byId('sysPackageLinks').replaceChildren();ui.packageSource={...ui.source,job:ui.job};
   const profile=byId('sysPatchProfile').value;
   const step=profile!=='precision'||byId('sysPatchStep').value.trim()===''?null:getNumber('sysPatchStep',1,1440);
   const selected=[...byId('sysPatchMoons').querySelectorAll('input:checked')].map(e=>e.value);
   byId('sysPackage').disabled=true;byId('sysPackageStatus').textContent='Building the interplanetary cruise, full system tour and JPL patches…';
   const result=await api('/api/system-ops/package',{...ui.packageSource,options:{model:byId('sysPackageModel').value,patch_profile:profile,patch_planet:byId('sysPatchPlanet').checked,cruise_planets:[...byId('sysCruisePatchPlanets').querySelectorAll('input:checked')].map(e=>e.value),moon_ids:selected,padding_days:getNumber('sysPatchPadding',0,365.25),step_minutes:step}});
   ui.packageExport=result.export;updateActions();await refreshPackage();
  }catch(error){ui.packageExport=null;byId('sysPackageStatus').textContent=error.message;updateActions();}
 }
 async function stopPackage(){
  if(!ui.packageExport||!ui.packageSource)return;
  byId('sysStopPackage').disabled=true;
  try{await api('/api/system-ops/package-stop',{...ui.packageSource,export:ui.packageExport});await refreshPackage();}
  catch(error){byId('sysPackageStatus').textContent=error.message;}
  finally{byId('sysStopPackage').disabled=false;}
 }
 async function refreshPackage(){
  if(!ui.packageExport||!ui.packageSource)return;
  try{const result=await api('/api/system-ops/package-status',{...ui.packageSource,export:ui.packageExport});const elapsed=Math.max(0,Math.floor(result.elapsed_seconds||0));byId('sysPackageStatus').textContent=(result.message||result.state)+' · '+Math.floor(elapsed/60)+':'+String(elapsed%60).padStart(2,'0')+' elapsed'+(result.phase?' · '+result.phase.replaceAll('_',' '):'');
   if(result.state==='finished'&&result.package_filename){showPackageLink(result,ui.packageSource.run);ui.packageExport=null;updateActions();}
   else if(['failed','stopped','none'].includes(result.state)){ui.packageExport=null;updateActions();}
   else ui.packageTimer=setTimeout(refreshPackage,1000);
  }catch(error){byId('sysPackageStatus').textContent=error.message;ui.packageExport=null;updateActions();}
 }
 function downloads(result){
  byId('sysFiles').replaceChildren();for(const [file,label] of [['trajectory.csv','Planet-centered CSV'],['trajectory.xyzv','Planet-centered XYZV'],['report.json','Study report'],['burns.csv','Burns CSV'],['encounters.csv','Encounter dates CSV']]){if(!result.files.includes(file))continue;const a=element('a',label+' ↓');a.href='/files/'+encodeURIComponent(ui.source.run)+'/'+result.file_base.split('/').map(encodeURIComponent).join('/')+'/'+file;a.download=file;byId('sysFiles').append(a);}
 }

 const constants={Jupiter:[126686531.9,71492],Saturn:[37931206.234,60268],Uranus:[5793950.6103,25559],Neptune:[6835099.5,24764]};
 function parameters(){const fallback=constants[ui.info?.parent]||[];return [ui.info?.parent_mu_km3_s2??fallback[0],ui.info?.planet_radius_km??fallback[1]];}
 function recoverIncoming(report){
  const state=report.burns?.find(b=>b.kind==='planet_capture')?.incoming_state_km_kms;if(!state)return null;
  const [mu,radius]=parameters(),r=norm(state.slice(0,3)),v=norm(state.slice(3)),energy=v*v-2*mu/r,pole=vec(ui.preview?.pole_vector),h=cross(state.slice(0,3),state.slice(3));
  return {vinf_kms:energy>=0?Math.sqrt(energy):null,inclination_deg:pole?Math.acos(Math.max(-1,Math.min(1,dot(unit(h),unit(pole)))))*180/Math.PI:null,periapsis_radius_km:r,altitude_km:r-radius,speed_kms:v,radial_speed_kms:dot(state.slice(0,3),state.slice(3))/r,estimated:false,source:'Finite incoming state recovered from the saved capture burn'};
 }
 function renderIncoming(incoming){
  ui.incoming=incoming;const list=byId('sysIncomingMetrics');list.replaceChildren();
  for(const [value,label] of [[incoming.vinf_kms,'Incoming V∞ · km/s'],[incoming.reference_inclination_deg??incoming.inclination_deg,'Incoming reference-plane i · °'],[incoming.speed_kms,'Periapsis speed · km/s']]){const box=element('div');box.append(element('strong',num(value,3)),element('span',label));list.append(box);}
  byId('sysIncomingNote').textContent=(incoming.inclination_reference?incoming.inclination_reference+' · ':'')+(incoming.source||'Selected trajectory')+(incoming.estimated?' · predicted plane; verified when the finite arrival is built.':' · inclination before the capture burn.');captureEstimate();
 }
 function captureEstimate(){
  const c=ui.incoming,[mu,radius]=parameters(),node=byId('sysCaptureEstimate');if(!c||!Number.isFinite(c.vinf_kms)||!mu||!radius){node.textContent='Capture thresholds will appear when incoming V∞ is available.';return;}
  const rp=radius+Number(byId('sysPeriapsis').value),ra=Number(byId('sysApoapsis').value),cap=Number(byId('sysCaptureCap').value);if(!(rp>radius&&ra>rp)){node.textContent='Choose an apoapsis radius larger than the periapsis radius.';return;}
  let vh=Math.sqrt(c.vinf_kms*c.vinf_kms+2*mu/rp),radial=0;if(!c.estimated&&Math.abs(rp-c.periapsis_radius_km)<1&&Number.isFinite(c.speed_kms)){vh=c.speed_kms;radial=c.radial_speed_kms||0;}
  const escape=Math.sqrt(2*mu/rp),selected=Math.sqrt(mu*(2/rp-2/(rp+ra))),threshold=Math.max(0,vh-escape)*1000,minimum=Math.hypot(Math.sqrt(Math.max(0,vh*vh-radial*radial))-selected,radial)*1000;
  node.textContent='Parabolic capture threshold: '+num(threshold,1)+' m/s (a bound orbit needs more). Selected apoapsis: at least '+num(minimum,1)+' m/s before plane change.'+(cap<minimum?' Your cap is below this estimate; the solver checks the actual arrival state.':'');node.className=cap<minimum?'warning':'hint';
  const report=ui.report,ref=report?.inclination_reference,original=report?.burns?.find(b=>b.kind==='planet_capture')?.incoming_state_km_kms;
  if(original&&ref?.pole_vector){
   const current=byId('sysReference').value,focus=byId('sysFocusMoon').value,moon=current==='target_moon'?byId('sysReferenceMoon').value:current==='auto'?focus:null;
   const sameReference=moon?String(ref.moon_id||'')===moon:ref.name===(current==='iau_north'?'IAU north-pole equator':'Regular-moon equator');
   const estimate=window.SystemTourView.capturePlaneEstimate(original,ref.pole_vector,mu,ra,cap);
   const prefix='Saved arrival relative to '+ref.name+': incoming '+num(report.incoming_conditions?.reference_inclination_deg??estimate?.incoming_inclination_deg,3)+'°. Fixed-position geometric floor '+num(estimate?.fixed_position_floor_deg,3)+'°. ';
   if(estimate&&sameReference&&Math.abs(rp-norm(original.slice(0,3)))<1)byId('sysInclination').textContent=prefix+(estimate.feasible?'Lowest capture in this model within '+num(cap,1)+' m/s: '+num(estimate.best_capture_inclination_deg,3)+'°. ':'This cap cannot capture into the selected apoapsis. ')+'A different incoming inclination requires retargeting the upstream B-plane; the saved arrival is retained.';
   else byId('sysInclination').textContent=prefix+'Saved achieved capture: '+num(report.initial_inclination_deg,3)+'°. The edited reference/arrival settings apply to the next branch; these saved values have not been recomputed in that new frame.';
  }

 }

 function renderCounts(counts={}){const selected=(ui.info?.moons||[]).filter(m=>(ui.report?.options?.moon_ids||ui.info?.defaults?.moon_ids||[]).map(String).includes(String(m.id))||counts[m.name]);byId('sysMoonCounts').textContent='Flybys per moon · '+selected.map(m=>m.name+': '+(counts[m.name]||0)).join(' · ');}
 function eventTime(event){const date=event.date||event.calendar_tdb||'',jd=event.julian_date_tdb??event.jd_tdb;return [dates.text(date||(Number.isFinite(jd)?dates.tdb(jd):'')),Number.isFinite(jd)?'JD '+jd.toFixed(8):''].filter(Boolean).join(' · ')||'—';}
 function rich(node,text){
  text=dates.text(text);
  const pattern=/(\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}[:-]\d{2}[:-]\d{2})?(?: TDB)?|\b[a-f0-9]{12,64}\b|\b\d[\d,]*(?:\.\d+)?(?:e[+-]?\d+)?)/gi;let last=0;
  for(const match of String(text).matchAll(pattern)){node.append(document.createTextNode(text.slice(last,match.index)),element('strong',match[0]));last=match.index+match[0].length;}node.append(document.createTextNode(text.slice(last)));
 }
 function renderWarnings(report){
  const box=byId('sysWarnings'),paragraph=element('p',undefined,'hint sys-diagnostic-paragraph');box.replaceChildren();
  const sentence=text=>{if(!text)return;if(paragraph.childNodes.length)paragraph.append(document.createTextNode(' '));rich(paragraph,String(text).trim().replace(/[.]+$/,'')+'.');};
  const branches=report.counters?.branch_diagnostics||[],rejected={};
  for(const branch of branches)for(const [reason,count] of Object.entries(branch.rejected||{}))rejected[reason]=(rejected[reason]||0)+count;
  for(const [reason,count] of Object.entries(rejected))sentence(reason+' · '+num(count,0)+' attempts');
  const capture=(report.burns||[]).find(b=>b.kind==='planet_capture');if(Number.isFinite(capture?.minimum_cost_capture_mps))sentence('Minimum-cost capture to the selected apoapsis: '+num(capture.minimum_cost_capture_mps,3)+' m/s; applied capture '+num(capture.magnitude_mps,3)+' m/s'+(capture.includes_plane_change?', including inclination adjustment within the capture cap':''));
  if(report.disposal?.completed)sentence('Intentional atmospheric entry at '+report.disposal.entry_date_tdb+' · disposal burn '+num(report.disposal.burn_mps,3)+' m/s · vacuum propagation stops at '+num(report.disposal.stop_altitude_km??report.disposal.entry_altitude_km,0)+' km altitude; atmospheric destruction is not modeled');
  if(report.capture_only&&!report.disposal?.completed)sentence('Capture orbit only: no useful moon assist has met the selected limits yet');
  if(report.truncation)sentence('Branch retained through '+report.truncation.cut_date_tdb+'; original study '+report.truncation.parent_job+' preserved');
  if(report.leg_limits?.applied){const limits=report.leg_limits;sentence('Hard limits for this leg · i ≤ '+(limits.max_inclination_deg==null?'unlimited':num(limits.max_inclination_deg,3)+'°')+' · apoapsis ≤ '+(limits.max_apoapsis_km==null?'unlimited':num(limits.max_apoapsis_km,0)+' km')+' · '+(limits.passed?'passed':'failed'));sentence(limits.scope);}
  for(const warning of report.warnings||[])if(!String(warning).startsWith('Best center-targeting estimate'))sentence(warning);
  if(report.upstream_additional_patch_delta_v_mps!=null)sentence('Source interplanetary patch corrections: '+num(report.upstream_additional_patch_delta_v_mps,3)+' m/s. The capture and moon-tour costs above are additional to the interplanetary trajectory');
  if(report.total_onboard_including_source_mps!=null)sentence('Combined source trajectory + capture + moon-tour Δv: '+num(report.total_onboard_including_source_mps,3)+' m/s (launch-vehicle injection is separate)');
  if(paragraph.childNodes.length)box.append(paragraph);
 }
 const attemptUI={job:null,offset:0,total:0,busy:false,generation:0};
 function resetAttempts(){attemptUI.generation++;attemptUI.job=null;attemptUI.offset=0;attemptUI.total=0;attemptUI.busy=false;byId('sysAttemptRows').replaceChildren();byId('sysAttemptNote').textContent='Expand to load saved flyby attempts.';byId('sysAttemptSummary').textContent='Event log · flyby attempts';byId('sysAttemptMore').hidden=true;}
 async function loadAttempts(append=false){
  if(!byId('sysAttemptLog').open||!ui.source||!ui.job||attemptUI.busy)return;
  const source={...ui.source,job:ui.job},generation=attemptUI.generation,offset=append?attemptUI.offset:0;attemptUI.busy=true;byId('sysAttemptMore').disabled=true;
  try{
   const query=new URLSearchParams({...source,offset,limit:100}),result=await api('/api/system-ops/attempts?'+query);
   if(generation!==attemptUI.generation||ui.job!==source.job)return;
   attemptUI.job=source.job;attemptUI.total=result.total;attemptUI.offset=result.next_offset;
   const rows=byId('sysAttemptRows');let table=rows.querySelector('table'),body;
   if(!append||!table){table=element('table');const head=element('thead'),tr=element('tr');for(const title of ['Moon','Proposed flyby · TDB','Result','Correction · m/s / reason'])tr.append(element('th',title));head.append(tr);body=element('tbody');table.append(head,body);rows.replaceChildren(table);}else body=table.querySelector('tbody');
   for(const event of result.records||[]){const tr=element('tr');tr.className=event.passed?'attempt-passed':'attempt-failed';for(const value of [event.body,dates.text(event.date),event.passed?'Accepted option':event.outcome==='not_retained'?'Not retained':'Rejected',event.error||(Number.isFinite(event.correction_mps)?num(event.correction_mps,3):'—')])tr.append(element('td',String(value)));body.append(tr);}
   byId('sysAttemptSummary').textContent='Event log · '+num(result.total,0)+' saved flyby attempts';byId('sysAttemptNote').textContent=(result.note||'')+' Latest attempts first. Showing '+num(body.children.length,0)+' of '+num(result.total,0)+'.';byId('sysAttemptMore').hidden=!result.has_more;
  }catch(error){if(generation===attemptUI.generation)byId('sysAttemptNote').textContent='Could not load event log: '+error.message;}
  finally{if(generation===attemptUI.generation){attemptUI.busy=false;byId('sysAttemptMore').disabled=false;}}
 }
 byId('sysAttemptLog').addEventListener('toggle',()=>{if(byId('sysAttemptLog').open)loadAttempts();});byId('sysAttemptMore').onclick=()=>loadAttempts(true);
 function renderReport(report){
  renderCounts(report.flybys_by_moon||Object.fromEntries((ui.info?.moons||[]).map(m=>[m.name,(report.encounters||[]).filter(e=>e.body===m.name).length])));
  const incoming=report.incoming_conditions||recoverIncoming(report);if(incoming)renderIncoming(incoming);
  byId('sysSummary').replaceChildren();const metrics=[[report.capture_burn_mps,'Capture Δv · m/s'],[report.total_correction_mps,'Targeting + patch Δv · m/s'],[report.moon_assists??report.encounters?.length,'Moon flybys'],[report.initial_inclination_deg,'After capture reference i · °'],[report.final_inclination_deg,'Final reference i · °'],[report.initial_apoapsis_km,'Initial apoapsis · km'],[report.final_apoapsis_km,'Final apoapsis · km'],[report.final_orbit?.periapsis_km,'Final periapsis · km']];
  for(const [value,label] of metrics){const box=element('div');box.append(element('strong',num(value,2)),element('span',label));byId('sysSummary').append(box);}
  byId('sysBudgetInfo').disabled=false;
  renderWarnings(report);updateFuel(report);renderInsertionOffer(report);
  byId('sysReport').replaceChildren();const encounters=report.encounters||[];if(encounters.length){const table=element('table'),head=element('tr');for(const name of ['Moon','Calendar TDB / JD','Altitude · km','V∞ · km/s','New apoapsis · km','New periapsis · km','Period · days','Inclination after · °','New branch'])head.append(element('th',name));table.append(head);
   for(const [index,e] of encounters.entries()){const row=element('tr');for(const value of [e.body||e.moon,eventTime(e),num(e.altitude_km??e.periapsis_altitude_km),num(e.vinf_kms??e.vinf_in_kms,3),num(e.apoapsis_after_km??e.after_orbit?.apoapsis_km),num(e.periapsis_after_km??e.after_orbit?.periapsis_km),num(e.period_after_days??e.after_orbit?.period_days,3),num(e.inclination_after_deg??e.after_orbit?.inclination_deg,3)])row.append(element('td',String(value??'—')));const cell=element('td'),button=element('button','Keep through here');button.type='button';button.dataset.keepEncounters=String(index+1);button.title='Keep this flyby and undo later flybys and their targeting burns; save a new branch.';button.disabled=ui.active||!eligible();button.onclick=()=>truncateTour(index+1);cell.append(button);row.append(cell);table.append(row);}byId('sysReport').append(element('p','Post-flyby apoapsis and periapsis are radii from the planet center; the period is the resulting planet-centered two-body orbital period.','hint'),table);
  }
  const estimate=report.moon_insertion_estimate;if(estimate){byId('sysReport').append(element('p',estimate.moon+' insertion lower bound: '+num(estimate.circular_insertion_lower_bound_mps,1)+' m/s into a circular orbit '+num(estimate.insertion_altitude_km)+' km above the moon. Relative-speed lower bound: '+num(estimate.relative_speed_lower_bound_kms,3)+' km/s; mutual plane angle '+num(estimate.mutual_inclination_deg,2)+'°.'+(estimate.orbit_crosses_target_radius?'':' Current orbit does not yet cross the target radius.')+' Phase and node geometry are relaxed. Insertion is not executed or charged to spent Δv.','hint'));}
  const burns=report.burns||[];if(burns.length){const table=element('table'),head=element('tr');for(const name of ['Burn','Calendar TDB / JD','Δv · m/s'])head.append(element('th',name));table.append(head);for(const b of burns){const row=element('tr');for(const value of [b.kind||b.name,eventTime(b),num(b.magnitude_mps??(b.magnitude_kms==null?null:1000*b.magnitude_kms),3)])row.append(element('td',String(value??'—')));table.append(row);}byId('sysReport').append(table);}
  const checked=report.numerical_validation_passed,unsafe=checked===false||report.passes_moon_altitude_floor===false;byId('sysValidation').textContent=unsafe?'Continuity or clearance check failed; inspect the study report.':checked===true?'Two-body arc continuity check passed.':'Patched-conic study; arc validation will appear when available.';byId('sysValidation').className=unsafe?'error':'hint';
 }
 setInterval(()=>{if(byId('systemWorkspace').hidden)return;const seconds=Math.max(0,Math.floor(ui.elapsed+(ui.active?(Date.now()-ui.elapsedAt)/1000:0)));byId('sysElapsed').textContent='Elapsed · '+Math.floor(seconds/3600)+':'+String(Math.floor(seconds/60)%60).padStart(2,'0')+':'+String(seconds%60).padStart(2,'0');},250);
 function scheduleDraw(){if(ui.renderQueued)return;ui.renderQueued=true;requestAnimationFrame(()=>{ui.renderQueued=false;draw();});}
 function clearView(){
  ui.pendingAction=null;ui.declinedInsertion=null;resetAttempts();clearTimeout(ui.sceneTimer);ui.generation++;clearTimeout(ui.timer);ui.preview=null;ui.report=null;ui.elapsed=0;ui.elapsedAt=Date.now();ui.settingsJob=null;viewer.reset();
  for(const id of ['sysSummary','sysReport','sysFiles','sysWarnings'])byId(id).replaceChildren();
  byId('sysBudgetInfo').disabled=true;byId('sysEpoch').textContent='Search branch time · waiting';byId('sysMoonCounts').textContent='';byId('sysCompute').textContent='';byId('sysStep').textContent='';byId('sysValidation').textContent='';
  if(!ui.packageExport){byId('sysPackageLinks').replaceChildren();byId('sysPackageStatus').textContent='';}
 }
 function updatePatchSummary(){const profile=byId('sysPatchProfile').value,low=profile==='all_moons_low_res',kepler=profile==='encounter_keplerian';byId('sysPatchStep').disabled=profile!=='precision';byId('sysPatchPadding').disabled=kepler;byId('sysMoonPatchMenu').style.opacity=low?'0.65':'';byId('sysMoonPatchSummary').textContent=low?'All major + visited moons · full tour · low resolution':'Patch selected moons · '+byId('sysPatchMoons').querySelectorAll('input:checked').length+' selected';byId('sysPatchProfileNote').textContent=kepler?"Fits each moon’s JPL position and velocity at its flyby, with a Keplerian orbit for half a period before and after. Overlapping windows switch halfway between flybys. Positions away from the encounter are approximate; original Celestia orbits resume outside the windows. No moon XYZV files are needed.":low?'Full-tour JPL playback for all major and visited moons. Coast tolerance: 100 km / 10 m/s; within three hours of flybys: 50 m / 1 mm/s. Monthly moon files keep active playback small.':'Full-tour JPL playback for the selected moons, plus padding. Checked interpolation tolerance: 50 m / 1 mm/s. Exact encounter samples are retained.';}
 byId('sysPatchProfile').addEventListener('change',updatePatchSummary);
 byId('sysPatchMoons').addEventListener('change',updatePatchSummary);
 byId('sysPatchPlanet').onchange=()=>{byId('sysPlanetPatchNote').textContent=byId('sysPatchPlanet').checked?'Matches the JPL destination state at arrival with an encounter-local Keplerian orbit, then restores Celestia’s orbit. No destination XYZV file is needed.':'Destination patch off: Celestia uses its installed orbit. The exported cruise-to-tour handoff may jump if that orbit differs from JPL.';};
 byId('sysBudgetInfo').onclick=()=>{byId('dvBudgetMass').value=byId('sysWetMass').value;byId('dvBudgetIsp').value=byId('sysIsp').value;byId('dvBudgetMassKind').value='wet';if(ui.report)window.RoLaMGASBudgetInfo.open(ui.report,ui.info?.parent||ui.report.parent,ui.card);};
 const viewer=window.SystemTourView.create({canvas:byId('sysMap'),slider:byId('sysTimeline'),epoch:byId('sysViewEpoch'),note:byId('sysMapNote'),play:byId('sysPlay'),speed:byId('sysPlaybackSpeed'),dateInput:byId('sysDateInput'),dateStatus:byId('sysDateStatus'),getPreview:displayPreview,getView:()=>byId('sysProjection').value,ui,changed:scheduleDraw});
 function draw(){if(!byId('systemWorkspace').hidden)viewer.render();}
 for(const id of ['sysPeriapsis','sysApoapsis','sysCaptureCap'])byId(id).addEventListener('input',captureEstimate);
 byId('sysFocusMoon').onchange=()=>focusChanged(true);byId('sysReference').onchange=()=>{if(byId('sysReference').value==='target_moon'&&byId('sysFocusMoon').value){byId('sysReferenceMoon').value=byId('sysFocusMoon').value;byId('sysFocusMoon').value='';focusChanged(false);}referenceChanged();};byId('sysReferenceMoon').onchange=()=>referenceChanged();
 byId('sysViewMoons').onchange=updateViewMoonSummary;byId('sysApplyViewMoons').onclick=()=>loadScene(ui.job);
 byId('systemOpsEnter').onclick=open;byId('sysBack').onclick=close;byId('sysStart').onclick=()=>start(false);byId('sysContinue').onclick=()=>start(true);byId('sysDispose').onclick=disposeTour;byId('sysUndoLast').onclick=()=>truncateTour(Math.max(0,(ui.report?.encounters?.length||0)-1));byId('sysPackage').onclick=packageTour;byId('sysStopPackage').onclick=stopPackage;byId('sysStop').onclick=stop;byId('sysProjection').onchange=scheduleDraw;byId('sysFit').onclick=()=>{ui.zoom=1;ui.pan=[0,0];scheduleDraw();};
 byId('sysPlanetFit').onclick=()=>{const p=displayPreview();if(!p)return;const R=p.planet_radius_km||parameters()[1],extent=(p.paths||[]).flatMap(s=>s.points||[]).concat((p.moon_orbits||[]).flatMap(s=>s.points||[])).reduce((r,v)=>Math.max(r,norm(v)),3*R);ui.zoom=Math.max(1,extent/(3*R));ui.pan=[0,0];scheduleDraw();};
 byId('sysMoonFit').onclick=()=>{const p=displayPreview();if(!p)return;const moonMax=(p.moon_orbits||[]).flatMap(s=>s.points||[]).reduce((best,r)=>Math.max(best,norm(r)),1),allMax=(p.paths||[]).flatMap(s=>s.points||[]).reduce((best,r)=>Math.max(best,norm(r)),moonMax);ui.zoom=Math.max(1,allMax/moonMax*.85);ui.pan=[0,0];scheduleDraw();};
 byId('sysHistorySort').onchange=()=>histories();
 byId('sysHistory').onchange=()=>{ui.keeping=false;clearView();ui.job=byId('sysHistory').value;ui.preview=null;ui.report=null;ui.finished=false;if(!ui.packageExport){byId('sysPackageLinks').replaceChildren();byId('sysPackageStatus').textContent='';}updateActions();refresh();};
 byId('sysMap').addEventListener('wheel',event=>{event.preventDefault();ui.zoom=Math.max(.1,Math.min(100,ui.zoom*Math.exp(-event.deltaY*.001)));scheduleDraw();},{passive:false});
 new ResizeObserver(scheduleDraw).observe(byId('sysMap'));window.SystemOpsUI={inspect,open,close};
})();

(() => {
 const byId=id=>document.getElementById(id);let library=[];
 function render(){
  const box=byId('moonTourLibraryRows'),query=byId('moonTourLibraryFilter').value.trim().toLowerCase();box.replaceChildren();let count=0;
  const compare=window.RoLaMGASTours.compare(byId('moonTourLibrarySort').value);
  const groups=[...library].sort((a,b)=>compare([...(a.studies||[])].sort(compare)[0]||{},[...(b.studies||[])].sort(compare)[0]||{}));
  for(const group of groups){const eligible=(group.studies||[]).filter(s=>byId('moonTourLibraryAll').checked||s.validated||s.state==='finished'&&s.flybys===0||['running','starting','stopping'].includes(s.state));const top=eligible[0]||{},text=[group.candidate,top.sequence,...(top.bodies||[])].join(' ').toLowerCase();const studies=eligible.filter(s=>!query||text.includes(query)||[s.focus_moon,s.job].join(' ').toLowerCase().includes(query));if(!studies.length)continue;
   count++;const section=element('section',undefined,'tour-library-group');section.append(element('h3',(top.bodies?.at(-1)||'System')+' · '+(top.sequence||'')+' · '+group.candidate),element('p',(Number.isFinite(top.propellant_kg)?'Xenon '+top.propellant_kg.toFixed(3)+' kg':'Launch C3 '+(top.launch_c3_km2_s2?.toFixed(3)??'—'))+' · arrival i '+(top.arrival_inclination_deg?.toFixed(3)??'—')+'°','hint'));
   const ordered=[...studies].sort(compare);
   for(const study of ordered){const label=(study.focus_moon||'Moon tour')+' · '+study.flybys+' flybys · '+(study.final_inclination_deg==null?'':('i '+study.final_inclination_deg.toFixed(2)+'° · '))+(study.ends_in_atmosphere?'atmospheric entry':study.state==='finished'&&!study.flybys?'capture only':study.state)+(Number.isFinite(study.capture_apoapsis_km)?' · capture apo '+(study.capture_apoapsis_km/1e6).toFixed(2)+'M km':'')+' · '+'Modified '+window.SystemTourDates.utc(study.modified_unix??study.started_unix)+' · '+study.job;const button=element('button',label,'quiet '+(study.validated?'complete':''));button.onclick=()=>{byId('moonTourLibrary').close();if(!byId('systemWorkspace').hidden)window.SystemOpsUI.close();openSystemTourOwner(study);};section.append(button);}box.append(section);
  }byId('moonTourLibraryStatus').textContent=count+' candidate(s) with saved system studies.';
 }
 byId('openMoonTours').onclick=async()=>{byId('moonTourLibrary').showModal();byId('moonTourLibraryStatus').textContent='Loading local moon tours…';try{const result=await api('/api/system-ops/library');library=result.candidates||[];render();}catch(error){byId('moonTourLibraryStatus').textContent=error.message;}};
 byId('closeMoonTours').onclick=()=>byId('moonTourLibrary').close();byId('moonTourLibraryFilter').oninput=render;byId('moonTourLibraryAll').onchange=render;byId('moonTourLibrarySort').onchange=render;
})();
