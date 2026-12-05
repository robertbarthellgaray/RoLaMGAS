// Saved duty-averaged electric schedule; never infer thrust from orbit shape.
const calendar=jd=>new Date(Math.round((jd-2440587.5)*86400)*1000).toISOString().slice(0,19)+' TDB';
export function engineEvents(candidate){
 const timeline=candidate.propulsion_timeline||candidate.community_record?.electric?.timeline||candidate.desktop_record?.electric?.timeline||[];
 const spans=[];
 for(const row of [...timeline].sort((a,b)=>a.start_jd_tdb-b.start_jd_tdb)){
  const a=row.start_jd_tdb,b=row.end_jd_tdb,state=row.engine_state;
  if(!Number.isFinite(a)||!Number.isFinite(b)||b<=a||!['ON','OFF'].includes(state))continue;
  const previous=spans.at(-1);
  if(previous&&previous.engine_state===state&&Math.abs(previous.end_jd_tdb-a)<1e-8)previous.end_jd_tdb=b;
  else spans.push({start_jd_tdb:a,end_jd_tdb:b,engine_state:state});
 }
 const events=[];let last='OFF';
 for(const row of spans){
  if(row.engine_state!==last){
   events.push({jd:row.start_jd_tdb,date:calendar(row.start_jd_tdb),kind:'Thruster '+row.engine_state,engine_state:row.engine_state,
    detail:row.engine_state==='ON'?'Electric thrust begins (duty-averaged model)':'Coast begins'});
   last=row.engine_state;
  }
 }
 if(last==='ON'&&spans.length){const jd=spans.at(-1).end_jd_tdb;events.push({jd,date:calendar(jd),kind:'Thruster OFF',engine_state:'OFF',detail:'End of saved electric replay'});}
 return events;
}
