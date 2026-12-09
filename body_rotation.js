/* Mean IAU orientation, evaluated at the simulation epoch in ECLIPJ2000.
 * Display only: omitted periodic terms/libration do not change trajectory states.
 */
(() => {
 'use strict';
 let models={};const rad=Math.PI/180,eps=23.439291111*rad;
 const ecliptic=v=>[v[0],Math.cos(eps)*v[1]+Math.sin(eps)*v[2],-Math.sin(eps)*v[1]+Math.cos(eps)*v[2]];
 const cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
 const poly=(a,t)=>a.reduceRight((sum,v)=>sum*t+v,0);
 function basis(name,jd){
  const model=models[name];if(!model||!Number.isFinite(jd))return null;
  const days=jd-2451545,centuries=days/36525,ra=poly(model.ra,centuries)*rad,dec=poly(model.dec,centuries)*rad;
  const w=((poly(model.pm,days)%360)+360)%360*rad;
  const pole=[Math.cos(dec)*Math.cos(ra),Math.cos(dec)*Math.sin(ra),Math.sin(dec)];
  const node=[-Math.sin(ra),Math.cos(ra),0],q=cross(pole,node);
  const x=node.map((v,i)=>Math.cos(w)*v+Math.sin(w)*q[i]),y=cross(pole,x);
  return {x:ecliptic(x),y:ecliptic(y),pole:ecliptic(pole)};
 }
 window.RoLaMGASRotation={basis,setModels:value=>{models=value;}};
 const source=typeof document==='undefined'?null:document.currentScript?.dataset.source;
 fetch(source||'/gui_assets/body_rotation.json').then(r=>{if(!r.ok)throw Error('Rotation data unavailable');return r.json();}).then(data=>{models=data.bodies;window.dispatchEvent(new Event('rolamgas-textures-ready'));}).catch(()=>{});
})();
