/* Calendar fields are TDB labels, never converted through the browser time zone. */
(() => {
 'use strict';
 function parse(value){
  const m=String(value).trim().match(/^(\d{4})-(\d{2})-(\d{2})[T ](\d{2})[:-](\d{2})(?:[:-](\d{2})(?:\.(\d{1,3}))?)?$/);
  if(!m)throw Error('Enter YYYY-MM-DD HH:MM:SS in TDB.');
  const [y,month,d,h,min,s]=m.slice(1,7).map(v=>Number(v||0)),ms=Number((m[7]||'').padEnd(3,'0'));
  const t=new Date(0);t.setUTCFullYear(y,month-1,d);t.setUTCHours(h,min,s,ms);
  if(t.getUTCFullYear()!==y||t.getUTCMonth()!==month-1||t.getUTCDate()!==d||t.getUTCHours()!==h||t.getUTCMinutes()!==min||t.getUTCSeconds()!==s)throw Error('Invalid calendar date or time.');
  return t.getTime()/86400000+2440587.5;
 }
 function input(jd){if(!Number.isFinite(jd))return '';return new Date(Math.round((jd-2440587.5)*86400)*1000).toISOString().slice(0,19);}
 function fraction(jd,start,end){if(![jd,start,end].every(Number.isFinite)||end<=start)throw Error('Playback time range is unavailable.');if(jd<start-1e-9||jd>end+1e-9)throw Error('Choose a date within '+input(start).replace('T',' ')+' through '+input(end).replace('T',' ')+' TDB.');return Math.max(0,Math.min(1,(jd-start)/(end-start)));}
 window.RoLaMGASTime={parse,input,fraction};
})();
