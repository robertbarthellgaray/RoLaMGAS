// Bounded science-only transfer files; no scripts, executables, logs or model assets.
const enc=new TextEncoder(),HEX=/^[a-f0-9]{64}$/;
const json=(v,status=200)=>Response.json(v,{status});
async function bounded(stream,cap){const parts=[];let n=0;const r=stream.getReader();for(;;){const {value,done}=await r.read();if(done)break;n+=value.length;if(n>cap){await r.cancel();throw Error('Mission size limit exceeded');}parts.push(value);}const out=new Uint8Array(n);let p=0;for(const b of parts){out.set(b,p);p+=b.length;}return out;}
async function hash(bytes){return [...new Uint8Array(await crypto.subtle.digest('SHA-256',bytes))].map(v=>v.toString(16).padStart(2,'0')).join('');}
function decode64(s){if(typeof s!=='string'||!/^[A-Za-z0-9+/]*={0,2}$/.test(s))throw Error('Invalid base64');return Uint8Array.from(atob(s),c=>c.charCodeAt(0));}
const scienceNames=/^(?:study\/(?:source_candidate|source_config|report|preview)\.json|study\/(?:trajectory\.(?:csv|xyzv)|burns\.csv|encounters\.csv)|cruise\/(?:trajectory\.(?:csv|xyzv)|integration_report\.json|arrival_state\.json|burns\.csv|encounters\.csv|finite_targeting\.json)|electric\/(?:plan\.json|options\.json|electric_report\.json|trajectory\.(?:csv|xyzv)|mission_events\.(?:json|csv)|propulsion_timeline\.csv|thrust_schedule\.csv|leg_\d{2}_controls\.json)|cache\/(?:[A-Za-z0-9_.-]+\/)*[A-Za-z0-9_.-]+\.npz)$/;
function noLocalPaths(v){if(typeof v==='string'&&(/^[A-Za-z]:[\\/]/.test(v)||v.startsWith('\\\\')||/^\/(?:Users|home)\//.test(v)))throw Error('Local paths must be removed before sharing');if(Array.isArray(v))v.forEach(noLocalPaths);else if(v&&typeof v==='object')Object.values(v).forEach(noLocalPaths);}
export async function validateMission(input,validate){
 if(!input||!['moon_tour','electric'].includes(input.kind)||typeof input.label!=='string'||input.label.length>100||Object.keys(input).some(k=>!['source','kind','label','document'].includes(k)))throw Error('Invalid mission request');
 const source=await validate(input.source),doc=input.document;
 if(doc?.version!==1||doc.encoding!=='gzip+base64'||doc.format!==(input.kind==='electric'?'rolamgas-electric-mission':'rolamgas-system-mission'))throw Error('Unsupported mission format');
 const packed=decode64(doc.payload);if(packed.length>10000000||await hash(packed)!==doc.sha256)throw Error('Mission checksum/size mismatch');
 const payload=JSON.parse(new TextDecoder().decode(await bounded(new Blob([packed]).stream().pipeThrough(new DecompressionStream('gzip')),22000000)));
 if(!/^[a-f0-9]{12}$/.test(payload.candidate)||!/^[a-f0-9]{12}$/.test(payload.job)||!payload.files||Array.isArray(payload.files)||Object.keys(payload.files).length>500)throw Error('Invalid mission manifest');
 const decoded=new Map();let total=0;
 for(const [name,item] of Object.entries(payload.files)){
  if(!scienceNames.test(name)||name.split('/').some(p=>p==='..'))throw Error('Unsupported science file');
  const data=decode64(item.data);total+=data.length;if(total>18000000||await hash(data)!==item.sha256)throw Error('Science member checksum/size mismatch');
  if(name.endsWith('.json')){const value=JSON.parse(new TextDecoder().decode(data));noLocalPaths(value);decoded.set(name,value);}
  else if(name.endsWith('.xyzv')||name.endsWith('.csv')){if(!/^[\x09\x0a\x0d\x20-\x7e]*$/.test(new TextDecoder().decode(data)))throw Error('Invalid science text');}
 }
 let details;
 if(input.kind==='moon_tour'){
  const report=decoded.get('study/report.json'),q=decoded.get('study/source_candidate.json'),up=decoded.get('cruise/integration_report.json');
  if(!report?.complete||report.numerical_validation_passed!==true||report.passes_moon_altitude_floor===false||q?.id!==payload.candidate||up?.numerical_validation_passed!==true||q.sequence!==source.sequence)throw Error('Moon mission requires a validated cruise and tour');
  for(const name of ['study/trajectory.csv','study/trajectory.xyzv','study/preview.json','cruise/trajectory.xyzv','cruise/arrival_state.json'])if(!payload.files[name])throw Error('Incomplete moon mission');
  details={parent:report.parent,flybys:report.count,tour_start:report.start_jd_tdb,tour_end:report.end_jd_tdb};
 }else{
  const report=decoded.get('electric/electric_report.json'),plan=decoded.get('electric/plan.json');
  if(source.propulsion_mode!=='electric'||report?.feasible!==true||plan?.sequence!==source.sequence||!payload.files['electric/trajectory.xyzv']||!decoded.has('electric/options.json'))throw Error('Electric mission requires a replayed finite-thrust solution');
  details={parent:plan.nodes.at(-1).body,flybys:Math.max(0,plan.nodes.length-2)};
 }
 return {source,document:doc,kind:input.kind,label:input.label,details};
}
export async function missionStore(request,env,validate,encounterKey){
 const url=new URL(request.url);
 if(!env.EXPORTS)return json({error:'Mission file storage unavailable'},503);
 if(url.pathname==='/v1/missions'&&request.method==='PUT'){
  // Stream large portable science capsules. Client validates every numeric file on
  // import; the service verifies the registered source, format, bounds and R2 hash.
  const candidate=url.searchParams.get('candidate'),id=url.searchParams.get('sha256'),size=Number(request.headers.get('Content-Length'));
  if(!HEX.test(candidate||'')||!HEX.test(id||'')||!Number.isSafeInteger(size)||size<100||size>110000000||request.headers.get('Content-Type')!=='application/json')throw Error('Invalid mission upload bounds');
  const linked=await env.DB.prepare('SELECT id,payload FROM candidates WHERE id=?1').bind(candidate).first();if(!linked)return json({error:'Share source first'},409);
  const metaText=request.headers.get('X-RoLaMGAS-Metadata')||'';if(metaText.length>4000)throw Error('Mission metadata too large');
  const m=JSON.parse(new TextDecoder().decode(decode64(metaText)));
  if(Object.keys(m).some(k=>!['kind','label','parent','flybys','tour_start','tour_end','complete','numerical_validation_passed'].includes(k))||!['moon_tour','electric'].includes(m.kind)||typeof m.label!=='string'||m.label.length>100||typeof m.parent!=='string'||!/^[A-Za-z0-9 ()_.-]{1,160}$/.test(m.parent)||!Number.isInteger(m.flybys)||m.flybys<0||m.flybys>10000||m.complete!==true||m.numerical_validation_passed!==true)throw Error('Invalid submitted mission summary');
  if(m.kind==='moon_tour'&&(!Number.isFinite(m.tour_start)||!Number.isFinite(m.tour_end)||m.tour_start<2e6||m.tour_end<=m.tour_start||m.tour_end>3e6))throw Error('Invalid tour dates');
  if(m.kind==='electric'&&JSON.parse(linked.payload).propulsion_mode!=='electric')throw Error('Electric source required');
  const key='missions/'+id+'.json';if(await env.EXPORTS.head(key))return json({mission_id:id,candidate_id:linked.id,duplicate:true});
  const budget=await env.DB.prepare('INSERT INTO daily_budget(day,submissions) VALUES(?1,1) ON CONFLICT(day) DO UPDATE SET submissions=submissions+1 WHERE submissions<100 RETURNING submissions').bind('missions:'+new Date().toISOString().slice(0,10)).first();if(!budget)return json({error:'Daily mission-sharing budget reached'},429);
  const reader=request.body.getReader(),first=await reader.read();
  const prefix=new TextDecoder().decode(first.value?.slice(0,200));
  const expected=m.kind==='electric'?'rolamgas-electric-mission':'rolamgas-system-mission';
  if(first.done||!prefix.startsWith('{"format":"'+expected+'","version":1,"encoding":"gzip+base64",')){await reader.cancel();throw Error('Invalid portable science capsule');}
  const summary={id,candidate_id:linked.id,kind:m.kind,label:m.label,parent:m.parent,flybys:m.flybys,tour_start:m.tour_start,tour_end:m.tour_end,added_at:new Date().toISOString(),verification:'Submitted client validation; every member is checked again by the importing desktop app'};
  const fixed=new FixedLengthStream(size),writer=fixed.writable.getWriter();
  const pump=(async()=>{let count=first.value.length;try{await writer.write(first.value);for(;;){const part=await reader.read();if(part.done)break;count+=part.value.length;if(count>size)throw Error('Mission body exceeds declared length');await writer.write(part.value);}if(count!==size)throw Error('Truncated mission upload');await writer.close();}catch(e){await writer.abort(e);await reader.cancel();throw e;}})();
  await Promise.all([env.EXPORTS.put(key,fixed.readable,{sha256:id,httpMetadata:{contentType:'application/json'},customMetadata:{summary:JSON.stringify(summary)}}),pump]);
  await env.DB.prepare('INSERT INTO shared_missions(id,candidate_id,kind,added_at,summary) VALUES(?1,?2,?3,?4,?5) ON CONFLICT(id) DO NOTHING').bind(id,linked.id,m.kind,summary.added_at,JSON.stringify(summary)).run();
  return json({mission_id:id,candidate_id:linked.id,summary});
 }
 if(url.pathname==='/v1/missions'&&request.method==='GET'){
  const candidate=url.searchParams.get('candidate');if(candidate&&!HEX.test(candidate))return json({error:'Invalid candidate'},400);
  const result=await env.DB.prepare('SELECT summary FROM shared_missions'+(candidate?' WHERE candidate_id=?1':'')+' ORDER BY added_at DESC LIMIT 200').bind(...(candidate?[candidate]:[])).all();
  return json({missions:result.results.map(r=>JSON.parse(r.summary))});
 }
 if(url.pathname==='/v1/missions'&&request.method==='POST'){
  if(request.headers.get('Content-Type')!=='application/gzip')return json({error:'Use gzip science mission'},415);
  const raw=await bounded(request.body,12000000),body=JSON.parse(new TextDecoder().decode(await bounded(new Blob([raw]).stream().pipeThrough(new DecompressionStream('gzip')),22000000)));
  const data=await validateMission(body,validate),source=data.source;
  const linked=await env.DB.prepare('SELECT id FROM candidates WHERE id=?1 OR encounter_key=?2 LIMIT 1').bind(source.id,encounterKey(source)).first();if(!linked)return json({error:'Share source candidate first'},409);
  const bytes=enc.encode(JSON.stringify(data.document)),id=await hash(bytes),key='missions/'+id+'.json';
  if(await env.EXPORTS.head(key))return json({mission_id:id,candidate_id:linked.id,duplicate:true});
  const budget=await env.DB.prepare('INSERT INTO daily_budget(day,submissions) VALUES(?1,1) ON CONFLICT(day) DO UPDATE SET submissions=submissions+1 WHERE submissions<100 RETURNING submissions').bind('missions:'+new Date().toISOString().slice(0,10)).first();if(!budget)return json({error:'Daily mission-sharing budget reached; local file is safe'},429);
  const summary={id,candidate_id:linked.id,kind:data.kind,label:data.label,added_at:new Date().toISOString(),...data.details};
  await env.EXPORTS.put(key,bytes,{httpMetadata:{contentType:'application/json'},customMetadata:{summary:JSON.stringify(summary)}});
  await env.DB.prepare('INSERT INTO shared_missions(id,candidate_id,kind,added_at,summary) VALUES(?1,?2,?3,?4,?5)').bind(id,linked.id,data.kind,summary.added_at,JSON.stringify(summary)).run();
  return json({mission_id:id,candidate_id:linked.id,summary});
 }
 const match=url.pathname.match(/^\/v1\/missions\/([a-f0-9]{64})\.json$/);
 if(request.method==='GET'&&match){const o=await env.EXPORTS.get('missions/'+match[1]+'.json');if(!o)return json({error:'Mission not found'},404);return new Response(o.body,{headers:{'Content-Type':'application/json','Content-Disposition':'attachment; filename="RoLaMGAS-mission-'+match[1].slice(0,12)+'.json"','Cache-Control':'public, max-age=31536000, immutable','X-Content-Type-Options':'nosniff'}});}
 return json({error:'Mission not found'},404);
}
