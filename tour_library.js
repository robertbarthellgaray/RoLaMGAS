/* Pure ordering helpers shared by saved-tour selectors. */
(() => {
 const modified=row=>Number(row.modified_unix??row.started_unix)||0;
 function compare(mode){return (a,b)=>mode==='flybys'?(Number(b.flybys)||0)-(Number(a.flybys)||0)||modified(b)-modified(a):modified(b)-modified(a)||(Number(b.flybys)||0)-(Number(a.flybys)||0);}
 function badge(document,tours,candidate,onOpen){
  if(!(tours?.total>0))return null;
  const owner=tours.best||tours.latest,button=document.createElement('button');
  button.type='button';button.className='tour-badge compact '+(tours.running?'running':tours.validated?'complete':'warning');
  button.textContent='☾';
  button.title=(tours.running?'Moon tour running':tours.validated?tours.validated+' saved moon tour(s)'+(Number.isFinite(tours.best?.flybys)?' · '+tours.best.flybys+' flybys':''):tours.total+' system study/studies')+' · candidate '+candidate;
  button.setAttribute('aria-label',button.title);button.disabled=!owner;
  button.onclick=event=>{event.stopPropagation();if(owner)onOpen(owner);};return button;
 }
 window.RoLaMGASTours={modified,compare,badge};
})();
