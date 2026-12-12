/* Explicit second-pass exploration: show the revised limits before starting. */
(() => {
 const box=element('section',undefined,'notice');box.hidden=true;
 const text=element('p','Search returned 0 passing results. Would you like to try a more extensive search?');
 const button=element('button','Review extensive search');button.type='button';box.append(text,button);$('notice').after(box);
 let run=null;
 window.ExtensiveSearchUI={update(snapshot){run=state.run;box.hidden=snapshot.active||snapshot.status?.state!=='finished'||!snapshot.live?.candidates||snapshot.live.candidates.some(q=>q.status?.startsWith('passes'));}};
 button.onclick=async()=>{
  const parent=run;button.disabled=true;
  try{
   const proposal=await api('/api/extensive-plan',{run:parent});const dialog=element('dialog');
   dialog.append(element('h2','Try a more extensive search?'),element('p',proposal.summary));
   const labels={max_c3:'Maximum launch C3 · km²/s²',max_years:'Flight time · years',max_arrival_vinf_kms:'Arrival V∞ · km/s',max_dsm_kms:'Total DSM budget · km/s',max_single_dsm_kms:'Per-DSM cap · km/s',max_powered_flyby_kms:'Powered-flyby cap · km/s'};
   for(const change of proposal.changes)dialog.append(element('p',(labels[change.field]||change.field)+': '+fmt(change.before,3)+' → '+fmt(change.after,3)));
   if(proposal.added_sequences.length)dialog.append(element('p','Additional maneuver layouts: '+proposal.added_sequences.join(', ')));
   dialog.append(element('p','This can take substantially longer. Your original run and results remain saved.','hint'));
   const yes=element('button','Yes · start extensive search','primary'),no=element('button','Keep current search');yes.type=no.type='button';
   no.onclick=()=>dialog.close();yes.onclick=async()=>{yes.disabled=true;try{const result=await api('/api/extensive-start',{run:parent});dialog.close();await refreshRuns();await openRun(result.run);}catch(error){dialog.append(element('p',error.message,'error'));yes.disabled=false;}};
   dialog.append(yes,no);dialog.addEventListener('close',()=>dialog.remove());document.body.append(dialog);dialog.showModal();
  }catch(error){message(error.message,true);}finally{button.disabled=false;}
 };
})();
