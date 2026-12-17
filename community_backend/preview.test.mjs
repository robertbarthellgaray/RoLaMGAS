import {readFileSync} from 'node:fs';
import test from 'node:test';
import assert from 'node:assert/strict';
import {position,missionTiming,mergeLibrary,state,caseFor,summaryFor,trajectoryText,fetchUpdates} from '../docs/community.js';

test('public previews apply the Venus-assisted outer-planet policy to legacy records',()=>{
 const r={id:'old',sequence:'EVJ',body_ids:['399','299','599'],dates_jd_tdb:[2460000,2460300,2461000],metrics:{launch_c3_km2_s2:30,total_dsm_kms:0,arrival_vinf_kms:7},classification:'pass'};
 assert.doesNotThrow(()=>summaryFor(r));assert.throws(()=>summaryFor({...r,metrics:{...r.metrics,launch_c3_km2_s2:31}}),/Venus-assisted/);
 assert.doesNotThrow(()=>summaryFor({...r,body_ids:['399','299','199'],metrics:{...r.metrics,launch_c3_km2_s2:31}}));
});
test('public gallery samples two-body arcs with correct circular geometry',()=>{const AU=149597870.7,mu=132712440041.27942,speed=Math.sqrt(mu/AU),period=2*Math.PI*Math.sqrt(AU**3/mu);const r=position([AU,0,0],[0,speed,0],period/4);assert.ok(Math.abs(r[0])<.01);assert.ok(Math.abs(r[1]-AU)<.01);});
test('public gallery handles outbound hyperbolic trajectories',()=>{const r=position([149597870.7,0,0],[0,55,1],60*365.25*86400);assert.ok(r.every(Number.isFinite));assert.ok(Math.hypot(...r)>149597870.7*100);});

test('community calendar dates and flight time come from TDB Julian epochs',()=>{
 const t=missionTiming({dates_jd_tdb:[2463232.5,2463598.5]});assert.equal(t.departure,'2032-01-01');assert.equal(t.arrival,'2033-01-01');assert.equal(t.days,366);assert.equal(t.years,366/365.25);assert.throws(()=>missionTiming({dates_jd_tdb:[2463232.5,2463232.5]}));
});
test('full archive remains browsable beyond the live API result cap',()=>{
 const rows=Array.from({length:130},(_,i)=>({id:String(i),body_ids:['399','599'],metrics:{launch_c3_km2_s2:i}})),live=[{...rows[4],received_at:'2026-11-03T00:00:00Z'}];
 assert.equal(mergeLibrary(rows,live,'599').length,130);assert.equal(mergeLibrary(rows,live,'599',4,7).length,4);assert.equal(mergeLibrary(rows,live,'299').length,0);assert.equal(mergeLibrary(rows,live,'599').find(r=>r.id==='4').received_at,live[0].received_at);
});

test('interactive playback and CSV/XYZV keep analytic two-body velocities',()=>{
 const AU=149597870.7,mu=132712440041.27942,v=Math.sqrt(mu/AU),period=2*Math.PI*Math.sqrt(AU**3/mu),[r,speed]=state([AU,0,0],[0,v,0],period/4);
 assert.ok(Math.abs(r[0])<.01);assert.ok(Math.abs(speed[0]+v)<1e-8);assert.ok(Math.abs(speed[1])<1e-8);
 // The refreshed archive can begin with an electric mission. This check is
 // specifically for analytic chemical Lambert coasts, independent of ordering.
 const record=JSON.parse(readFileSync(new URL('../docs/data/community_seed_catalog.json',import.meta.url),'utf8')).candidates.find(r=>r.propulsion_mode!=='electric'&&!r.lunar_solution&&r.segments?.length);
 assert.ok(record,'Archive contains an analytic chemical trajectory');const c=caseFor(record);
 assert.equal(c.events.length,record.body_ids.length);assert.equal(c.paths.length,record.segments.length);
 const csv=trajectoryText(record,'csv').trim().split('\n'),rows=csv.slice(1).map(line=>line.split(',').map(Number));
 assert.equal(rows[0].length,7);assert.ok(rows.flat().every(Number.isFinite));assert.ok(rows.every((row,i)=>!i||row[0]>rows[i-1][0]));
 assert.ok(Math.abs(rows[0][0]-record.dates_jd_tdb[0])<1e-8);assert.match(trajectoryText(record,'xyzv'),/^# RoLaMGAS/);
});
test('near-parabolic archived coasts converge and conserve energy',()=>{
 const r=[-6515378.1515008705,-151861803.76125592,13228.731393472097],v=[41.178824100266155,-6.805316299827183,-2.186908979205583],mu=132712440041.27942;
 const [a,b]=state(r,v,19157384.008485932),energy=(r,v)=>v.reduce((s,x)=>s+x*x,0)/2-mu/Math.hypot(...r);
 assert.ok(a.every(Number.isFinite));assert.ok(Math.abs(energy(r,v)-energy(a,b))<1e-8);
});
test('live all-target feed follows every page and advances its watermark',async()=>{
 let calls=0;const result=await fetchUpdates('https://example.test','2026-01-01T00:00:00.000Z',async url=>{
  calls++;const q=new URL(url).searchParams;assert.equal(q.get('target'),'all');
  return {ok:true,json:async()=>({candidates:[{id:String(calls),received_at:`2026-01-0${calls+1}T00:00:00.000Z`}],next_cursor:calls===1?'cursor':null})};
 });assert.equal(calls,2);assert.equal(result.records.length,2);assert.equal(result.watermark,'2026-01-03T00:00:00.000Z');
});

test('live pages are delivered before completion and retry resumes after a failed page',async()=>{
 const checkpoint={},delivered=[];let failed=false;const cursors=[];
 const fetcher=async url=>{
  const cursor=new URL(url).searchParams.get('cursor');cursors.push(cursor);
  if(cursor==='page2'&&!failed){failed=true;throw Error('Temporary outage');}
  return {ok:true,json:async()=>({candidates:[{id:cursor?'older':'newest',received_at:cursor?'2026-01-02T00:00:00.000Z':'2026-01-03T00:00:00.000Z'}],next_cursor:cursor?null:'page2'})};
 };
 const options={checkpoint,onPage:async rows=>{delivered.push(...rows.map(r=>r.id));}};
 await assert.rejects(fetchUpdates('https://example.test','2026-01-01T00:00:00.000Z',fetcher,options));
 assert.deepEqual(delivered,['newest']);assert.equal(checkpoint.cursor,'page2');
 const result=await fetchUpdates('https://example.test','2026-01-01T00:00:00.000Z',fetcher,options);
 assert.deepEqual(delivered,['newest','older']);assert.deepEqual(cursors,[null,'page2','page2']);
 assert.equal(result.watermark,'2026-01-03T00:00:00.000Z');
});

test('interactive library excludes candidates above the public C3 ceiling',()=>{
 // Keep this boundary independent of archive ordering and Venus-specific limits.
 const r={id:'c3-ceiling',sequence:'EJ',body_ids:['399','599'],dates_jd_tdb:[2460000,2461000],classification:'pass',metrics:{launch_c3_km2_s2:250,total_dsm_kms:0,arrival_vinf_kms:7}};
 assert.doesNotThrow(()=>summaryFor(r));
 assert.throws(()=>summaryFor({...r,metrics:{...r.metrics,launch_c3_km2_s2:250.000001}}),/250/);
});

test('small-body preview admission rejects 40 years even if stored duration says less',()=>{const r=JSON.parse(readFileSync(new URL('../docs/data/community_seed_catalog.json',import.meta.url),'utf8')).candidates[0],a=r.dates_jd_tdb[0],long={...r,metrics:{...r.metrics,launch_c3_km2_s2:30},body_ids:['399','999'],dates_jd_tdb:[a,a+40*365.25]};assert.throws(()=>summaryFor(long));assert.doesNotThrow(()=>summaryFor({...long,dates_jd_tdb:[a,a+40*365.25-.001]}));assert.doesNotThrow(()=>summaryFor({...long,body_ids:['399','599']}))});
