"""Background JPL system preview, independent of capture or tour success."""
from pathlib import Path
import hashlib,json,math,threading,time
import numpy as np
from ephemeris import BODIES,DAY,atomic_json


def tracks(parent,moons,state,start,end):
    result=[];orbits=[];mu=BODIES[parent][1]
    for moon in moons:
        coverage=getattr(state,'coverage',{}).get(moon['name'],(start,end));begin=max(start,coverage[0]);finish=min(end,coverage[1])
        if finish<=begin:continue
        y=state(moon['name'],begin);period=2*math.pi*math.sqrt(np.linalg.norm(y[:3])**3/mu)/DAY
        dates=np.linspace(begin,finish,max(2,min(2400,math.ceil((finish-begin)/period*48)+1)))
        values=state.batch(moon['name'],dates) if hasattr(state,'batch') else np.array([state(moon['name'],t) for t in dates])
        result.append(dict(name=moon['name'],id=moon['id'],radius_km=moon['radius_km'],dates_jd_tdb=dates.tolist(),states_km_kms=values.tolist()))
        dates=np.linspace(begin,min(begin+period,finish),200)
        values=state.batch(moon['name'],dates) if hasattr(state,'batch') else np.array([state(moon['name'],t) for t in dates])
        orbits.append(dict(name=moon['name'],id=moon['id'],radius_km=moon['radius_km'],points=values[:,:3].tolist()))
    sunlight=[]
    if hasattr(state,'sun_state'):
        for t in np.linspace(start,end,max(2,min(366,math.ceil((end-start)/7)+1))):
            try:sunlight.append(dict(jd_tdb=float(t),to_sun_km=state.sun_state(float(t))[:3].tolist()))
            except ValueError:pass
    return dict(moon_tracks=result,moon_orbits=orbits,sunlight=sunlight)


def preview_range(start,end=None):
    start=float(start);end=float(end if end is not None else start+20.)
    if not math.isfinite(start) or not math.isfinite(end) or end<start or end-start>36525.:
        raise ValueError('System preview needs finite dates in order, spanning at most 100 years')
    # A just-published/retained checkpoint can contain only one state. Give it
    # a short display interval; never change the saved spacecraft trajectory.
    if end==start:end=start+20.
    return start,end


class SystemScenes:
    def __init__(self,root,cache):
        self.root=Path(root);self.cache=Path(cache);self.lock=threading.RLock();self.jobs={}
    def start(self,parent,start,end=None,previous=None,display_moon_ids=None):
        from system_bodies import ensure_parent,body_pole,has_known_pole
        parent=ensure_parent(parent)
        start,end=preview_range(start,end)
        from system_ops import viewable_moons
        available={str(m['id']):m for m in viewable_moons(parent)}
        ids=[identifier for identifier,m in available.items() if m['group']=='main'] if display_moon_ids is None else display_moon_ids
        if not isinstance(ids,list):raise ValueError('Display moon IDs must be a list')
        ids=sorted(set(str(v) for v in ids))
        if any(v not in available for v in ids):raise ValueError('Display moon does not belong to this system')
        moons=[available[v] for v in ids]
        key=hashlib.sha256(json.dumps(['independent-lighting-v4',parent,start,end,ids],sort_keys=True).encode()).hexdigest()[:12]
        with self.lock:
            saved=self.jobs.get(key)
            if saved and saved['thread'].is_alive():return self.status(key)
            folder=self.root/key
            if (folder/'preview.json').is_file() and self.status(key)['state']=='finished':return self.status(key)
            self.cancel()
            folder.mkdir(parents=True,exist_ok=True);stop=threading.Event()
            def progress(message,**extra):atomic_json(folder/'status.json',dict(state='running',message=message,**extra))
            def run():
                try:
                    from system_ops_ephemerides import load,illumination,sample_sunlight
                    pole=body_pole(parent,start);view_pole=-pole if parent=='Uranus' else pole
                    preview=dict(view_reference_name=parent+' equator' if has_known_pole(parent) else 'Ecliptic J2000 (equator unknown)',planet_pole_vector=pole.tolist(),parent=parent,planet_radius_km=BODIES[parent][2],pole_vector=view_pole.tolist(),paths=[],events=[],scene_only=True,start_jd_tdb=start,end_jd_tdb=end,moon_tracks=[],moon_orbits=[],sunlight=[],display_moon_ids=ids,unavailable_moons=[])
                    direction,_=illumination(self.cache,parent,start,end,progress,stop.is_set)
                    preview['sunlight']=sample_sunlight(direction,start,end)
                    atomic_json(folder/'preview.json',preview)
                    for index,moon in enumerate(moons,1):
                        if stop.is_set():raise InterruptedError('System preview paused; downloaded chunks retained')
                        progress(f'Loading JPL display moon {index}/{len(moons)} · {moon["name"]}…')
                        try:
                            state,_=load(self.cache,parent,[moon],start,end,progress,stop.is_set,previous)
                            if stop.is_set():raise InterruptedError('System preview paused; downloaded chunks retained')
                            visual=tracks(parent,[moon],state,start,end)
                            preview['moon_tracks']+=visual['moon_tracks'];preview['moon_orbits']+=visual['moon_orbits']
                            if visual['sunlight']:preview['sunlight']=visual['sunlight']
                        except InterruptedError:raise
                        except (ValueError,KeyError,OSError,TimeoutError) as exc:
                            preview['unavailable_moons'].append(dict(id=moon['id'],name=moon['name'],reason=str(exc)))
                        atomic_json(folder/'preview.json',preview)
                    count=len(preview['moon_tracks']);missing=preview['unavailable_moons']
                    message=f'JPL moon preview ready · {count}/{len(moons)} displayed.'
                    if missing:message+=' Unavailable: '+'; '.join(m['name']+' · '+m['reason'] for m in missing)
                    atomic_json(folder/'preview.json',preview);atomic_json(folder/'status.json',dict(state='finished',message=message))
                except InterruptedError as exc:atomic_json(folder/'status.json',dict(state='stopped',message=str(exc)))
                except Exception as exc:atomic_json(folder/'status.json',dict(state='failed',message='System preview unavailable: '+str(exc)))
            atomic_json(folder/'status.json',dict(state='running',message='Preparing the JPL system preview…'))
            thread=threading.Thread(target=run,daemon=True,name='JPL-system-preview');self.jobs[key]=dict(thread=thread,stop=stop);thread.start()
        return dict(state='running',key=key,message='Loading selected display moons in the background…')
    def status(self,key):
        import re
        if not isinstance(key,str) or not re.fullmatch('[a-f0-9]{12}',key):raise ValueError('Invalid system preview key')
        folder=self.root/key
        def read(name,default):
            for attempt in range(6):
                try:return json.loads((folder/name).read_text(encoding='utf-8'))
                except PermissionError:
                    if attempt<5:time.sleep(.01*(attempt+1))
                except (OSError,ValueError):break
            return default
        status=read('status.json',dict(state='none'))
        if status.get('state')=='none' and key in self.jobs and self.jobs[key]['thread'].is_alive():status=dict(state='running',message='Preparing JPL preview…')
        return dict(status,key=key,preview=read('preview.json',None))
    def cancel(self,key=None):
        with self.lock:
            for identifier,job in self.jobs.items():
                if key is None or identifier==key:job['stop'].set()
