import test from 'node:test';import assert from 'node:assert/strict';import vm from 'node:vm';import fs from 'node:fs';
const root=new URL('../',import.meta.url),read=name=>fs.readFileSync(new URL(name,root),'utf8');
const ctx={window:{},console};vm.createContext(ctx);vm.runInContext(read('system_ops_view.js'),ctx);
test('unresolved dots preserve the actual moon radius; zoom reveals physical-sized spheres',()=>{
 const shape=ctx.window.SystemTourView.moonAppearance;
 const tiny=shape(600,.001),large=shape(600,.1),unknown=shape(null,.1);
 assert.equal(tiny.physicalRadius,600);assert.equal(tiny.radius,2.5);assert.equal(tiny.unresolved,true);
 assert.equal(large.physicalRadius,600);assert.equal(large.radius,60);assert.equal(large.unresolved,false);
 assert.equal(unknown.physicalRadius,0);assert.equal(unknown.unresolved,true);
 assert.equal(shape(600,.1,2).radius,120);
});
test('bundled maps match their checksums and permitted licenses',async()=>{
 const {createHash}=await import('node:crypto');
 const manifest=JSON.parse(read('gui_assets/body_textures/manifest.json'));
 for(const [name,row] of Object.entries(manifest.textures)){
  assert.match(row.license,/^(CC0-1\.0|CC-BY-(?:SA-)?[34]\.0|LicenseRef-Public-Domain)$/);
  const file='gui_assets/body_textures/'+row.url.split('/').at(-1),bytes=fs.readFileSync(new URL(file,root));
  assert.equal(createHash('sha256').update(bytes).digest('hex'),row.sha256,name);
  assert.ok(read(file+'.license').includes(row.license));
 }
 for(const body of ['Pluto','Charon','Triton','Ariel','Europa','Callisto'])assert.ok(manifest.textures[body]);
});
test('WebGL uses point primitives for unresolved moons and textured meshes for resolved moons',()=>{
 const calls=[],loads=[],uniforms=[],constants={POINTS:0,TRIANGLES:4,LINES:1,LINE_STRIP:3};
 const gl=new Proxy({...constants,isContextLost:()=>false,getShaderParameter:()=>true,getProgramParameter:()=>true,getShaderInfoLog:()=>'',getProgramInfoLog:()=>'',getUniformLocation:(_,n)=>n,getAttribLocation:(_,n)=>n==='aPosition'?0:1,drawArrays:(mode,first,count)=>calls.push({mode,count}),uniform1f:(name,value)=>uniforms.push({name,value})},{get:(o,key)=>key in o?o[key]:key.startsWith('create')?()=>({}):()=>{}});
 const canvas={getContext:()=>gl,dataset:{}};
 const context={window:{RoLaMGASBodyTextures:{Triton:'/triton.jpg'}},document:{createElement:()=>canvas},Image:class{set src(url){loads.push(url);this.onload();}},console};
 vm.createContext(context);vm.runInContext(read('system_ops_gl.js'),context);
 const renderer=context.window.SystemTourGeometry.create();
 const scene={width:800,height:600,ratio:1,extent:1e6,scale:.001,center:[400,300],is3d:true,axes:v=>v,lines:[],bodies:[{name:'Neptune',parent:true,position:[0,0,0],physicalRadius:24764},{name:'Triton',position:[1e5,0,0],physicalRadius:1353,unresolved:true}],parent:'Neptune',planetRadius:24764,pole:[0,0,1],light:[1,0,0]};
 renderer.render(scene);
 assert.equal(calls.filter(c=>c.mode===gl.POINTS).length,1);assert.equal(loads.includes('/triton.jpg'),false);
 calls.length=0;scene.bodies[1].unresolved=false;renderer.render(scene);
 assert.equal(calls.filter(c=>c.mode===gl.TRIANGLES).length,2);assert.ok(loads.includes('/triton.jpg'));
 for(const [body,file] of Object.entries({Mars:'zula_mars.jpg',Jupiter:'zula_jupiter.jpg',Neptune:'zula_neptune.jpg',Saturn:'zula_saturn.png',Uranus:'zula_uranus.png'})){
  scene.parent=body;scene.bodies=[{name:body,parent:true,position:[0,0,0],physicalRadius:10000}];renderer.render(scene);
  assert.ok(loads.includes('/gui_assets/planet_textures/'+file),body+' should request the supplied map with its original file type');assert.equal(uniforms.filter(v=>v.name==='uFlipU').at(-1).value,body==='Jupiter'?1:0);
 }
});
