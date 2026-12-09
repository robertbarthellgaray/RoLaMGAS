/* Chemical propellant estimate for the saved capture + targeting impulses only. */
(() => {
 'use strict';
 function estimate({deltaVMps,ispSeconds,massKg,massKind='wet',reserveMps=0}){
  if(![deltaVMps,reserveMps].every(v=>Number.isFinite(v)&&v>=0)||![ispSeconds,massKg].every(v=>Number.isFinite(v)&&v>0))throw Error('Enter positive mass and specific impulse, and nonnegative reserve.');
  if(!['wet','dry'].includes(massKind))throw Error('Choose wet or dry mass.');
  const exponent=(deltaVMps+reserveMps)/(9.80665*ispSeconds);
  if(exponent>30)throw Error('Requested mass ratio is outside a useful chemical estimate.');
  const ratio=Math.exp(exponent),wet=massKind==='wet'?massKg:massKg*ratio,dry=massKind==='dry'?massKg:massKg/ratio;
  return {wetKg:wet,dryKg:dry,propellantKg:wet-dry,propellantFraction:1-1/ratio,massRatio:ratio,deltaVMps:deltaVMps+reserveMps};
 }
 function launchMass(wetKg,extraKg){
  if(!Number.isFinite(wetKg)||wetKg<=0||!Number.isFinite(extraKg)||extraKg<0)throw Error('Enter a nonnegative additional launch mass.');
  return wetKg+extraKg;
 }
 function launchOptions(document,c3,massKg){
  if(!Number.isFinite(c3)||c3<0||!Number.isFinite(massKg)||massKg<=0)return {eligible:[],unknown:[],known:0};
  const rows=MissionMetrics.launchCapacities(document,c3);
  return {eligible:rows.filter(row=>Number.isFinite(row.capacity_kg)&&row.capacity_kg>=massKg).sort((a,b)=>b.capacity_kg-a.capacity_kg),unknown:rows.filter(row=>!Number.isFinite(row.capacity_kg)),known:rows.filter(row=>Number.isFinite(row.capacity_kg)).length};
 }
 window.RoLaMGASPropellant={estimate,launchMass,launchOptions};
 let budget={capture:0,targeting:0},references=null,selection=0,curves=null,curveRequest=null,launch={};
 const byId=id=>document.getElementById(id),format=v=>v.toLocaleString(undefined,{maximumFractionDigits:1});
 async function open(report,parent=report.parent,candidate=null){
  const version=++selection;
  launch={c3:candidate?.launch_c3_km2_s2,departure:candidate?.bodies?.[0],candidate:candidate?.id};
  byId('dvBudgetLaunchExtra').value=String(candidate?.propulsion_mode==='electric'&&Number.isFinite(candidate.propellant_kg)?Math.max(0,candidate.propellant_kg):0);
  byId('dvBudgetLaunchContext').textContent=Number.isFinite(launch.c3)?'Selected interplanetary launch C3: '+format(launch.c3)+' km²/s²'+(launch.candidate?' · '+launch.candidate:'')+'.':'No launch C3 is available for this saved tour.';
  const loadCurves=(async()=>{try{
   if(!curveRequest)curveRequest=fetch('/gui_assets/launch_performance_curves.json').then(response=>{if(!response.ok)throw Error('Launch capacity curves unavailable');return response.json();}).catch(error=>{curveRequest=null;throw error;});
   curves=await curveRequest;if(version===selection)update();
  }catch(error){if(version===selection)byId('dvBudgetLaunchStatus').textContent=error.message;}})();
  budget={capture:Number(report.capture_burn_mps)||0,targeting:Number(report.total_correction_mps)||0};
  byId('dvBudgetSelected').textContent='Selected tour: capture '+format(budget.capture)+' m/s + targeting/patch '+format(budget.targeting)+' m/s = '+format(budget.capture+budget.targeting)+' m/s.';
  byId('dvBudgetDialog').showModal();update();
  byId('dvBudgetReferences').textContent='Loading references for '+(parent||'this destination')+'…';
  try{
   if(!references)references=fetch('/gui_assets/mission_dv_reference.json').then(response=>{if(!response.ok)throw Error('Reference data unavailable');return response.json();}).catch(error=>{references=null;throw error;});
   const data=await references;if(version!==selection)return;const rows=byId('dvBudgetReferences');rows.replaceChildren();
   const missions=data.missions.filter(item=>item.parent===parent);
   if(!missions.length)rows.textContent='No verified same-destination orbiter budget is bundled for '+(parent||'this body')+'. Use the calculator below with your own spacecraft assumptions.';
   for(const item of missions){const section=document.createElement('section'),title=document.createElement('h3'),text=document.createElement('p'),link=document.createElement('a');title.textContent=item.name;text.textContent=item.figures;link.textContent=item.source_label;link.href=item.source_url;link.target='_blank';link.rel='noopener';section.className='dv-budget-reference';section.append(title,text,link);if(item.mass_source_url){const mass=document.createElement('a');mass.textContent='NASA spacecraft mass reference';mass.href=item.mass_source_url;mass.target='_blank';mass.rel='noopener';section.append(document.createTextNode(' · '),mass);}rows.append(section);}
  }catch(error){if(version===selection)byId('dvBudgetReferences').textContent=error.message;}
  await loadCurves;
 }
 function renderLaunch(wetKg){
  const list=byId('dvBudgetLaunchList'),status=byId('dvBudgetLaunchStatus');list.replaceChildren();
  if(!Number.isFinite(launch.c3)||launch.c3<0){status.textContent='Open this tour from its interplanetary candidate to check launch capacity.';return;}
  if(launch.departure!=='Earth'){status.textContent='These launcher curves apply to Earth departure; no Earth-launch match is inferred for '+(launch.departure||'an unknown departure body')+'.';return;}
  if(!curves){status.textContent='Loading cached launch capacity curves…';return;}
  const extra=byId('dvBudgetLaunchExtra').value.trim(),mass=launchMass(wetKg,extra===''?NaN:Number(extra)),options=launchOptions(curves,launch.c3,mass);
  status.textContent=format(mass)+' kg at launch'+(Number(extra)===0?' (lower-bound screening; no cruise allowance entered)':'')+' · '+options.eligible.length+' configurations meet this mass in the cached chart.'+(options.eligible.length?'':' '+(options.known?'None of the tabulated capacities reaches this mass.':'No capacity coverage at this C3.'))+(options.unknown.length?' '+options.unknown.length+' configurations have no coverage here.':'');
  if(!options.eligible.length)return;
  const table=document.createElement('table'),head=document.createElement('thead'),hr=document.createElement('tr'),body=document.createElement('tbody');
  for(const title of ['Launcher / configuration','Payload capacity · kg','Margin · kg','Data source']){const th=document.createElement('th');th.textContent=title;hr.append(th);}head.append(hr);
  for(const row of options.eligible){const tr=document.createElement('tr');for(const text of [row.vehicle,MissionMetrics.launchCapacityValue(row),format(row.capacity_kg-mass),MissionMetrics.launchCapacitySource(row)]){const td=document.createElement('td');td.textContent=text;tr.append(td);}body.append(tr);}
  table.append(head,body);list.append(table);
 }
 function update(){try{
  const result=estimate({deltaVMps:budget.capture+budget.targeting,ispSeconds:Number(byId('dvBudgetIsp').value),massKg:Number(byId('dvBudgetMass').value),massKind:byId('dvBudgetMassKind').value,reserveMps:Number(byId('dvBudgetReserve').value)});
  byId('dvBudgetEstimate').textContent='Required propellant (fuel + oxidizer): '+format(result.propellantKg)+' kg ('+format(result.propellantFraction*100)+'%). Initial wet mass: '+format(result.wetKg)+' kg. Final retained mass: '+format(result.dryKg)+' kg. Assumed Δv including your added reserve: '+format(result.deltaVMps)+' m/s.';
  renderLaunch(result.wetKg);
 }catch(error){byId('dvBudgetEstimate').textContent=error.message;byId('dvBudgetLaunchStatus').textContent='Check mass and propellant inputs before comparing launch vehicles.';byId('dvBudgetLaunchList').replaceChildren();}}
 window.RoLaMGASBudgetInfo={open};
 document.addEventListener('DOMContentLoaded',()=>{for(const id of ['dvBudgetIsp','dvBudgetMass','dvBudgetMassKind','dvBudgetReserve','dvBudgetLaunchExtra'])byId(id).addEventListener('input',update);byId('dvBudgetClose').onclick=()=>byId('dvBudgetDialog').close();});
})();
