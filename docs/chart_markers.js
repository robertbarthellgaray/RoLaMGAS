/* SVG markers retain keyboard/click targets and sequence colors in every chart. */
const escape=value=>String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export function isElectric(row){return [row,row?.community_record,row?.desktop_record].some(r=>r?.propulsion_mode==='electric');}
export function comparisonMarker({row,x,y,fill,selected=false,label}){
 const electric=isElectric(row),text=label+(electric?'; electric propulsion':'');
 const common=`class="tradeoff-point" data-candidate="${escape(row.id)}" data-propulsion="${electric?'electric':'chemical'}" tabindex="0" role="button" aria-pressed="${selected}" aria-label="${escape(text)}; open trajectory and downloads" fill="${escape(fill)}"`;
 const title=`<title>${escape(text)}</title>`;
 return electric?`<rect ${common} x="${x-5}" y="${y-5}" width="10" height="10">${title}</rect>`:`<circle ${common} cx="${x}" cy="${y}" r="5">${title}</circle>`;
}
