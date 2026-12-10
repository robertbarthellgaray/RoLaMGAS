import test from 'node:test';import assert from 'node:assert/strict';import fs from 'node:fs';import vm from 'node:vm';
const root=new URL('../',import.meta.url),read=name=>fs.readFileSync(new URL(name,root),'utf8');
function pure(file,key){const ctx={window:{},document:{addEventListener:()=>{}}};vm.createContext(ctx);vm.runInContext(read(file),ctx);return ctx.window[key];}
test('TDB calendar is independent of local time zone and validates dates and coverage',()=>{
 const time=pure('viewer_time.js','RoLaMGASTime');assert.equal(time.parse('2000-01-01T12:00:00'),2451545);
 assert.equal(time.parse('2000-01-01 12-00-00'),2451545);assert.equal(time.input(2451545),'2000-01-01T12:00:00');
 for(const value of ['2026-02-30T10:00:00','2026-01-01T24:00:00','2026-00-01T01:00:00','not a date'])assert.throws(()=>time.parse(value));
 assert.equal(time.fraction(12,10,14),.5);assert.throws(()=>time.fraction(9,10,14),/within/);
});
test('saved tour order uses modification time or flyby count with deterministic ties',()=>{
 const api=pure('tour_library.js','RoLaMGASTours'),rows=[{id:'a',modified_unix:10,flybys:30},{id:'b',modified_unix:20,flybys:2},{id:'c',modified_unix:5,flybys:50}];
 assert.equal([...rows].sort(api.compare('modified')).map(x=>x.id).join(''),'bac');assert.equal([...rows].sort(api.compare('flybys')).map(x=>x.id).join(''),'cab');
 assert.equal(api.modified({started_unix:8}),8);
});
test('rocket equation returns consistent wet/dry solutions and accounts for an explicit reserve',()=>{
 const api=pure('mission_budget.js','RoLaMGASPropellant'),wet=api.estimate({deltaVMps:2000,ispSeconds:318,massKg:5000});
 assert.ok(wet.propellantKg>2300&&wet.propellantKg<2400);
 const dry=api.estimate({deltaVMps:2000,ispSeconds:318,massKg:wet.dryKg,massKind:'dry'});assert.ok(Math.abs(dry.wetKg-5000)<1e-9);
 assert.equal(api.estimate({deltaVMps:0,ispSeconds:318,massKg:5000}).propellantKg,0);
 assert.ok(api.estimate({deltaVMps:2000,reserveMps:100,ispSeconds:318,massKg:5000}).propellantKg>wet.propellantKg);
 assert.throws(()=>api.estimate({deltaVMps:1000,ispSeconds:0,massKg:5000}));
});
test('budget examples stay on the selected destination, including after cached-data reuse',async()=>{
 const nodes=new Map();const node=tag=>({tag,children:[],textContent:'',value:'',append(...items){this.children.push(...items);},replaceChildren(...items){this.children=items;this.textContent='';},showModal(){},addEventListener(){}});
 const get=id=>{if(!nodes.has(id))nodes.set(id,node('div'));return nodes.get(id);};
 for(const [id,value]of Object.entries({dvBudgetIsp:'318',dvBudgetMass:'5000',dvBudgetMassKind:'wet',dvBudgetReserve:'0'}))get(id).value=value;
 let requests=0;const context={window:{},document:{getElementById:get,createElement:node,createTextNode:text=>({textContent:text}),addEventListener(){}},fetch:async url=>{requests++;return {ok:true,json:async()=>JSON.parse(read(url.slice(1)))};}};
 vm.createContext(context);vm.runInContext(read('mission_budget.js'),context);
 const open=context.window.RoLaMGASBudgetInfo.open;
 for(const [parent,name,count]of [['Jupiter','Galileo',3],['Saturn','Cassini',1],['Uranus','Uranus Orbiter',1],['Neptune','T-OWS',1],['Mars','Mars Reconnaissance',1]]){await open({parent,capture_burn_mps:1000,total_correction_mps:100});const sections=get('dvBudgetReferences').children;assert.equal(sections.length,count);assert.match(sections[0].children[0].textContent,new RegExp(name));}
 await open({parent:'Eris',capture_burn_mps:1000});assert.equal(get('dvBudgetReferences').children.length,0);assert.match(get('dvBudgetReferences').textContent,/No verified same-destination/);assert.equal(requests,2);
});
test('playback advances despite a quantized slider, and a date seek positions craft and moons together',()=>{
 const time=pure('viewer_time.js','RoLaMGASTime'),queue=[],scenes=[];
 function control(){return {value:'',dataset:{},style:{},addEventListener(name,fn){this[name]=fn;},setCustomValidity(text){this.validity=text;}};}
 const slider=control();let value=1000;Object.defineProperty(slider,'value',{get:()=>String(value),set:v=>value=Math.round(Number(v)*10)/10});
 const canvas=control();canvas.getBoundingClientRect=()=>({width:800,height:600});canvas.getContext=()=>new Proxy({},{get:()=>()=>{}});
 const play=control(),dateInput=control(),dateGo=control(),dateStatus=control(),epoch=control(),note=control();
 const start=2460000,end=start+3652.5,p={parent:'Saturn',planet_radius_km:60000,paths:[{points:[[1e6,0,0],[2e6,1e6,0]],dates_jd_tdb:[start,end]}],moon_orbits:[{name:'Titan',radius_km:2575,points:[[1e6,0,0],[0,1e6,0]]}],moon_tracks:[{name:'Titan',dates_jd_tdb:[start,end],states_km_kms:[[1e6,0,0,0,0,0],[0,1e6,0,0,0,0]]}]};
 const context={window:{addEventListener:()=>{},RoLaMGASTime:time,SystemTourGeometry:{create:()=>({canvas:{dataset:{}},gl:{isContextLost:()=>false},render:scene=>{scenes.push(scene);return true;}})}},document:{activeElement:null},devicePixelRatio:1,requestAnimationFrame:fn=>queue.push(fn),console};
 vm.createContext(context);vm.runInContext(read('system_ops_view.js'),context);
 const viewer=context.window.SystemTourView.create({canvas,slider,epoch,note,play,dateInput,dateGo,dateStatus,speed:{value:'1',options:[],addEventListener:()=>{}},getPreview:()=>p,getView:()=>'xy',ui:{zoom:1,pan:[0,0]},changed:()=>viewer.render()});
 viewer.render();play.onclick();for(let i=0;i<61;i++){const frame=queue.shift();assert.ok(frame);frame(1000+i*16);}
 assert.ok(Number(canvas.dataset.jdTdb)>start+.9,'old slider-based clock remained at the starting date');
 dateInput.value=time.input(start+1800.25);dateGo.onclick();const scene=scenes.at(-1);assert.ok(Math.abs(scene.jd-start-1800.25)<1e-9);assert.ok(scene.craft[0]>1e6&&scene.craft[0]<2e6);assert.ok(scene.bodies.some(b=>b.name==='Titan'));
 const previous=scene.jd;dateInput.value=time.input(start-1);dateGo.onclick();assert.match(dateStatus.textContent,/within/);assert.equal(scenes.at(-1).jd,previous);
 viewer.pause();
});


test('launcher screening uses unrounded capacities and excludes missing coverage',()=>{
 const ctx={window:{},document:{addEventListener(){}}};vm.createContext(ctx);vm.runInContext(read('mission_metrics.js'),ctx);vm.runInContext(read('mission_budget.js'),ctx);
 const api=ctx.window.RoLaMGASPropellant,chart={vehicles:[{vehicle:'barely short',points:[[10,4999.9]],display_rounding_kg:100},{vehicle:'exact fit',points:[[10,5000]]},{vehicle:'larger',points:[[10,6000]]},{vehicle:'unknown',points:[[20,9000]]}]};
 const result=api.launchOptions(chart,10,5000);assert.equal(result.eligible.map(r=>r.vehicle).join(','),'larger,exact fit');assert.equal(result.known,3);assert.equal(result.unknown.length,1);
 assert.equal(api.launchOptions(chart,0,5000).eligible.length,0);assert.equal(api.launchOptions(chart,null,5000).eligible.length,0);
 assert.equal(api.launchMass(5000,250),5250);assert.throws(()=>api.launchMass(5000,-1));
 const wet=api.estimate({deltaVMps:1000,ispSeconds:318,massKg:5000,massKind:'dry'}).wetKg;assert.ok(api.launchMass(wet,1000)>7800);
});

test('moon-tour marker opens its exact owner and tolerates partially written summaries',()=>{
 const api=pure('tour_library.js','RoLaMGASTours');let opened=null,stopped=false;
 const doc={createElement:()=>({setAttribute(key,value){this[key]=value;}})};
 assert.equal(api.badge(doc,{},'a',()=>{}),null);
 const badge=api.badge(doc,{total:1,validated:1,best:{job:'exact',flybys:54}},'a',owner=>opened=owner);
 assert.match(badge.className,/compact/);assert.match(badge.title,/54 flybys/);badge.onclick({stopPropagation(){stopped=true;}});assert.equal(opened.job,'exact');assert.equal(stopped,true);
 const pending=api.badge(doc,{total:1,validated:1},'b',()=>assert.fail());assert.equal(pending.disabled,true);pending.onclick({stopPropagation(){}});
});


test('clicking the displayed moon-tour epoch edits the same timeline, with validation and cancel',()=>{
 const time=pure('viewer_time.js','RoLaMGASTime');let context,viewer;
 const control=()=>({value:'1000',dataset:{},style:{},hidden:false,disabled:false,addEventListener(n,fn){this[n]=fn;},setCustomValidity(v){this.validity=v;},focus(){context.document.activeElement=this;},select(){}});
 const canvas=control();canvas.getBoundingClientRect=()=>({width:800,height:600});canvas.getContext=()=>new Proxy({},{get:()=>()=>{}});
 const slider=control(),epoch=control(),dateInput=control(),dateStatus=control(),play=control();dateInput.type='text';dateInput.hidden=true;
 const p={parent:'Jupiter',planet_radius_km:71492,paths:[{points:[[1e6,0,0],[2e6,1e6,0]],dates_jd_tdb:[2460000,2460100]}],moon_orbits:[]};
 context={window:{addEventListener(){},RoLaMGASTime:time,SystemTourGeometry:{create:()=>({canvas:{dataset:{}},gl:{isContextLost:()=>false},render:()=>true})}},document:{activeElement:null},devicePixelRatio:1,requestAnimationFrame(){},console};
 vm.createContext(context);vm.runInContext(read('system_ops_view.js'),context);
 viewer=context.window.SystemTourView.create({canvas,slider,epoch,note:control(),play,dateInput,dateStatus,getPreview:()=>p,getView:()=>'xy',ui:{zoom:1,pan:[0,0]},changed:()=>viewer.render()});
 viewer.render();epoch.onclick();assert.equal(epoch.hidden,true);assert.equal(dateInput.hidden,false);
 dateInput.value='2023-03-06 18-00-00';dateInput.keydown({key:'Enter',preventDefault(){}});assert.equal(dateInput.hidden,true);assert.equal(epoch.hidden,false);assert.ok(Math.abs(Number(canvas.dataset.jdTdb)-time.parse(dateInput.value))<1e-9);
 const saved=Number(canvas.dataset.jdTdb);epoch.onclick();dateInput.value='2000-01-01 00-00-00';dateInput.keydown({key:'Enter',preventDefault(){}});assert.match(dateStatus.textContent,/within/);assert.equal(dateInput.hidden,false);assert.equal(Number(canvas.dataset.jdTdb),saved);
 dateInput.keydown({key:'Escape',preventDefault(){}});assert.equal(epoch.hidden,false);assert.equal(Number(canvas.dataset.jdTdb),saved);assert.equal(dateStatus.textContent,'');
 epoch.onclick();dateInput.value='2023-03-07 18-00-00';dateInput.blur();assert.ok(Number(canvas.dataset.jdTdb)>saved);assert.equal(dateInput.hidden,true);
});

test('new tour revisions follow the endpoint until an explicit seek, then preserve user time',()=>{
 const time=pure('viewer_time.js','RoLaMGASTime');
 const control=()=>({value:'0',dataset:{},style:{},addEventListener(n,fn){this[n]=fn;},setCustomValidity(){}});
 const canvas=control();canvas.getBoundingClientRect=()=>({width:800,height:600});canvas.getContext=()=>new Proxy({},{get:()=>()=>{}});
 const slider=control(),epoch=control(),play=control();
 let p={start_jd_tdb:2460000,end_jd_tdb:2460100,scene_only:true,paths:[]};
 const context={window:{addEventListener(){},RoLaMGASTime:time,SystemTourGeometry:{create:()=>({canvas:{dataset:{}},gl:{isContextLost:()=>false},render:()=>true})}},document:{activeElement:null},devicePixelRatio:1,requestAnimationFrame(){},console};
 vm.createContext(context);vm.runInContext(read('system_ops_view.js'),context);
 const viewer=context.window.SystemTourView.create({canvas,slider,epoch,note:control(),play,getPreview:()=>p,getView:()=>'xy',ui:{zoom:1,pan:[0,0]},changed:()=>viewer.render()});
 viewer.render();assert.equal(slider.value,'1000');assert.equal(Number(canvas.dataset.jdTdb),2460100);
 p={...p,scene_only:false,end_jd_tdb:2460200};viewer.render();assert.equal(Number(canvas.dataset.jdTdb),2460200);
 p={...p,end_jd_tdb:2460300};viewer.render();assert.equal(slider.value,'1000');assert.equal(Number(canvas.dataset.jdTdb),2460300);
 slider.value='500';slider.input();const chosen=Number(canvas.dataset.jdTdb);
 p={...p,end_jd_tdb:2460400};viewer.render();assert.equal(Number(canvas.dataset.jdTdb),chosen);
 viewer.reset();viewer.render();assert.equal(slider.value,'1000');assert.equal(Number(canvas.dataset.jdTdb),2460400);
});
