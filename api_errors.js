/* Status responses may carry structured diagnostics without being API failures. */
(() => {
 'use strict';
 function message(value,fallback='Unknown error'){
  if(typeof value==='string')return value.trim()||fallback;
  if(value==null)return fallback;
  if(typeof value==='object'){
   for(const key of ['message','detail','error','reason'])if(value[key]!=null&&value[key]!==value){const text=message(value[key],'');if(text)return text;}
   try{const text=JSON.stringify(value);return text&&text!=='{}'?text:fallback;}catch{return fallback;}
  }
  return String(value);
 }
 async function read(response){
  const raw=await response.text();let data;
  try{data=JSON.parse(raw);}catch{throw Error('HTTP '+response.status+': '+(raw.replace(/<[^>]*>/g,' ').trim().slice(0,240)||response.statusText||'Invalid JSON response'));}
  const statusPayload=data&&typeof data==='object'&&typeof data.state==='string';
  if(!response.ok||(!statusPayload&&data?.error))throw Error(message(data?.error,response.statusText||'Request failed'));
  return data;
 }
 window.RoLaMGASApiErrors={message,read};
})();
