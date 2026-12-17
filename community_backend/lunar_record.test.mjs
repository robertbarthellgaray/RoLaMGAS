import test from 'node:test';import assert from 'node:assert/strict';import {readFileSync} from 'node:fs';
import worker,{validate} from './worker.mjs';import {localEnv} from './local_server.mjs';
import {caseFor,summaryFor,thumbnailFor,trajectoryRows} from '../docs/community.js';import {transferDocument} from '../docs/desktop_transfer.js';import {combinedMismatch} from '../docs/mismatch_screen.js';
const fixture=kind=>JSON.parse(readFileSync(new URL('../test_fixtures/lunar_shared_'+kind+'.json',import.meta.url)));
const post=(env,records)=>worker.fetch(new Request('https://example.test/v1/candidates',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({candidates:records})}),env);
for(const kind of ['early','paired'])test(kind+' lunar route survives API, web preview, and desktop download',async()=>{
 const env=localEnv(),record=fixture(kind);
 try{
  const response=await post(env,[record]);assert.equal(response.status,200,JSON.stringify(await response.clone().json()));
  const receipt=await response.json(),response2=await worker.fetch(new Request('https://example.test/v1/candidates?target=599&max_c3=18&max_years=10'),env),records=(await response2.json()).candidates;
  assert.equal(records.length,1);const saved=records[0];assert.equal(saved.id,receipt.ids[0]);assert.deepEqual(saved.lunar_solution,record.lunar_solution);
  const c=caseFor(saved);assert.equal(c.bodies[1],'Moon');assert.equal(c.lunar_route,true);assert.equal(c.flybys[0].body,'Moon');
  assert.equal(c.events[1].jd,record.dates_jd_tdb[1]);assert.equal(c.burns.length,record.lunar_solution.dsm_legs.length);
  assert.ok(c.paths.some(p=>p.times.length===saved.lunar_preview.states.length));assert.ok(thumbnailFor(saved).startsWith('data:image/svg+xml,'));
  const d=transferDocument(c);assert.deepEqual(d.trajectory.lunar_solution,record.lunar_solution);assert.ok(d.settings.sequences[0].includes('Mo'));
  assert.equal(combinedMismatch(c,saved).red,false);assert.ok(trajectoryRows(saved).some(r=>r[0]===record.dates_jd_tdb[1]));
  // Same-day duplicates update the existing slot rather than inflating the library.
  await post(env,[structuredClone(record)]);assert.equal(env.database.prepare('SELECT COUNT(*) AS n FROM candidates').get().n,1);
  const worse=structuredClone(record);worse.metrics.launch_c3_km2_s2+=1;worse.lunar_solution.controls[3]+=.0001;
  assert.equal((await(await post(env,[worse])).json()).ids[0],saved.id);
 }finally{env.database.close();}
});
test('missing finite geometry, private fields, invalid lunar timing and false costs are rejected',async()=>{
 for(const mutate of [r=>delete r.lunar_solution,r=>delete r.lunar_preview,r=>r.lunar_solution.path='C:/private',r=>r.lunar_solution.reference.token='private',r=>r.dates_jd_tdb[1]=r.dates_jd_tdb[0]+3,r=>r.body_ids[1]='399',r=>r.lunar_preview.states[2][1]=NaN,r=>r.lunar_preview.flybys[0].altitude_km=-1,r=>r.lunar_preview.states.pop(),r=>r.lunar_preview.burns.push({jd:r.dates_jd_tdb[1],magnitude_kms:10,r:[0,0,0]})]){
  const r=fixture('early');mutate(r);await assert.rejects(()=>validate(r));
 }
 const r=fixture('paired');r.dates_jd_tdb[2]=r.dates_jd_tdb[1]+3;await assert.rejects(()=>validate(r),/48 hours/);
});
test('lunar IDs include finite controls and keep ordinary chemical identity unchanged',async()=>{
 const a=fixture('early'),b=structuredClone(a);b.lunar_solution.controls[3]+=.0001;
 assert.notEqual((await validate(a)).id,(await validate(b)).id);
 const c=summaryFor(await validate(a));assert.equal(c.target,'Jupiter');assert.ok(c.sequence.includes('Mo'));
});
test('sequence-filtered lookup avoids paging through unrelated Jupiter routes',async()=>{
 const env=localEnv();try{
  await post(env,[fixture('early'),fixture('paired')]);
  const get=async sequences=>worker.fetch(new Request('https://example.test/v1/candidates?target=599&sequences='+encodeURIComponent(sequences)),env);
  assert.equal((await(await get('EMoVEEJ')).json()).candidates.length,1);
  assert.equal((await(await get('EMoVEEJ,EdvMoEVdvEdvEdvJ')).json()).candidates.length,2);
  assert.equal((await(await get('EJ')).json()).candidates.length,0);
  assert.equal((await get("EJ');DROP TABLE candidates;--")).status,400);
 }finally{env.database.close();}
});

test('Earth-first return preserves event order and rejects a detached lunar encounter',async()=>{
 const r=fixture('paired');
 r.sequence=r.sequence.replace('MoE','EMo');
 [r.body_ids[1],r.body_ids[2]]=[r.body_ids[2],r.body_ids[1]];
 [r.lunar_preview.event_states[1],r.lunar_preview.event_states[2]]=[r.lunar_preview.event_states[2],r.lunar_preview.event_states[1]];
 const candidate=await validate(r);
 const c=caseFor(candidate);
 assert.deepEqual(c.bodies.slice(0,3),['Earth','Earth','Moon']);
 assert.deepEqual(c.flybys.slice(0,2).map(f=>f.body),['Earth','Moon']);
 assert.deepEqual(transferDocument(c).trajectory.body_ids,r.body_ids);
 const wrong=structuredClone(r);wrong.body_ids[1]='301';
 await assert.rejects(()=>validate(wrong),/identities/);
 const late=structuredClone(r);late.dates_jd_tdb[2]=late.dates_jd_tdb[1]+3;
 await assert.rejects(()=>validate(late),/48 hours/);
 const badBurn=structuredClone(r);badBurn.lunar_preview.burns[0].jd=r.dates_jd_tdb[2];
 await assert.rejects(()=>validate(badBurn),/before Earth/);
});
