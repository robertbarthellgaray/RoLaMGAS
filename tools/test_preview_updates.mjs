import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import test from 'node:test';
const root=new URL('../',import.meta.url),read=name=>fs.readFileSync(new URL(name,root),'utf8');

function errors(){const context={window:{}};vm.createContext(context);vm.runInContext(read('api_errors.js'),context);return context.window.RoLaMGASApiErrors;}
const response=(data,ok=true,status=200)=>({ok,status,statusText:ok?'OK':'Bad request',text:async()=>JSON.stringify(data)});
test('progress diagnostics remain status payloads; real API errors have readable text',async()=>{
 const api=errors();
 for(const state of ['running','failed','finished']){
  const data=await api.read(response({state,error:{message:'A targeting leg failed'},preview:{paths:[]}}));
  assert.equal(data.state,state);
 }
 assert.equal((await api.read(response({state:'running',error:{}}))).state,'running');
 await assert.rejects(api.read(response({error:{message:'Moon vectors unavailable'}},false,400)),/Moon vectors unavailable/);
 await assert.rejects(api.read(response({error:{detail:'No saved branch'}})),/No saved branch/);
 assert.equal(api.message({message:'Try again'}),'Try again');
 assert.equal(api.message({}),'Unknown error');
 await assert.rejects(api.read({ok:false,status:502,statusText:'Bad gateway',text:async()=>'<html>Connection interrupted</html>'}),/502: Connection interrupted/);
});
test('temporary progress read failure retries and preserves the active computation',async()=>{
 const source=read('system_ops_gui.js'),body=source.slice(source.indexOf(' async function refresh(){'),source.indexOf(' async function loadScene('));
 const statuses=[],scheduled=[],ui={source:{run:'saved',candidate:'abc'},starting:false,generation:7,active:true,preview:{preserved:true}};
 const context={window:{RoLaMGASApiErrors:errors()},ui,URLSearchParams,clearTimeout:()=>{},setTimeout:(callback,ms)=>{scheduled.push({callback,ms});return 42;},byId:()=>({hidden:false}),api:async()=>{throw {detail:'Temporary connection reset'};},setStatus:(...args)=>statuses.push(args)};
 vm.createContext(context);vm.runInContext(body,context);await context.refresh();
 assert.equal(ui.active,true);assert.equal(ui.preview.preserved,true);assert.equal(scheduled[0].ms,3000);assert.equal(ui.timer,42);
 assert.match(statuses[0][0],/Temporary connection reset/);assert.doesNotMatch(statuses[0][0],/\[object Object\]/);
});
function rotation(){const context={window:{},fetch:()=>new Promise(()=>{})};vm.createContext(context);vm.runInContext(read('body_rotation.js'),context);const rotation=context.window.RoLaMGASRotation;rotation.setModels(JSON.parse(read('gui_assets/body_rotation.json')).bodies);return rotation;}
const dot=(a,b)=>a.reduce((s,v,i)=>s+v*b[i],0),cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
test('rotation basis is orthonormal in ECLIPJ2000 and uses independent moon poles',()=>{
 const api=rotation();
 for(const name of Object.keys(JSON.parse(read('gui_assets/body_rotation.json')).bodies)){
  const b=api.basis(name,2470000.25);for(const v of [b.x,b.y,b.pole])assert.ok(Math.abs(Math.hypot(...v)-1)<1e-12,name);
  assert.ok(Math.abs(dot(b.x,b.y))<1e-12);assert.ok(dot(cross(b.x,b.y),b.pole)>1-1e-12);
 }
 const earth=api.basis('Earth',2451545);assert.ok(Math.abs(earth.pole[2]-Math.cos(23.439291111*Math.PI/180))<1e-12);
 assert.ok(dot(api.basis('Neptune',2451545).pole,api.basis('Triton',2451545).pole)<.99999);
 assert.equal(api.basis('Unknown body',2451545),null);assert.equal(api.basis('Earth',undefined),null);
});
test('Earth advances by a quarter turn and Venus rotates in the opposite sense',()=>{
 const api=rotation(),jd=2451545;
 const earth=api.basis('Earth',jd),after=api.basis('Earth',jd+90/360.9856235);
 assert.ok(Math.abs(dot(earth.x,after.x))<1e-7);assert.ok(dot(cross(earth.x,after.x),earth.pole)>.99999);
 const venus=api.basis('Venus',jd),later=api.basis('Venus',jd+1);
 assert.ok(dot(cross(venus.x,later.x),venus.pole)<0);
});
test('interplanetary preview reuses the sphere renderer, correct event epoch and sunlight',()=>{
 const calls=[],draws=[],events={};
 const context={window:{SystemTourGeometry:{create:()=>({canvas:{},render:scene=>{calls.push(scene);return true;}})},addEventListener:(name,fn)=>events[name]=fn},console};
 vm.createContext(context);vm.runInContext(read('planet_preview.js'),context);
 const ctx={save:()=>{},beginPath:()=>{},arc:()=>{},clip:()=>{},drawImage:(...args)=>draws.push(args),restore:()=>{}};
 assert.equal(context.window.RoLaMGASPlanetPreview.draw(ctx,'Saturn',200,100,8,{jd:2460000,light:[-1,0,0],view:'xz'}),true);
 assert.equal(calls[0].jd,2460000);assert.equal(calls[0].bodies[0].name,'Saturn');assert.equal(calls[0].light[0],-1);assert.equal(draws.length,1);
 assert.equal(calls[0].axes([0,1,0])[2],-1);
});
