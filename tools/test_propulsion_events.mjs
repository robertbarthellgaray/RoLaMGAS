import test from 'node:test';
import assert from 'node:assert/strict';
import {engineEvents} from '../docs/propulsion_events.js';
import {reportModel} from '../docs/trajectory_pdf.js';
const start=2464614.5;
const span=(a,b,engine_state)=>({start_jd_tdb:start+a,end_jd_tdb:start+b,engine_state});
const candidate={id:'electric-test',sequence:'EdvEdvJ - ELECTRIC',propulsion_mode:'electric',target:'Jupiter',c3:6.25,burns_mps:3200,vinf:5,years:5,
 events:[{body:'Earth',jd:start,date:'2035-10-14T00:00:00 TDB',kind:'Departure'},
 {body:'Jupiter',jd:start+20,date:'2035-11-03T00:00:00 TDB',kind:'Arrival'}],
 community_record:{electric:{timeline:[span(0,1,'OFF'),span(1,2,'OFF'),span(2,5,'ON'),span(5,8,'ON'),span(8,9,'OFF'),span(9,10,'OFF'),span(10,15,'ON'),span(15,20,'OFF')]}}};
test('engine changes retain exact epochs without repeating consecutive coast or thrust spans',()=>{
 const rows=engineEvents(candidate);
 assert.deepEqual(rows.map(e=>[e.jd,e.kind]),[[start+2,'Thruster ON'],[start+8,'Thruster OFF'],[start+10,'Thruster ON'],[start+15,'Thruster OFF']]);
 assert.equal(rows[0].date,'2035-10-16T00:00:00 TDB');
 assert.equal(engineEvents({...candidate,community_record:null}).length,0,'Do not invent a schedule when no saved timeline is present');
});
test('replay ending during thrust receives an explicit final stop without changing the source schedule',()=>{
 const timeline=[span(0,2,'ON')],rows=engineEvents({propulsion_timeline:timeline});
 assert.deepEqual(rows.map(e=>e.kind),['Thruster ON','Thruster OFF']);
 assert.equal(rows[1].jd,start+2);assert.equal(timeline.length,1);
});
test('PDF itinerary merges engine events and uses electric budget semantics',()=>{
 const report=reportModel(candidate);
 assert.deepEqual(report.rows.map(e=>e.jd),[start,start+2,start+8,start+10,start+15,start+20]);
 assert.equal(report.rows.filter(e=>e.engine_state).length,4);
 assert.ok(report.rows.filter(e=>e.engine_state).every(e=>e.altitude===null&&!e.isFlyby&&!e.burn));
 assert.equal(report.metrics[1].label,'Electric thrust Δv');
 assert.ok(report.notes.some(n=>n.includes('duty-averaged')));
 assert.ok(!report.notes.some(n=>n.startsWith('DSM / cruise')));
});
