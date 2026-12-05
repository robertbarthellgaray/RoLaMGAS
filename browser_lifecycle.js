/* Keep the local backend alive while an app tab is open; close after the last tab. */
(() => {
 const bytes=new Uint8Array(16);crypto.getRandomValues(bytes);
 const tab=Array.from(bytes,b=>b.toString(16).padStart(2,'0')).join('');
 let closed=false;
 function payload(event){return {tab,event,visible:document.visibilityState!=='hidden'};}
 function alive(){if(closed||!state.boot?.token)return;api('/api/browser-tab',payload('alive')).catch(()=>{});}
 const timer=setInterval(alive,5000);
 const startup=setInterval(()=>{if(state.boot?.token){clearInterval(startup);alive();}},100);
 document.addEventListener('visibilitychange',alive);
 window.addEventListener('pageshow',()=>{closed=false;alive();});
 window.addEventListener('pagehide',event=>{
  if(event.persisted){alive();return;}
  closed=true;clearInterval(timer);clearInterval(startup);
  if(!state.boot?.token)return;
  const body=JSON.stringify({...payload('close'),token:state.boot.token});
  const queued=navigator.sendBeacon?.('/api/browser-tab',new Blob([body],{type:'application/json'}));
  if(!queued)fetch('/api/browser-tab',{method:'POST',headers:{'Content-Type':'application/json','X-Explorer-Token':state.boot.token},body,keepalive:true}).catch(()=>{});
 });
})();
