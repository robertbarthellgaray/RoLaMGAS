// Bounded numeric replay controls. The desktop independently recomputes JPL dynamics.
const bodies={E:['399','Earth'],Mo:['301','Moon'],V:['299','Venus'],Me:['199','Mercury'],M:['499','Mars'],J:['599','Jupiter'],S:['699','Saturn'],U:['799','Uranus'],N:['899','Neptune']};
const exact=(v,keys)=>{if(!v||typeof v!=='object'||Array.isArray(v)||Object.keys(v).some(k=>!keys.includes(k)))throw Error('Unknown lunar field');};
const number=(v,lo,hi)=>{if(typeof v!=='number'||!Number.isFinite(v)||v<lo||v>hi)throw Error('Invalid lunar numeric field');return v;};
const vector=(v,n,limit)=>{if(!Array.isArray(v)||v.length!==n)throw Error('Invalid lunar vector');v.forEach(x=>number(x,-limit,limit));};
const branch=b=>{if(!Array.isArray(b)||![2,3].includes(b.length)||!Number.isInteger(b[0])||b[0]<0||b[0]>16||b.slice(1).some(v=>typeof v!=='boolean'))throw Error('Invalid lunar reference branch');};
export function validateLunar(input){
 const tokens=input.sequence.match(/Mo|Me|dv|dV|[EVMJSUN]/g)||[];
 if(tokens.join('')!==input.sequence||tokens.filter(t=>t==='Mo').length!==1||tokens[0]!=='E'||!['Mo','dv','dV'].includes(tokens[1]))throw Error('Invalid finite Moon sequence');
 const events=tokens.filter(t=>bodies[t]);
 const earthFirst=/^Ed[vV]EMo/.test(input.sequence);
 if(events[earthFirst?2:1]!=='Mo'||events.length!==input.body_ids.length||events.some((t,i)=>bodies[t][0]!==input.body_ids[i]))throw Error('Lunar sequence identities differ');
 const paired=earthFirst||/^E(?:d[vV])?MoE/.test(input.sequence),s=input.lunar_solution,p=input.lunar_preview;
 exact(s,['model_kind','reference','controls','dsm_legs','moon_altitude_km','parking_altitude_km']);
 if(s.model_kind!==(paired?'lunar_earth_pair':'early_departure'))throw Error('Lunar model differs from sequence');
 const base=tokens.filter(t=>t!=='Mo'),names=events.filter(t=>t!=='Mo').map(t=>bodies[t][1]),n=names.length;
 if(!paired&&tokens[1]!=='Mo')throw Error('Invalid local lunar ordering');
 const legs=[];let count=0;
 for(const t of base){if(t==='dv'||t==='dV'){if(!count||legs.includes(count-1))throw Error('Invalid lunar DSM ordering');legs.push(count-1);}else count++;}
 if(legs.some(v=>v>=n-1)||!Array.isArray(s.dsm_legs)||JSON.stringify(legs)!==JSON.stringify(s.dsm_legs))throw Error('Lunar DSM legs differ');
 exact(s.reference,['bodies','dates_jd_tdb','branches','launch_c3_km2_s2']);
 const ref=s.reference;
 if(JSON.stringify(ref.bodies)!==JSON.stringify(names)||!Array.isArray(ref.dates_jd_tdb)||ref.dates_jd_tdb.length!==n)throw Error('Invalid lunar reference bodies');
 ref.dates_jd_tdb.forEach((v,i)=>{number(v,2300000,2700000);if(i&&v<=ref.dates_jd_tdb[i-1])throw Error('Unordered lunar reference');});
 if(!Array.isArray(ref.branches)||ref.branches.length!==n-1)throw Error('Invalid lunar reference branches');ref.branches.forEach(branch);
 number(ref.launch_c3_km2_s2,0,10000);
 vector(s.controls,n+4+4*legs.length,1e6);number(s.moon_altitude_km,50,10000);number(s.parking_altitude_km,150,2000);
 if(JSON.stringify(input.branches)!==JSON.stringify(ref.branches)||input.dsm_controls.length)throw Error('Finite lunar controls must be retained');
 const d=input.dates_jd_tdb,gap=paired?d[2]-d[1]:d[1]-d[0];if(!(gap>0&&gap<=2+1e-7))throw Error('Moon/Earth pair exceeds 48 hours');
 exact(p,['states','event_states','flybys','burns']);
 if(!Array.isArray(p.states)||p.states.length<2||p.states.length>700)throw Error('Invalid finite lunar preview');
 p.states.forEach((r,i)=>{vector(r,7,1e13);number(r[0],d[0]-.001,d.at(-1)+.001);r.slice(4).forEach(v=>number(v,-10000,10000));if(i&&r[0]<=p.states[i-1][0])throw Error('Unordered lunar samples');});
 if(d[1]<p.states[0][0]-1e-7||d[1]>p.states.at(-1)[0]+1e-7||paired&&d[2]>p.states.at(-1)[0]+1e-7)throw Error('Lunar preview omits encounter');
 if(!Array.isArray(p.event_states)||p.event_states.length!==d.length)throw Error('Missing lunar event states');p.event_states.forEach(r=>{vector(r,6,1e13);r.slice(3).forEach(v=>number(v,-10000,10000));});
 if(!Array.isArray(p.flybys)||p.flybys.length!==d.length-2)throw Error('Missing lunar flyby diagnostics');
 p.flybys.forEach((f,i)=>{exact(f,['event_index','vinf_in_kms','vinf_out_kms','mismatch_mps','turn_deg','altitude_km','altitude_floor_km']);if(f.event_index!==i+1)throw Error('Invalid lunar event index');for(const k of ['vinf_in_kms','vinf_out_kms'])number(f[k],0,10000);number(f.mismatch_mps,0,1000);number(f.turn_deg,0,180);number(f.altitude_floor_km,0,1e10);number(f.altitude_km,f.altitude_floor_km-1e-4,1e10);});
 if(Math.max(...p.flybys.map(f=>f.mismatch_mps))>input.metrics.max_vinf_mismatch_mps+1e-3||p.flybys.reduce((s,f)=>s+f.mismatch_mps,0)>1000+1e-6)throw Error('Lunar mismatch diagnostics differ');
 if(!Array.isArray(p.burns)||p.burns.length!==legs.length)throw Error('Missing lunar DSM diagnostics');
 p.burns.forEach(b=>{exact(b,['jd','magnitude_kms','r']);number(b.jd,d[0],d.at(-1));number(b.magnitude_kms,0,1000);vector(b.r,3,1e13);});
 if(earthFirst&&(!p.burns.length||p.burns[0].jd>=p.states[0][0]))throw Error('Expected a solar DSM before Earth return');
 if(Math.abs(p.burns.reduce((sum,b)=>sum+b.magnitude_kms,0)-input.metrics.total_dsm_kms)>1e-6)throw Error('Lunar burn budget differs');
 const ranges=[...input.segments.map(s=>[s.start_jd,s.end_jd]),[p.states[0][0],p.states.at(-1)[0]]].sort((a,b)=>a[0]-b[0]);
 let end=d[0];for(const [a,b] of ranges){if(Math.abs(a-end)>1e-6)throw Error('Lunar preview has a gap or overlap');end=b;}if(Math.abs(end-d.at(-1))>1e-6)throw Error('Lunar preview omits arrival');
 return {lunar_solution:s,lunar_preview:p};
}
