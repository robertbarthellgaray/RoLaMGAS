// Display the finite Moon section; preserve its numeric controls for desktop replay.
const AU=149597870.7;
export function finiteLunarPath(record){const rows=record.lunar_preview.states;return {start:rows[0][0],end:rows.at(-1)[0],times:rows.map(r=>r[0]),points:rows.map(r=>r.slice(1,4).map(x=>x/AU))};}
export function lunarCase(record,base){
 const c=base(record),paths=[...c.paths,finiteLunarPath(record)].sort((a,b)=>a.start-b.start);
 const date=jd=>new Date((jd-2440587.5)*86400000).toISOString().replace('Z',' TDB');
 const events=record.dates_jd_tdb.map((jd,i)=>({body:c.bodies[i],jd,date:date(jd),kind:i===0?'Departure':i===c.bodies.length-1?'Arrival':'Flyby',position_au:record.lunar_preview.event_states[i].slice(0,3).map(x=>x/AU)}));
 const flybys=record.lunar_preview.flybys.map(f=>({...f,body:c.bodies[f.event_index],jd:record.dates_jd_tdb[f.event_index],date:date(record.dates_jd_tdb[f.event_index]),powered_mps:0}));
 const burns=record.lunar_preview.burns.map(b=>({jd:b.jd,date:date(b.jd),kind:'DSM',magnitude_mps:b.magnitude_kms*1000,position_au:b.r.map(x=>x/AU)}));
 return {...c,lunar_route:true,paths,events,flybys,burns,community_record:record,
 note:'Finite Moon encounter with numeric replay controls retained. Submitted client validation; the desktop independently recomputes JPL dynamics before reuse. Later planetary encounters are asymptotic screens. Integrate & export preserves the Moon section and reports additional planetary patch corrections.'};
}
