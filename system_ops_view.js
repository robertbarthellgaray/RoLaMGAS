/* Interactive planet-centered camera and time-resolved preview. No solver states are modified. */
(() => {
 'use strict';
 const dot=(a,b)=>a.reduce((s,v,i)=>s+v*b[i],0),cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]],norm=a=>Math.hypot(...a),unit=a=>{const n=norm(a);return n?a.map(v=>v/n):[0,0,1];};
 // Presentation only: saved source epochs, CSV/XYZV and API values are untouched.
 function displayDates(value){return String(value??'').replace(/\b(\d{4}-\d{2}-\d{2})(?:[T ](\d{2})[:-](\d{2})(?:[:-](\d{2})(?:\.\d+)?)?)?(Z|[+-]\d{2}:?\d{2}|\s+(?:TDB|UTC))?/g,(_,day,h,m,s,zone)=>day+' '+(h||'00')+'-'+(m||'00')+'-'+(s||'00')+(zone==='Z'||zone==='+00:00'||zone==='+0000'?' UTC':zone?' '+zone.trim():''));}
 const calendar=jd=>displayDates(new Date(Math.round((jd-2440587.5)*86400)*1000).toISOString().replace('Z',' TDB'));
 const savedUtc=seconds=>Number.isFinite(seconds)?displayDates(new Date(seconds*1000).toISOString()):'Unknown date';
 window.SystemTourDates={text:displayDates,tdb:calendar,utc:savedUtc};
 function interpolate(times,points,t){
  if(t<=times[0])return points[0];if(t>=times.at(-1))return points.at(-1);
  let lo=0,hi=times.length-1;while(hi-lo>1){const mid=(hi+lo)>>1;if(times[mid]<=t)lo=mid;else hi=mid;}
  const f=(t-times[lo])/(times[hi]-times[lo]);return points[lo].map((x,i)=>x+(points[hi][i]-x)*f);
 }

 const colors={Mercury:'#9c9690',Venus:'#dbc39b',Earth:'#74a7db',Mars:'#b97451',Pluto:'#c5b5a5',Eris:'#d5d2cd',Jupiter:'#c8a17b',Saturn:'#d5c18d',Uranus:'#92d0d3',Neptune:'#527acb',Io:'#d5b466',Europa:'#bcae91',Ganymede:'#9b9184',Callisto:'#897e70',Titan:'#d3a05c',Titania:'#aaa6a0',Oberon:'#9d938c',Ariel:'#b9b6b0',Umbriel:'#807d78',Miranda:'#b8b5ac',Triton:'#bab3af'};
 const sphereCache=new Map();
 function spherePixels(size,color,light){
  const rgb=[1,3,5].map(i=>parseInt(color.slice(i,i+2),16)),data=new Uint8ClampedArray(size*size*4),L=unit(light);
  for(let py=0;py<size;py++)for(let px=0;px<size;px++){
   const x=2*(px+.5)/size-1,y=1-2*(py+.5)/size,d=x*x+y*y;if(d>1)continue;
   const z=Math.sqrt(1-d),diffuse=Math.max(0,x*L[0]+y*L[1]+z*L[2]),shade=.055+.945*diffuse,i=(py*size+px)*4;
   for(let k=0;k<3;k++)data[i+k]=Math.round(rgb[k]*shade);data[i+3]=255;
  }return data;
 }
 function sphere(c,q,r,color,light){
  const size=Math.max(12,Math.min(96,Math.ceil(r*2))),L=light||[0,0,1],key=[size,color,...L.map(v=>Math.round(v*70))].join('|');let image=sphereCache.get(key);
  if(!image){const canvas=document.createElement('canvas');canvas.width=canvas.height=size;const ctx=canvas.getContext('2d');ctx.putImageData(new ImageData(spherePixels(size,color,L),size,size),0,0);image=canvas;sphereCache.set(key,image);if(sphereCache.size>100)sphereCache.delete(sphereCache.keys().next().value);}
  c.drawImage(image,q[0]-r,q[1]-r,2*r,2*r);c.beginPath();c.arc(...q,r,0,2*Math.PI);c.strokeStyle='#5c646a';c.lineWidth=.7;c.stroke();
 }
 function trackState(track,t){
  const dates=track.dates_jd_tdb,rows=track.states_km_kms;if(!dates?.length||t<dates[0]||t>dates.at(-1))return null;
  let lo=0,hi=dates.length-1;while(hi-lo>1){const m=(lo+hi)>>1;if(dates[m]<=t)lo=m;else hi=m;}
  if(lo===hi)return rows[lo].slice(0,3);
  const dt=(dates[hi]-dates[lo])*86400,u=(t-dates[lo])/(dates[hi]-dates[lo]),a=rows[lo],b=rows[hi];
  return [0,1,2].map(k=>(2*u**3-3*u*u+1)*a[k]+(u**3-2*u*u+u)*dt*a[k+3]+(-2*u**3+3*u*u)*b[k]+(u**3-u*u)*dt*b[k+3]);
 }
 // Split projected line segments at body depths so near-side paths can pass
 // in front of a planet while far-side paths are hidden behind its marker.
 function splitDepthSegment(a,b,planes){
  const dz=b[2]-a[2],cuts=[0,1];if(Math.abs(dz)>1e-14)for(const z of planes){const u=(z-a[2])/dz;if(u>1e-10&&u<1-1e-10)cuts.push(u);}cuts.sort((x,y)=>x-y);
  const at=u=>a.map((v,k)=>v+(b[k]-v)*u),out=[];
  for(let i=1;i<cuts.length;i++){if(cuts[i]-cuts[i-1]<1e-12)continue;const z=a[2]+dz*(cuts[i]+cuts[i-1])/2;let layer=0;while(layer<planes.length&&planes[layer]<=z)layer++;out.push({layer,a:at(cuts[i-1]),b:at(cuts[i])});}return out;
 }
 function markerRadius(radiusKm,scale,lens=1,orbitalRadiusKm=null){
  if(orbitalRadiusKm==null)return Math.max(2,Math.min(26,radiusKm*scale*lens));
  return Math.max(1,Math.min(6,Math.max(2,Math.sqrt(radiusKm||1)/12),orbitalRadiusKm*scale*lens*.035));
 }
 function moonAppearance(radiusKm,scale,lens=1){
  const physicalRadius=Math.max(0,Number(radiusKm)||0),projected=physicalRadius*scale*lens;
  return {physicalRadius,radius:Math.max(2.5,projected),unresolved:projected<2.5};
 }
 // Inclination comparison planes must never flip the physical system view.
 function viewPole(p){
  if(p.view_pole_vector)return unit(p.view_pole_vector);
  if(p.planet_pole_vector){const north=unit(p.planet_pole_vector);return p.parent==='Uranus'?north.map(v=>-v):north;}
  return unit(p.pole_vector||[0,0,1]);
 }
 function capturePlaneEstimate(state,pole,mu,apo,capMps){
  const r=state.slice(0,3),v=state.slice(3),rr=norm(r),radial=unit(r),north=unit(pole);
  if(!(rr>0&&apo>rr&&mu>0&&capMps>=0))return null;
  const tangent=v.map((a,i)=>a-dot(v,radial)*radial[i]);if(norm(tangent)<1e-10)return null;
  const old=unit(tangent),target=cross(north,radial),toward=norm(target)>1e-12?unit(target):old;
  const angle=Math.atan2(dot(radial,cross(old,toward)),dot(old,toward)),speed=Math.sqrt(mu*(2/rr-2/(rr+apo)));
  const velocity=f=>old.map((a,i)=>speed*(a*Math.cos(angle*f)+cross(radial,old)[i]*Math.sin(angle*f)));
  const cost=f=>norm(velocity(f).map((a,i)=>a-v[i]))*1000;
  const inc=velocity=>Math.acos(Math.max(-1,Math.min(1,dot(unit(cross(r,velocity)),north))))*180/Math.PI;
  const minimum=cost(0),floor=Math.asin(Math.min(1,Math.abs(dot(radial,north))))*180/Math.PI;
  if(capMps<minimum-1e-6)return {minimum_capture_mps:minimum,fixed_position_floor_deg:floor,feasible:false,incoming_inclination_deg:inc(v)};
  let lo=0,hi=1;for(let i=0;i<52;i++){const mid=(lo+hi)/2;if(cost(mid)<=capMps)lo=mid;else hi=mid;}
  return {minimum_capture_mps:minimum,fixed_position_floor_deg:floor,feasible:true,incoming_inclination_deg:inc(v),best_capture_inclination_deg:inc(velocity(lo)),capture_mps:cost(lo)};
 }
 function create({canvas,slider,epoch,note,play,speed,dateInput,dateGo,dateStatus,getPreview,getView,ui,changed}){
  let yaw=-.55,pitch=.5,drag=null,playing=false,lastFrame=0,preview=null,paths=[],first=0,last=1,legacy=false,editingDate=false,progress=Number(slider.value)/1000;
  const speedKey='rolamgas-system-playback-days-per-second';
  if(speed){try{const saved=localStorage.getItem(speedKey);if([...speed.options].some(o=>o.value===saved))speed.value=saved;}catch{}speed.addEventListener('change',()=>{try{localStorage.setItem(speedKey,speed.value);}catch{}});}
  const daysPerSecond=()=>{const value=Number(speed?.value??1);return Number.isFinite(value)&&value>0?value:1;};
  window.addEventListener('rolamgas-textures-ready',changed);
  let meshRenderer=null;try{meshRenderer=window.SystemTourGeometry?.create(changed);}catch(error){console.warn('3D geometry renderer unavailable',error);}
  const reset=()=>{editingDate=false;if(dateInput&&!dateGo){dateInput.hidden=true;epoch.hidden=false;}if(dateStatus)dateStatus.textContent='';yaw=-.55;pitch=.5;drag=null;ui.zoom=1;ui.pan=[0,0];progress=1;preview=null;slider.value='1000';playing=false;play.textContent='▶ Play';changed();};
  function prepare(p){
   if(p===preview)return;const previousTime=first+(last-first)*progress,hadPreview=!!preview,wasScene=preview?.scene_only;preview=p;legacy=false;
   paths=(p?.paths||[]).filter(s=>s.points?.length).map(s=>{const count=s.points.length,exact=s.dates_jd_tdb?.length===count;legacy||=!exact;return {...s,times:exact?s.dates_jd_tdb:Array.from({length:count},(_,i)=>s.start_jd_tdb+(s.end_jd_tdb-s.start_jd_tdb)*i/Math.max(1,count-1))};});
   first=paths[0]?.times[0]??p?.start_jd_tdb??0;last=paths.at(-1)?.times.at(-1)??p?.end_jd_tdb??first;
   if(p?.scene_only&&!wasScene)progress=0;else if(wasScene&&!p?.scene_only)progress=1;else if(hadPreview&&last>first)progress=Math.max(0,Math.min(1,(previousTime-first)/(last-first)));
   slider.value=String(progress*1000);slider.disabled=!p||last<=first;play.disabled=!p||last<=first;
   if(dateInput){dateInput.min=window.RoLaMGASTime.input(first);dateInput.max=window.RoLaMGASTime.input(last);dateInput.disabled=!p||last<=first;}if(dateGo)dateGo.disabled=!p||last<=first;epoch.disabled=!p||last<=first;
  }
  function render(){
   const p=getPreview();prepare(p);const rect=canvas.getBoundingClientRect(),w=rect.width,h=rect.height;if(w<10||h<10)return;
   const ratio=Math.min(devicePixelRatio||1,2);canvas.width=Math.round(w*ratio);canvas.height=Math.round(h*ratio);const c=canvas.getContext('2d');c.scale(ratio,ratio);c.fillStyle='#000';c.fillRect(0,0,w,h);c.font='13px "Exo 2", sans-serif';
   if(!p){c.fillStyle='#9ba5ab';c.fillText('Waiting for the new tour’s trajectory samples…',24,h/2);epoch.textContent='Playback time · waiting for trajectory';return;}
   const t=first+(last-first)*progress;canvas.dataset.jdTdb=String(t);if(dateInput&&document.activeElement!==dateInput)dateInput.value=dateInput.type==='text'?calendar(t).replace(/ TDB$/,''):window.RoLaMGASTime.input(t);canvas.dataset.viewPole=JSON.stringify(viewPole(p));epoch.textContent=calendar(t)+' · JD '+t.toFixed(8)+(legacy?' · legacy preview timing is approximate':'');
   const pole=viewPole(p),ref=Math.abs(pole[0])<.9?[1,0,0]:[0,1,0],x=unit(ref.map((v,i)=>v-dot(ref,pole)*pole[i])),y=cross(pole,x),mode=getView(),is3d=['3d','iso'].includes(mode);
   const all=paths.flatMap(s=>s.points).concat((p.moon_orbits||[]).flatMap(s=>s.points||[]));
   const radius=all.reduce((r,v)=>Math.max(r,norm(v)),3*(p.planet_radius_km||1)),scale=Math.min(w-100,h-90)/(2*radius)*ui.zoom,center=[w/2+ui.pan[0],h/2+ui.pan[1]];
   function axes(v){const e=[dot(v,x),dot(v,y),dot(v,pole)];if(mode==='xz')return[e[0],e[2],-e[1]];if(!is3d)return e;const a=e[0]*Math.cos(yaw)-e[1]*Math.sin(yaw),b=e[0]*Math.sin(yaw)+e[1]*Math.cos(yaw);return[a,b*Math.cos(pitch)-e[2]*Math.sin(pitch),b*Math.sin(pitch)+e[2]*Math.cos(pitch)];}
   const lensAt=e=>is3d?4*radius/(4*radius-e[2]):1;
   function project(e){const lens=lensAt(e);return[center[0]+e[0]*scale*lens,center[1]-e[1]*scale*lens];}
   function point(v){return project(axes(v));}
   const gpu=!!meshRenderer&&!meshRenderer.gl.isContextLost(),glLines=[];const bodies=[{name:p.parent||'Planet',parent:true,position:[0,0,0],physicalRadius:p.planet_radius_km||1,radius:(p.planet_radius_km||1)*scale,color:colors[p.parent]}];
   for(const orbit of p.moon_orbits||[]){const track=(p.moon_tracks||[]).find(m=>m.name===orbit.name),position=track?trackState(track,t):orbit.points?.[0];if(position)bodies.push({name:orbit.name+(track?'':' · snapshot'),textureName:orbit.name,position,...moonAppearance(orbit.radius_km,scale,lensAt(axes(position))),color:colors[orbit.name]});}
   for(const body of bodies)body.depth=axes(body.position)[2];bodies.sort((a,b)=>a.depth-b.depth);
   const planes=[...new Set(bodies.map(b=>b.depth))],layers=Array.from({length:planes.length+1},()=>new Map());
   function line(points,color,width=1){
    if(points.length<2)return;if(gpu){glLines.push({points,color,width});return;}const key=color+'|'+width;let previous=axes(points[0]);
    for(let i=1;i<points.length;i++){const current=axes(points[i]);for(const part of splitDepthSegment(previous,current,planes)){let item=layers[part.layer].get(key);if(!item){item={color,width,segments:[]};layers[part.layer].set(key,item);}item.segments.push([project(part.a),project(part.b)]);}previous=current;}
   }
   for(const orbit of p.moon_orbits||[])line(orbit.points||[],'#3c4750');
   let craft=null;
   for(const arc of paths){if(t<arc.times[0])continue;const visible=arc.points.filter((_,i)=>arc.times[i]<=t);craft=interpolate(arc.times,arc.points,t);if(t<arc.times.at(-1))visible.push(craft);line(visible,arc.kind==='moon'?'#ffbd77':'#8cddd4',arc.kind==='moon'?2.6:1.8);}
   const sun=p.sunlight||[];const sunVector=sun.length&&t>=sun[0].jd_tdb&&t<=sun.at(-1).jd_tdb?interpolate(sun.map(s=>s.jd_tdb),sun.map(s=>s.to_sun_km),t):null;
   if(gpu){const events=(p.events||[]).filter(e=>Number(e.julian_date_tdb)<=t).map(e=>({position:e.position_km||e.position,color:'#ffbd77'})).filter(e=>Array.isArray(e.position));const drawn=meshRenderer.render({width:w,height:h,ratio,extent:radius,scale,center,is3d,axes,lines:glLines,bodies,craft,events,parent:p.parent,planetRadius:p.planet_radius_km||1,pole:p.planet_pole_vector||p.pole_vector||[0,0,1],light:sunVector,showRings:true,jd:t});if(drawn){c.drawImage(meshRenderer.canvas,0,0,w,h);canvas.dataset.renderer='webgl-mesh';canvas.dataset.planetTexture=meshRenderer.canvas.dataset.planetTexture||'';canvas.dataset.planetRadiusKm=String(p.planet_radius_km||1);}}
   else for(let i=0;i<layers.length;i++){
    for(const item of layers[i].values()){c.beginPath();for(const [a,b] of item.segments){c.moveTo(...a);c.lineTo(...b);}c.strokeStyle=item.color;c.lineWidth=item.width;c.stroke();}
    if(i<planes.length)for(const body of bodies)if(body.depth===planes[i]){const light=sunVector?axes(unit(sunVector.map((v,k)=>v-body.position[k]))):null;if(body.unresolved){const q=point(body.position);c.fillStyle=body.color||'#e4edf3';c.beginPath();c.arc(q[0],q[1],2.5,0,2*Math.PI);c.fill();}else sphere(c,point(body.position),body.radius,body.color||'#b5bfc5',light);}
   }
   for(const body of bodies){const q=point(body.position);c.fillStyle='#c5cdd2';c.fillText(body.name,q[0]+body.radius+4,q[1]-body.radius-3);}
   for(const event of p.events||[]){if(Number(event.julian_date_tdb)>t)continue;const v=event.position_km||event.position;if(!Array.isArray(v))continue;const q=point(v);if(!gpu){c.beginPath();c.arc(...q,3.5,0,Math.PI*2);c.fillStyle=String(event.kind).includes('burn')||String(event.kind).includes('capture')?'#ff8f82':'#ffbd77';c.fill();}c.fillText((event.body||'')+(event.date?' '+displayDates(event.date):''),q[0]+5,q[1]-6);}
   if(craft){const q=point(craft);if(!gpu){c.beginPath();c.arc(...q,5,0,Math.PI*2);c.fillStyle='#fff';c.fill();}c.fillStyle='#fff';c.fillText('Spacecraft',q[0]+8,q[1]+16);}
   c.fillStyle=sunVector?'#a8c9c0':'#9ba5ab';c.fillText(sunVector?'Lighting: JPL Sun direction':'Lighting unavailable · neutral preview',Math.max(12,w-255),28);
   c.strokeStyle='#94a2ac';c.beginPath();c.moveTo(22,h-33);c.lineTo(122,h-33);c.stroke();c.fillStyle='#94a2ac';c.fillText(Math.round(100/scale).toLocaleString()+' km',22,h-13);
   note.textContent='';
  }
  canvas.addEventListener('contextmenu',e=>e.preventDefault());canvas.style.touchAction='none';
  canvas.addEventListener('pointerdown',e=>{e.preventDefault();drag={x:e.clientX,y:e.clientY,pan:[...ui.pan],yaw,pitch,rotate:e.button===0&&['3d','iso'].includes(getView())&&!e.shiftKey};canvas.setPointerCapture(e.pointerId);});
  canvas.addEventListener('pointermove',e=>{if(!drag)return;const dx=e.clientX-drag.x,dy=e.clientY-drag.y;if(drag.rotate){yaw=drag.yaw+dx*.006;pitch=Math.max(-Math.PI/2+.01,Math.min(Math.PI/2-.01,drag.pitch+dy*.006));}else ui.pan=[drag.pan[0]+dx,drag.pan[1]+dy];changed();});
  for(const name of ['pointerup','pointercancel','lostpointercapture'])canvas.addEventListener(name,()=>drag=null);
  slider.addEventListener('input',()=>{progress=Number(slider.value)/1000;playing=false;play.textContent='▶ Play';changed();});
  function frame(now){if(!playing)return;const dt=lastFrame?Math.min(.1,(now-lastFrame)/1000):0;lastFrame=now;progress=Math.min(1,progress+dt*daysPerSecond()/Math.max(last-first,1/86400));slider.value=String(progress*1000);changed();if(progress>=1){playing=false;play.textContent='▶ Play';}else requestAnimationFrame(frame);}
  play.onclick=()=>{playing=!playing;if(playing){if(progress>=1)progress=0;lastFrame=0;requestAnimationFrame(frame);}play.textContent=playing?'Ⅱ Pause':'▶ Play';};
  if(dateInput){
   const closeEditor=()=>{editingDate=false;if(!dateGo){dateInput.hidden=true;epoch.hidden=false;}};
   const go=()=>{try{prepare(getPreview());let t=window.RoLaMGASTime.parse(dateInput.value);if(t===window.RoLaMGASTime.parse(window.RoLaMGASTime.input(first)))t=first;else if(t===window.RoLaMGASTime.parse(window.RoLaMGASTime.input(last)))t=last;progress=window.RoLaMGASTime.fraction(t,first,last);slider.value=String(progress*1000);playing=false;play.textContent='▶ Play';dateInput.setCustomValidity('');if(dateStatus)dateStatus.textContent='';closeEditor();changed();return true;}catch(error){dateInput.setCustomValidity(error.message);if(dateStatus)dateStatus.textContent=error.message;return false;}};
   if(dateGo)dateGo.onclick=go;
   else epoch.onclick=()=>{if(epoch.disabled)return;playing=false;play.textContent='▶ Play';editingDate=true;dateInput.value=calendar(first+(last-first)*progress).replace(/ TDB$/,'');epoch.hidden=true;dateInput.hidden=false;dateInput.focus();dateInput.select();};
   dateInput.addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();go();}else if(e.key==='Escape'){e.preventDefault();dateInput.setCustomValidity('');if(dateStatus)dateStatus.textContent='';closeEditor();changed();}});
   dateInput.addEventListener('blur',()=>{if(editingDate)go();});dateInput.addEventListener('input',()=>dateInput.setCustomValidity(''));
  }

  return {render,reset,pause:()=>{playing=false;play.textContent='▶ Play';}};
 }
 window.SystemTourView={create,interpolate,spherePixels,trackState,splitDepthSegment,markerRadius,moonAppearance,viewPole,capturePlaneEstimate};
})();
