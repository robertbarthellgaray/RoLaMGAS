// Fetch the compact mission summary first; decode legacy portable files only on demand.
export const hasMoonTour=c=>Boolean(c?.moon_tour_available||c?.moon_tours?.length);
export function tourSummary(report){
 const number=v=>Number.isFinite(v)?v:null;
 return {capture:number(report.capture_burn_mps),corrections:number(report.total_correction_mps),
  total:number(report.total_system_delta_v_mps),validated:report.complete===true&&report.numerical_validation_passed===true,
  encounters:(report.encounters||[]).map(e=>({body:e.body,date:e.date,jd:e.julian_date_tdb,altitude:number(e.altitude_km??e.periapsis_altitude_km)}))};
}
export async function reportFromMission(document){
 if(document.report)return document.report;
 if(document.encoding!=='gzip+base64'||!document.payload)throw Error('This mission has no readable tour report.');
 const packed=Uint8Array.from(atob(document.payload),c=>c.charCodeAt(0));
 if(packed.length>80000000)throw Error('Mission exceeds the portable size limit.');
 const reader=new Blob([packed]).stream().pipeThrough(new DecompressionStream('gzip')).getReader();
 const chunks=[];let size=0;
 for(;;){const {done,value}=await reader.read();if(done)break;size+=value.length;if(size>256000000){await reader.cancel();throw Error('Mission exceeds the decoded size limit.');}chunks.push(value);}
 const payload=JSON.parse(await new Blob(chunks).text()),file=payload.files?.['study/report.json'];
 if(!file?.data)throw Error('The shared mission does not contain its moon-tour report.');
 return JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(file.data),c=>c.charCodeAt(0))));
}
