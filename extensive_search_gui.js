/* Retry unsuccessful local searches with systematic flyby construction. */
(() => {
 const box=element('section',undefined,'seed-actions');box.hidden=true;
 const deep=element('button','Try a deeper search','primary');
 const guided=element('button','Find better seeds');
 const wider=element('button','Review wider mission limits');
 deep.type=guided.type=wider.type='button';
 box.append(deep,guided,wider);$('notice').after(box);
 let run=null,opened=false;
 const asked=new Set();
 function seen(name){try{return sessionStorage.getItem('rolamgas-deep-offer-'+name)==='1'}catch{return false}}
 function mark(name){asked.add(name);try{sessionStorage.setItem('rolamgas-deep-offer-'+name,'1')}catch{}}
 function bool(active){deep.disabled=guided.disabled=wider.disabled=active}
 function choice(branches){return [...new Set(branches.map(b=>b[0]))].join(', ')}
 async function propose(parent,automatic=false){
  if(opened)return;
  opened=true;bool(true);mark(parent);
  let dialog;
  try{
   const plan=await api('/api/deep-plan',{run:parent,expand:true});
   dialog=element('dialog');dialog.className='deep-search-dialog';
   const title=automatic?'No passing trajectories found. Try a deeper search?':'Try a deeper search';
   dialog.append(element('h2',title),element('p',plan.summary),
    element('p','This can take several minutes per launch window. Stop keeps the results already found. The original search stays saved.','hint'));
   const hasChanges=plan.available_route_changes.length>0;
   const row=element('label',undefined,'check');
   const expand=element('input');expand.type='checkbox';expand.checked=hasChanges;
   row.append(expand,document.createTextNode('Use the wider coast times and Lambert choices shown below'));
   row.hidden=!hasChanges;dialog.append(row);
   const changes=element('details');changes.open=true;
   changes.append(element('summary','Proposed timing and revolution choices'));
   for(const item of plan.available_route_changes){
    const value=item.kind==='Coast days'
      ?item.before.map(v=>fmt(v,1)).join('–')+' → '+item.after.map(v=>fmt(v,1)).join('–')+' days'
      :choice(item.before)+' → '+choice(item.after)+' complete solar revolutions';
    changes.append(element('p',item.sequence+' · '+item.bodies.join(' → ')+' · '+value,'hint'));
   }
   changes.hidden=!hasChanges;dialog.append(changes);
   expand.onchange=()=>{changes.hidden=!expand.checked};
   const keep=element('p','C3 range, total flight time, arrival V∞, burn caps, flyby altitude floors and explicit encounter dates keep their current values.','hint');
   const buttons=element('div',undefined,'run-actions');
   const yes=element('button','Start deep search','primary'),no=element('button','Keep current results');
   yes.type=no.type='button';no.onclick=()=>dialog.close();
   yes.onclick=async()=>{
    yes.disabled=true;
    try{
     const result=await api('/api/deep-start',{run:parent,expand:hasChanges&&expand.checked});
     dialog.close();await refreshRuns();await openRun(result.run);
    }catch(error){dialog.append(element('p',error.message,'error'));yes.disabled=false}
   };
   buttons.append(yes,no);dialog.append(keep,buttons);
   dialog.addEventListener('close',()=>{opened=false;bool(false);dialog.remove()},{once:true});
   document.body.append(dialog);dialog.showModal();
  }catch(error){opened=false;bool(false);dialog?.remove();message(error.message,true)}
 }
 window.ExtensiveSearchUI={
  reset(){run=null;box.hidden=true},
  update(snapshot){
   run=state.run;
   const ready=run&&!snapshot.active&&snapshot.can_retry&&['finished','stopped','failed'].includes(snapshot.status?.state);
   box.hidden=!ready;
   const count=snapshot.live?.distinct_accepted;
   wider.hidden=!!count;
   if(ready&&snapshot.status?.state==='finished'&&count===0&&!snapshot.deep_search&&!opened&&!asked.has(run)&&!seen(run)){
    const parent=run;
    setTimeout(()=>{if(run===parent&&!opened)propose(parent,true)},0);
   }
  }
 };
 deep.onclick=()=>{if(run)propose(run)};
 guided.onclick=async()=>{
  const parent=run;if(!parent)return;bool(true);
  try{const result=await api('/api/guided-start',{run:parent});await refreshRuns();await openRun(result.run)}
  catch(error){message(error.message,true)}finally{bool(false)}
 };
 wider.onclick=async()=>{
  const parent=run;bool(true);
  try{
   const proposal=await api('/api/extensive-plan',{run:parent});const dialog=element('dialog');
   dialog.append(element('h2','Review wider mission limits'),element('p',proposal.summary));
   const labels={max_c3:'Maximum launch C3 · km²/s²',max_years:'Flight time · years',max_arrival_vinf_kms:'Arrival V∞ · km/s',max_dsm_kms:'Total DSM budget · km/s',max_single_dsm_kms:'Per-DSM cap · km/s',max_powered_flyby_kms:'Powered-flyby cap · km/s'};
   for(const change of proposal.changes)dialog.append(element('p',(labels[change.field]||change.field)+' '+fmt(change.before,3)+' → '+fmt(change.after,3)));
   if(proposal.added_sequences.length)dialog.append(element('p','Additional maneuver layouts '+proposal.added_sequences.join(', ')));
   const yes=element('button','Start with these mission limits','primary'),no=element('button','Keep current search');yes.type=no.type='button';
   no.onclick=()=>dialog.close();
   yes.onclick=async()=>{yes.disabled=true;try{const result=await api('/api/extensive-start',{run:parent});dialog.close();await refreshRuns();await openRun(result.run)}catch(error){dialog.append(element('p',error.message,'error'));yes.disabled=false}};
   dialog.append(yes,no);dialog.addEventListener('close',()=>dialog.remove());document.body.append(dialog);dialog.showModal();
  }catch(error){message(error.message,true)}finally{bool(false)}
 };
})();
