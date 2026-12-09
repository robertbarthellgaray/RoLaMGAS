/* Reuse the system sphere shader for bounded-size encounter markers. */
(() => {
 'use strict';let renderer=null,failed=false;
 function redraw(){if(typeof window.drawPlot==='function')requestAnimationFrame(window.drawPlot);}
 window.addEventListener('rolamgas-textures-ready',redraw);
 function draw(context,body,x,y,radius,{jd,light,view='xy'}={}){
  if(failed)return false;
  try{
   renderer??=window.SystemTourGeometry?.create(redraw);
   if(!renderer){failed=true;return false;}
   const axes=v=>view==='xz'?[v[0],v[2],-v[1]]:view==='yz'?[v[1],v[2],v[0]]:view==='iso'?[(v[0]-v[1])/Math.sqrt(2),(v[0]+v[1])/Math.sqrt(6)+v[2]*Math.sqrt(2/3),(-v[0]-v[1]+v[2])/Math.sqrt(3)]:v;
   const ok=renderer.render({width:96,height:96,ratio:1,extent:1,scale:44,center:[48,48],is3d:false,axes,lines:[],bodies:[{name:body,parent:true,position:[0,0,0],physicalRadius:1}],parent:body,planetRadius:1,pole:window.RoLaMGASRotation?.basis(body,jd)?.pole||[0,0,1],light:light||[1,0,0],showRings:false,jd});
   if(!ok)return false;
   context.save();context.beginPath();context.arc(x,y,radius,0,2*Math.PI);context.clip();context.drawImage(renderer.canvas,4,4,88,88,x-radius,y-radius,radius*2,radius*2);context.restore();return true;
  }catch(error){failed=true;console.warn('Planet textures unavailable',error);return false;}
 }
 window.RoLaMGASPlanetPreview={draw};
})();
