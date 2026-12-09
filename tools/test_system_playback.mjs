import test from 'node:test';import assert from 'node:assert/strict';import vm from 'node:vm';import fs from 'node:fs';
const source=fs.readFileSync(new URL('../system_ops_view.js',import.meta.url),'utf8');
function fixture(span,speedValue='1'){
 const frames=[],storage=new Map(),context={window:{addEventListener(){}},console,requestAnimationFrame:f=>frames.push(f),localStorage:{getItem:k=>storage.get(k),setItem:(k,v)=>storage.set(k,v)}};
 vm.createContext(context);vm.runInContext(source,context);
 const events={},canvas={style:{},addEventListener(){},getBoundingClientRect:()=>({width:0,height:0})},slider={value:'0',addEventListener:(n,f)=>events[n]=f},play={},speed={value:speedValue,options:[{value:'1'},{value:'0.25'},{value:'30'}],addEventListener:(n,f)=>events['speed-'+n]=f};
 const viewer=context.window.SystemTourView.create({canvas,slider,epoch:{},note:{},play,speed,getPreview:()=>({start_jd_tdb:2460000,end_jd_tdb:2460000+span,paths:[]}),getView:()=> '3d',ui:{zoom:1,pan:[0,0]},changed(){}});
 viewer.render();play.onclick();let now=1000;frames.shift()(now);
 return {slider,speed,play,events,advance(seconds){for(let i=0;i<seconds*10;i++){now+=100;frames.shift()(now);}},get days(){return Number(slider.value)/1000*span;}};
}
test('default playback advances one simulated day per real second for both short and multi-year tours',()=>{
 for(const span of [10,1000]){const q=fixture(span);q.advance(1);assert.ok(Math.abs(q.days-1)<1e-9);}
});
test('changing speed preserves the current epoch and applies the new scale immediately',()=>{
 const q=fixture(1000);q.advance(1);q.speed.value='0.25';q.advance(2);assert.ok(Math.abs(q.days-1.5)<1e-9);q.speed.value='30';q.advance(1);assert.ok(Math.abs(q.days-31.5)<1e-9);
});
test('manual scrubbing pauses playback',()=>{const q=fixture(10);q.advance(1);q.events.input();assert.equal(q.play.textContent,'▶ Play');});
