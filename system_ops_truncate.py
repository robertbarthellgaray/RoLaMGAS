"""Save an immutable tour prefix as a new resumable branch, without a new burn."""
from pathlib import Path
import copy,json,math,shutil
import numpy as np
from ephemeris import DAY,BODIES,atomic_json,calendar
from system_ops_continuation import read_parent


def truncate(folder,output,keep_encounters,candidate_id=None,expected=None,limits=None):
    folder=Path(folder);output=Path(output)
    if limits is not None:
        if not isinstance(limits,dict) or set(limits)-{'max_inclination_deg','max_apoapsis_km'}:raise ValueError('Invalid retained tour limits')
        from system_ops_limits import normalize
        limits=normalize(limits)
    old,rows,hashes=read_parent(folder,candidate_id,expected)
    encounters=old.get('encounters',[])
    if isinstance(keep_encounters,bool) or not isinstance(keep_encounters,int) or not 0<=keep_encounters<=len(encounters):
        raise ValueError('Choose how many completed flybys to retain')
    if output.resolve()==folder.resolve() or output.exists():raise ValueError('Truncation needs a new, unused branch folder')
    retained=copy.deepcopy(encounters[:keep_encounters]);capture=next((b for b in old['burns'] if b['kind']=='planet_capture'),None)
    if not capture:raise ValueError('The saved tour has no capture burn')
    cut=float(retained[-1]['exit_jd_tdb'] if retained else old['start_jd_tdb'])
    # A targeting burn for the discarded encounter may be exactly at the kept
    # moon exit. Use its recorded *incoming* state, not its post-burn sample.
    at_cut=[b for b in old['burns'] if b.get('kind')!='planet_capture' and abs(b['julian_date_tdb']-cut)*DAY<.002]
    if not retained:
        state=np.asarray(capture.get('outgoing_state_km_kms',rows[0,1:]),float)
    elif at_cut:
        if not at_cut[0].get('incoming_state_km_kms'):raise ValueError('Cannot undo a boundary impulse without its recorded incoming state')
        state=np.asarray(at_cut[0]['incoming_state_km_kms'],float)
    else:
        index=int(np.argmin(abs(rows[:,0]-cut)))
        if abs(rows[index,0]-cut)*DAY>.002:raise ValueError('No exact saved moon-exit state; this older study cannot be truncated safely')
        state=rows[index,1:].copy();cut=float(rows[index,0])
    if state.shape!=(6,) or not np.isfinite(state).all():raise ValueError('Invalid retained exit state')
    # A capture-only branch needs two epochs for the existing continuation/export
    # contract. Advance only 0.01 seconds on the very same post-capture conic.
    if not retained:
        from dynamics import kepler
        cut+=.01/DAY;r,v=kepler(state[:3],state[3:],.01,BODIES[old['parent']][1]);state=np.r_[r,v]
    prefix=rows[rows[:,0]<cut-1e-12]
    kept=np.vstack([prefix,np.r_[cut,state]])
    if len(kept)<2 or np.any(np.diff(kept[:,0])<=0):raise ValueError('Truncated trajectory needs increasing, finite samples')
    burns=copy.deepcopy([b for b in old['burns'] if b['kind']=='planet_capture' or b['julian_date_tdb']<cut-.002/DAY])
    from system_ops import orbit_elements,_table
    pole=np.asarray(old['inclination_reference']['pole_vector']);orbit=orbit_elements(state,BODIES[old['parent']][1],pole)
    report=copy.deepcopy(old);used=sum(b['magnitude_mps'] for b in burns if b['kind']!='planet_capture')
    counts={name:sum(e['body']==name for e in retained) for name in old.get('flybys_by_moon',{})}
    report.update(end_jd_tdb=cut,final_orbit=orbit,final_inclination_deg=orbit['inclination_deg'],final_apoapsis_km=orbit['apoapsis_km'],
        encounters=retained,burns=burns,count=len(retained),moon_assists=len(retained),capture_only=not retained,flybys_by_moon=counts,
        gravitational_assists=sum(e.get('kind')!='moon_observation' for e in retained),observation_flybys=sum(e.get('kind')=='moon_observation' for e in retained),
        total_correction_mps=used,total_system_delta_v_mps=old['capture_burn_mps']+used,total_duration_days=cut-old['start_jd_tdb'],
        truncation=dict(parent_job=folder.name,parent_hashes=hashes,retained_encounters=len(retained),removed_encounters=len(encounters)-len(retained),
            cut_jd_tdb=cut,cut_date_tdb=calendar(cut),no_new_burn=True,clearance_proof='Subset of the original fully audited safe trajectory; parent report SHA256 retained.'),
        message=f'New branch retained {len(retained)} flybys through {calendar(cut)}; removed {len(encounters)-len(retained)} later flybys and their targeting burns. Original study preserved.')
    report.pop('continuation',None);report.pop('leg_limits',None)
    if old.get('disposal'):
        if cut>old['disposal']['burn_jd_tdb']+.002/DAY:raise ValueError('Cannot retain part of an atmospheric-entry coast; select an earlier flyby')
        report.pop('disposal',None);report.pop('passes_intentional_entry_check',None)
        # The validated original branch cleared the planet on every earlier arc;
        # only its deliberately terminal disposal coast crossed that floor.
        report['passes_planet_floor']=True;report['truncation']['removed_disposal']=True
    # Retain the user's next-leg settings, including unsaved form edits. They
    # are not a retroactive claim that earlier history passed these bounds.
    if limits is not None:report['options'].update(limits)
    report['moon_clearances']=[a for a in old.get('moon_clearances',[]) if a['julian_date_tdb']<=cut]
    report['total_onboard_including_source_mps']=report.get('upstream_onboard_delta_v_mps',0)+report['total_system_delta_v_mps']
    preview=json.loads((folder/'preview.json').read_text(encoding='utf-8'));paths=[]
    for path in preview['paths']:
        a,b=path['start_jd_tdb'],path['end_jd_tdb']
        if a>=cut:continue
        p=copy.deepcopy(path)
        if b>cut:
            portion=kept[(kept[:,0]>=a)&(kept[:,0]<=cut)]
            if not len(portion):continue
            take=np.unique(np.r_[np.arange(0,len(portion),max(1,len(portion)//1500)),len(portion)-1])
            p.update(end_jd_tdb=cut,points=portion[take,1:4].tolist(),dates_jd_tdb=portion[take,0].tolist())
        paths.append(p)
    if not paths:paths=[dict(kind='coast',body=old['parent'],start_jd_tdb=kept[0,0],end_jd_tdb=cut,points=kept[:,1:4].tolist(),dates_jd_tdb=kept[:,0].tolist())]
    events=[e for e in preview.get('events',[]) if e.get('julian_date_tdb',math.inf)<cut-.002/DAY or e.get('kind')=='capture']
    preview.update(paths=paths,events=events,end_jd_tdb=cut,extent_km=float(np.linalg.norm(kept[:,1:4],axis=1).max()),complete=True)
    output.mkdir(parents=True)
    for name,comma in [('trajectory.csv',True),('trajectory.xyzv',False)]:
        # Preserve every retained historical line byte for byte. Only the final
        # reconstructed pre-impulse exit row, if needed, is newly formatted.
        lines=(folder/name).read_bytes().splitlines(keepends=True)
        with (output/name).open('wb') as f:
            count=0
            for line in lines:
                stripped=line.strip()
                if not stripped or stripped.startswith(b'#') or stripped.startswith(b'julian'):f.write(line);continue
                if count>=len(prefix):break
                f.write(line);count+=1
            f.write(((',' if comma else ' ').join([f'{cut:.12f}']+[f'{v:.10f}' for v in state])+'\n').encode())
    for name in ('source_candidate.json','source_config.json'):
        if (folder/name).is_file():shutil.copy2(folder/name,output/name)
    for name,obj in [('report.json',report),('preview.json',preview),('attempts.json',[])]:atomic_json(output/name,obj)
    _table(output/'burns.csv',burns);_table(output/'encounters.csv',retained)
    return report
