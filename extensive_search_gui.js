/* Explicit second-pass exploration: show the revised limits before starting. */
(() => {
 const box=element('section',undefined,'seed-actions');box.hidden=true;
 const guided=element('button','Find better seeds','primary');
 const button=element('button','Review wider limits');
 guided.type=button.type='button';
 const note=element('span','Keeps your date windows, limits and maneuver layout. Saves results in a new search.','hint');
 box.append(guided,note,button);$('notice').after(box);
 let run=null;
 window.ExtensiveSearchUI={
  reset(){run=null;box.hidden=true;},
  update(snapshot){
   run=state.run;
   box.hidden=!run||snapshot.active||!snapshot.can_retry||!['finished','stopped','failed'].includes(snapshot.status?.state);
   button.hidden=!!snapshot.live?.distinct_accepted;
  }
 };
 guided.onclick=async()=>{
  const parent=run;if(!parent)return;
  guided.disabled=button.disabled=true;
  try{
   const result=await api('/api/guided-start',{run:parent});
   await refreshRuns();await openRun(result.run);
  }catch(error){message(error.message,true);}
  finally{guided.disabled=button.disabled=false;}
 };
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
