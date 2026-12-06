import test from 'node:test';import assert from 'node:assert/strict';
import {comparisonMarker,isElectric} from '../docs/chart_markers.js';
test('electric squares and chemical circles preserve selection, color, keyboard and click identities',()=>{
 for(const electric of [false,true]){
  const mark=comparisonMarker({row:{id:'test-id',propulsion_mode:electric?'electric':'chemical'},x:100,y:200,fill:'#abcdef',selected:true,label:'EVEEJ <test>'});
  assert.match(mark,electric? /^<rect /:/^<circle /);assert.match(mark,/data-candidate="test-id"/);
  assert.match(mark,/fill="#abcdef"/);assert.match(mark,/tabindex="0" role="button" aria-pressed="true"/);
  assert.match(mark,/EVEEJ &lt;test&gt;/);
  if(electric){assert.match(mark,/x="95" y="195" width="10" height="10"/);assert.match(mark,/electric propulsion/);}
 }
 assert.equal(isElectric({community_record:{propulsion_mode:'electric'}}),true);
 assert.equal(isElectric({desktop_record:{propulsion_mode:'electric'}}),true);
 assert.equal(isElectric({sequence:'EJ'}),false);
});
