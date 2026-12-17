"""Local browser GUI for the standalone trajectory explorer. Bound to loopback only."""
import bootstrap  # noqa: F401
from pathlib import Path
from datetime import datetime,timezone
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import argparse
import hashlib
import json
import mimetypes
import math
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from ephemeris import BODIES,atomic_json
from horizons_targets import resolve,register_target
from community import settings as community_settings,save_settings as save_community_settings
from mission_search import DEFAULT_MIN_C3,HERE,load_database,normalize,routes_for,get_ephemerides
from dynamics import HARD_MIN_C3,supported_launch_energy
from app_paths import APP_VERSION,RESOURCE_ROOT,ensure_data,worker_command,worker_environment,runtime_path


def read_json(path,default=None):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (FileNotFoundError,json.JSONDecodeError):
        return default


def read_system_json(path,default=None):
    # Windows can briefly deny opening a destination during an atomic replace.
    for attempt in range(6):
        try:return read_json(path,default)
        except PermissionError:
            if attempt==5:raise
            time.sleep(min(.01*2**attempt,.1))


from browser_lifecycle import BrowserTabs


class App:
    def __init__(self):
        ensure_data()
        self.token = secrets.token_urlsafe(32)
        self.browser_tabs = BrowserTabs()
        self._workers_closed = False
        self._closing_requested = False
        self.lock = threading.RLock()
        self.lookup_lock = threading.Lock()
        self.render_lock = threading.Lock()
        self.render_event = threading.Event()
        self.render_stop = threading.Event()
        self.render_thread = None
        self.render_runs = {}
        self.render_priority = None
        self.render_ephemerides = {}
        self.render_revision = {}
        self.render_metadata = {}
        self.active = None
        self.process = None
        self.building = set()
        self.archive_errors = {}
        self.integrations = {}
        self.integration_outputs = {}
        self.electric_processes = {}
        self.export_shares = {}
        self.moon_jobs = {}
        self.system_jobs = {}
        self.system_package_jobs = {}
        self.targets_path = HERE/'resolved_targets.json'
        self.targets = read_json(self.targets_path,{})
        self.cache = HERE/'cache'
        from update_check import UpdateCheck
        self.update_check=UpdateCheck(APP_VERSION,HERE/'update_check.json')
        (HERE/'runs').mkdir(exist_ok=True)

    def close_workers(self):
        """Stop only this app's workers, preserving their existing saved outputs."""
        with self.lock:
            if self._workers_closed:return
            self._workers_closed=True
        if hasattr(self,'system_scenes'):self.system_scenes.cancel()
        for close in (self.close_moon_jobs,self.close_system_jobs):
            try:close()
            except Exception as error:print('Worker close request:',error,flush=True)
        if self.process is not None and self.process.poll() is None:
            try:self.stop(self.active)
            except Exception as error:print('Search close request:',error,flush=True)
        for (name,job),process in list(self.electric_processes.items()):
            if process.poll() is None:
                try:self.cancel_electric(name,job)
                except Exception as error:print('Electric close request:',error,flush=True)
        for (name,identifier),process in list(self.integrations.items()):
            if process.poll() is None:
                try:self.cancel_integration(name,identifier)
                except Exception as error:print('Integration close request:',error,flush=True)
        pending=[p for p in [self.process,*self.moon_jobs.values(),*self.system_jobs.values(),*getattr(self,"system_package_jobs",{}).values()] if p is not None and p.poll() is None]
        deadline=time.monotonic()+8.
        for process in pending:
            try:process.wait(timeout=max(.01,deadline-time.monotonic()))
            except subprocess.TimeoutExpired:
                process.terminate()
                try:process.wait(timeout=2.)
                except subprocess.TimeoutExpired:process.kill();process.wait(timeout=2.)

    def folder(self,name):
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',name):
            raise ValueError('Invalid run identifier')
        return HERE/'runs'/name

    def name_candidate(self,name,identifier,label):
        """Persist a local display alias without modifying science or public uploads."""
        if not re.fullmatch(r'[a-f0-9]{12}',identifier):raise ValueError('Invalid candidate ID')
        if not isinstance(label,str) or len(label)>100 or any(ord(c)<32 or ord(c)==127 for c in label):
            raise ValueError('Use a mission name of at most 100 characters, without control characters')
        root=self.folder(name)
        if not (root/'candidates'/(identifier+'.json')).is_file():raise ValueError('Candidate not found')
        with self.lock:
            path=root/'candidate_names.json';names=read_json(path,{})
            label=label.strip()
            if label:names[identifier]=label
            else:names.pop(identifier,None)
            atomic_json(path,names)
        return dict(candidate=identifier,name=label,names=names)

    def catalog(self):
        rows = []
        for p in sorted((HERE/'runs').iterdir(),key=lambda p:p.stat().st_mtime,reverse=True):
            if not p.is_dir() or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',p.name):
                continue
            request = read_json(p/'request.json') or read_json(p/'run_manifest.json',{}).get('config',{})
            if not request:
                continue
            status = read_json(p/'gui_status.json',{})
            rows.append(dict(id=p.name,target=request.get('target_object',{}).get('name') if request.get('target_object') else request.get('target','Unknown'),
                             state=status.get('state','finished' if (p/'results.json').exists() else 'unknown')))
        return rows

    def launch_performance(self,c3):
        from launch_performance import capacity_query
        return capacity_query(c3,self.cache/'launch_performance')

    def electric_catalog(self):
        from electric_bridge import migrate_legacy
        jobs={}
        for path in list((HERE/'runs').glob('*/electric/*/request.json')):
            q=read_json(path,{})
            with self.lock:root=migrate_legacy(path.parents[2],path.parent.name)
            row=dict(run=root.name,job=path.parent.name,label=q.get('label',path.parent.name),modified=path.stat().st_mtime)
            jobs[(row['run'],row['job'])]=row
        return sorted(jobs.values(),key=lambda q:q['modified'],reverse=True)[:40]

    def start_electric(self,options,name=None,identifier=None,preset=None):
        from electric_propulsion import normalize_options,study_presets,preset_options
        options=preset_options(options,preset) if preset else normalize_options(options)
        if preset:
            selected=next((p for p in study_presets() if p['id']==preset),None)
            if selected is None:raise ValueError('Unknown electric study preset')
            name='electric_'+datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')
            root=self.folder(name);root.mkdir(parents=True,exist_ok=True);label=selected['name']
        else:
            source_root=self.folder(name)
            if not isinstance(identifier,str) or not re.fullmatch(r'[a-f0-9]{12}',identifier):raise ValueError('Invalid candidate ID')
            source=source_root/'candidates'/(identifier+'.json')
            if not source.is_file():raise ValueError('Candidate not found')
            if read_json(source,{}).get('propulsion_mode')=='electric':raise ValueError('Use an electric starting seed or replay the saved study')
            name='electric_'+datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')
            root=self.folder(name);root.mkdir(parents=True,exist_ok=True)
            shutil.copy2(source,root/'source_candidate.json')
            source_config=read_json(source_root/'request.json',{})
            if source_config.get('target_object'):options=normalize_options(dict(options,target_object=source_config['target_object']))
            label=identifier+' electric variant'
        with self.lock:
            if any(p.poll() is None for p in self.electric_processes.values()):raise ValueError('An electric study is running. Use Stop electric study before starting another.')
            job=secrets.token_hex(6);output=root/'electric'/job;output.mkdir(parents=True)
            request=dict(options=options,preset=preset,candidate=identifier,label=label,started_unix=time.time())
            if not preset:request['target']=(read_json(root/'source_candidate.json').get('bodies') or [read_json(source_root/'request.json',{}).get('target','Jupiter')])[-1]
            atomic_json(output/'request.json',request)
            from electric_bridge import common_request
            atomic_json(root/'request.json',common_request(name,job,request))
            atomic_json(output/'options.json',options)
            atomic_json(output/'status.json',dict(state='running',message='Starting electric propulsion study'))
            flags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
            command=worker_command('electric_propulsion','--options',str(output/'options.json'),'--output',str(output),'--cache',str(self.cache))
            command+=['--preset',preset] if preset else ['--candidate',str(root/'source_candidate.json')]
            with (output/'electric.log').open('w',encoding='utf-8') as log:
                self.electric_processes[(name,job)]=subprocess.Popen(command,cwd=HERE,stdout=log,stderr=subprocess.STDOUT,creationflags=flags,env=worker_environment(output/'electric.log'))
            return dict(run=name,job=job,label=label)

    def start_electric_search(self,options,search):
        from electric_search import normalize_search,seed_pool,resolve_search_options
        if search.get('target_object'):
            from horizons_targets import canonical_target
            descriptor=canonical_target(search['target_object'])
            confirmed=next((d for d in self.targets.values() if canonical_target(d)['id']==descriptor['id'] and canonical_target(d)['name']==descriptor['name']),None)
            if confirmed is None:raise ValueError('Resolve and confirm the electric Horizons destination first')
            search=dict(search,target_object=canonical_target(confirmed))
        search=normalize_search(search);options=resolve_search_options(search,options);seed_pool(search,options)
        name='electric_search_'+datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')
        root=self.folder(name);root.mkdir(parents=True,exist_ok=True)
        with self.lock:
            if any(p.poll() is None for p in self.electric_processes.values()):raise ValueError('An electric study is running. Use Stop electric study before starting another.')
            job=secrets.token_hex(6);output=root/'electric'/job;output.mkdir(parents=True)
            label=search['target']+' electric launch-window search'
            request=dict(options=options,search=search,mode='search',label=label,started_unix=time.time())
            atomic_json(output/'request.json',request)
            from electric_bridge import common_request
            atomic_json(root/'request.json',common_request(name,job,request))
            atomic_json(output/'options.json',options);atomic_json(output/'search.json',search)
            atomic_json(output/'status.json',dict(state='running',batch=True,message='Starting electric launch-window search'))
            flags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
            command=worker_command('electric_search','--options',str(output/'options.json'),'--search',str(output/'search.json'),'--output',str(output),'--cache',str(self.cache))
            with (output/'electric.log').open('w',encoding='utf-8') as log:
                self.electric_processes[(name,job)]=subprocess.Popen(command,cwd=HERE,stdout=log,stderr=subprocess.STDOUT,creationflags=flags,env=worker_environment(output/'electric.log'))
            return dict(run=name,job=job,label=label,mode='search')

    def electric_status(self,name,job,candidate=None):
        root=self.folder(name)
        if not isinstance(job,str) or not re.fullmatch(r'[a-f0-9]{12}',job):raise ValueError('Invalid electric job ID')
        output=root/'electric'/job;status=read_json(output/'status.json',dict(state='none'))
        process=self.electric_processes.get((name,job))
        if status.get('state')=='running' and (process is None or process.poll() is not None):
            status=dict(state='failed',message='Electric worker exited or the app restarted. Completed leg reports are preserved; inspect electric.log.')
            atomic_json(output/'status.json',status)
        from electric_bridge import publish
        request=read_json(output/'request.json',{})
        if request:
            rows=read_json(output/'candidates.json',[]) if request.get('mode')=='search' else ([dict(id=job)] if read_json(output/'electric_report.json',{}).get('feasible') else [])
            publish(root,job,status,rows)
        if request.get('mode')=='search':
            candidates=read_json(output/'candidates.json',[])
            selected=next((c for c in candidates if c['id']==candidate),None) if candidate else (candidates[0] if candidates else None)
            if candidate and selected is None:
                if re.fullmatch(r'[a-f0-9]{12}',candidate) and read_json(output/'candidates'/candidate/'electric_report.json',{}).get('feasible'):selected=dict(id=candidate)
                else:raise ValueError('Unknown electric search candidate')
            case=output/'candidates'/selected['id'] if selected else None
            return dict(status,batch=True,candidates=candidates,attempts=read_json(output/'attempts.json',[]),batch_files=[name for name in ['attempts.json','candidates.json','search.json','options.json','electric.log'] if (output/name).is_file()],selected_candidate=selected['id'] if selected else None,
                output_subdir='candidates/'+selected['id']+'/' if selected else '',
                reports=[read_json(p,{}) for p in sorted(case.glob('leg_*_report.json'))] if case else [],
                report=read_json(case/'electric_report.json') if case else None,
                files=[p.name for p in case.iterdir() if p.is_file() and p.suffix in ('.csv','.xyzv','.json','.png','.log','.html')] if case else [])
        reports=[read_json(p,{}) for p in sorted(output.glob('leg_*_report.json'))]
        return dict(status,reports=reports,report=read_json(output/'electric_report.json'),files=[p.name for p in output.iterdir() if p.is_file() and p.suffix in ('.csv','.xyzv','.json','.png','.log','.html')]) if output.is_dir() else status

    def cancel_electric(self,name,job):
        self.electric_status(name,job)
        with self.lock:
            process=self.electric_processes.get((name,job))
            if process is not None and process.poll() is None:
                process.terminate()
                try:process.wait(timeout=2)
                except subprocess.TimeoutExpired:process.kill();process.wait(timeout=3)
                atomic_json(self.folder(name)/'electric'/job/'status.json',dict(state='cancelled',message='Electric study stopped; completed leg results preserved.'))
        return self.electric_status(name,job)

    def cache_status(self):
        baseline = read_json(self.cache/'baseline_manifest.json',{})
        rows = []
        for body in BODIES:
            entries = [read_json(p,{}) for p in self.cache.glob(body+'_*.json')]
            rows.append(dict(body=body,tables=len(entries),
                             start_jd=min((m['start_jd'] for m in entries),default=None),
                             end_jd=max((m['end_jd'] for m in entries),default=None),
                             minimum_step_days=min((m['max_step_days'] for m in entries),default=None)))
        return dict(planets=rows,baseline=baseline,folder=str(self.cache),
                    bytes=sum(p.stat().st_size for p in self.cache.iterdir() if p.is_file()) if self.cache.exists() else 0)

    def bootstrap(self):
        db = load_database()
        presets = []
        for p in (RESOURCE_ROOT/'examples').glob('*.json'):
            c = read_json(p,{})
            presets.append(dict(id=p.stem,target=c.get('target'),name=c.get('display_name') or p.stem.replace('_',' ').title()))
        from moon_targets import target_options,MOON_SYSTEMS,parent_search_identity,parent_aliases,CATALOG
        return dict(version=APP_VERSION,moon_bridge_studies=read_json(RESOURCE_ROOT/'departure_seeds/moon_bridge_studies.json',{}).get('missions',[]),moon_aliases=parent_aliases(),moon_catalog_date=CATALOG['as_of'],moon_parents={p:d for p in MOON_SYSTEMS if (d:=parent_search_identity(p))},moon_targets={body:target_options(body) for body in MOON_SYSTEMS},community=community_settings(),minimum_c3_floor=HARD_MIN_C3,token=self.token,planets=list(BODIES),
                    routes=[dict(id=r['id'],target=r['target'],bodies=r['bodies'],dsm_legs=r['dsm_legs']) for r in db['sequences']],
                    custom_routes=['EX','EdvEX','EVX','EVEX','EVEEX','EJX','EdvEJX','EVEEJX','ESX','EJSX'],
                    presets=presets,runs=self.catalog(),cpu_count=os.cpu_count() or 2,active=self.active)

    def lookup(self,query,epoch,refresh=False):
        key = query.strip().casefold()
        with self.lookup_lock:
            from moon_targets import named_moon
            moon=named_moon(query)
            if moon:
                from horizons_targets import moon_model_notice
                moon['model_limitation']=moon_model_notice(moon)
                register_target(moon)
                from moon_targets import parent_search_identity
                parent=parent_search_identity(moon['parent_body'])
                if parent:
                    self.targets[moon['parent_body'].casefold()]=parent;register_target(parent)
                    atomic_json(self.targets_path,self.targets)
                return moon
            if not refresh and key in self.targets:
                from horizons_targets import canonical_target
                normalized=canonical_target(self.targets[key])
                if normalized!=self.targets[key]:
                    self.targets[key]=normalized;atomic_json(self.targets_path,self.targets)
                return dict(normalized,cached_lookup=True)
            if self.active and read_json(self.folder(self.active)/'gui_status.json',{}).get('state')=='preparing':
                raise ValueError('Ephemerides are downloading. Resolve another target after preparation completes.')
            result = resolve(query,epoch)
            if not result.get('ambiguous'):
                self.targets[key] = result
                atomic_json(self.targets_path,self.targets)
            return result

    def export_search_options(self,config=None,run=None):
        from search_options import export_options
        if (config is None)==(run is None):
            raise ValueError('Export either the current config or one saved run')
        if run is not None:
            root=self.folder(run)
            config=read_json(root/'request.json') or read_json(root/'run_manifest.json',{}).get('config')
            if not config:raise ValueError('Saved search settings not found')
        if config.get('propulsion_mode')=='electric':
            portable={k:config.get(k) for k in ('propulsion_mode','electric_options','electric_search','electric_preset')}
            return dict(filename='RoLaMGAS-electric-options.json',document=dict(format='rolamgas-electric-options',version=1,config=portable),notes=['Electric settings only; cached vectors and control files are not included.'])
        return export_options(config)

    def import_search_options(self,document):
        from search_options import import_options
        if isinstance(document,dict) and document.get('format')=='rolamgas-electric-options':
            from search_options import _object
            from electric_propulsion import normalize_options,study_presets
            from electric_search import normalize_search
            raw=_object(document)
            if raw.get('version')!=1:raise ValueError('Unsupported electric options version')
            c=raw.get('config',{});preset=c.get('electric_preset')
            if preset is not None and preset not in {p['id'] for p in study_presets()}:raise ValueError('Unknown electric preset')
            values=dict(propulsion_mode='electric',electric_options=normalize_options(c.get('electric_options')),electric_search=normalize_search(c['electric_search']) if c.get('electric_search') else {},electric_preset=preset)
            return dict(config=values,has_trajectory=False,requires_target_resolution=False,notes=['Electric controls loaded; starting a search is a separate action.'])
        result=import_options(document)
        obj=result['config'].get('target_object')
        if obj:
            confirmed=next((d for d in self.targets.values() if str(d['id'])==str(obj['id']) and d['name']==obj['name']),None)
            result['requires_target_resolution']=confirmed is None
            # Never treat a descriptor in an imported file as a trusted local one.
            if confirmed:
                result['config']['target_object']=dict(confirmed)
                result['notes']=[n for n in result['notes'] if not n.startswith('Confirm this Horizons target')]
                result['notes'].append('This target matches a resolved identity already cached by this client; no network lookup was made.')
        result['has_trajectory']=bool(document.get('trajectory'))
        return result

    def import_website_candidate(self,document):
        """Load one selected solution; this path never starts random optimization."""
        from search_options import import_options
        from trajectory_transfer import checked_record,pin_record_epochs
        parsed=import_options(document);record=checked_record(document.get('trajectory'))
        label=document.get('display_name','')
        if not isinstance(label,str) or len(label)>100 or any(ord(v)<32 for v in label):raise ValueError('Invalid imported display name')
        name='import_'+datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')+'_'+secrets.token_hex(3)
        output=self.folder(name);output.mkdir()
        source=str(document.get('source_candidate_id',''))[:100]
        def status(state,message,**extra):atomic_json(output/'gui_status.json',dict(state=state,message=message,**extra))
        status('preparing','Loading selected website trajectory. Using local JPL data or downloading missing coverage; no search is running.')
        atomic_json(output/'imported_record.json',record)
        config=pin_record_epochs(parsed['config'],record);config['cache']=str(self.cache);atomic_json(output/'request.json',config)
        def load():
            try:
                from mission_search import prepare
                from live_gallery import LiveGallery
                from trajectory_transfer import materialize
                obj=config.get('target_object');recovery=None
                if obj:
                    from trajectory_transfer import confirm_record_target
                    confirmed,recovery=confirm_record_target(obj,record,self.lookup,config['launch_start'])
                    from horizons_targets import target_for_epoch,moon_model_notice
                    notice=moon_model_notice(confirmed)
                    if notice:raise ValueError(notice)
                    confirmed=target_for_epoch(confirmed,record['dates_jd_tdb'][0])
                    config['target_object']=confirmed;config['target']=confirmed['name']
                c=normalize(config,HERE);routes=routes_for(c)
                if len(routes)!=1:raise ValueError('Selected-candidate import requires exactly one sequence')
                atomic_json(output/'request.json',c)
                atomic_json(output/'run_manifest.json',dict(config=c,routes=routes,source='Website selected-candidate import'))
                prepare(c,routes);ep=get_ephemerides(c,routes)
                q=materialize(record,c,routes[0],ep);q['source_candidate_id']=source
                if recovery:q['import_verification']['target_solution_recovery']=recovery
                accepted=q['status'].startswith('passes')
                summary=dict(candidates=[q] if accepted else [],near_misses=[] if accepted else [q],distinct_accepted=int(accepted),raw_accepted=int(accepted),completed_jobs=0,model='Saved website trajectory, recomputed with local JPL ephemerides',nbody_validated=False)
                atomic_json(output/'results.json',summary)
                LiveGallery(output,None,deferred=True,config=c).update(summary,dict(state='finished',completed_jobs=0,total_jobs=0),final=True)
                if label:self.name_candidate(name,q['id'],label)
                status('finished','Selected trajectory loaded and rechecked. No optimization was performed. Use Integrate & export for finite-radius planetary flybys.',candidate_id=q['id'])
                self._register_render_run(name)
            except Exception as exc:status('failed','Could not reproduce the selected candidate: '+str(exc))
        threading.Thread(target=load,daemon=True,name='website-candidate-import').start()
        return dict(run=name,optimization_performed=False)

    def confirmed_source_config(self,config,bodies):
        from copy import deepcopy
        from append_flyby import original_target_descriptors
        from horizons_targets import moon_model_notice
        descriptors=original_target_descriptors(config)
        minor={b for b in bodies if b not in BODIES}
        if not minor.issubset({d['name'] for d in descriptors}):
            raise ValueError('This candidate needs its original resolved Horizons target identities before adding a follow-on leg')
        confirmed={}
        for descriptor in descriptors:
            cached=next((d for d in self.targets.values() if str(d['id'])==str(descriptor['id']) and d['name']==descriptor['name']),None)
            if cached is None:
                raise ValueError('Resolve and confirm the original Horizons target before starting this follow-on search')
            notice=moon_model_notice(cached)
            if notice:raise ValueError(notice)
            confirmed[cached['name']]=dict(cached)
            register_target(cached)
        clean=deepcopy(config)
        if clean.get('target_object'):
            clean['target_object']=confirmed[clean['target_object']['name']]
        if clean.get('append_flyby'):
            extension=clean['append_flyby']
            extension['original_target_objects']=[confirmed[name] for name in sorted(minor)]
            old=extension.get('original_target_object')
            if old:extension['original_target_object']=confirmed[old['name']]
        return clean

    def start(self,request,recover_from=None,extensive_from=None):
        with self.lock:
            if self.process is not None and self.process.poll() is None:
                status=read_json(self.folder(self.active)/'gui_status.json',{})
                if status.get('state') in ('finished','failed','stopped'):
                    try:
                        self.process.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        raise ValueError('The previous search is finishing cleanup. Try again shortly.')
                else:
                    raise ValueError('A search is already running. Stop it before starting another.')
            request = dict(request)
            request['cache'] = str(self.cache)
            obj = request.get('target_object')
            if obj:
                confirmed = next((d for d in self.targets.values() if str(d['id'])==str(obj.get('id')) and d['name']==obj.get('name')),None)
                if not confirmed:
                    raise ValueError('Resolve and confirm this Horizons target first')
                request['target_object'] = confirmed
            extension=request.get('append_flyby')
            if extension:
                request=self.confirmed_source_config(request,extension.get('prefix',{}).get('bodies',[]))
            c = normalize(request,HERE)
            routes_for(c)
            name = datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')+'_'+secrets.token_hex(3)
            output = self.folder(name)
            output.mkdir()
            if extensive_from:
                from extensive_search import stage
                stage(self.folder(extensive_from),output)
            atomic_json(output/'request.json',request)
            atomic_json(output/'gui_status.json',dict(state='starting',message='Starting local search process.'))
            log = (output/'console.log').open('w',encoding='utf-8')
            try:
                flags = subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
                arguments=worker_command('gui_worker','--output',output)
                if extensive_from and c.get('guided_search'):arguments.append('--local-search')
                if recover_from:
                    arguments+=['--recover-from',str(self.folder(recover_from))]
                self.process = subprocess.Popen(arguments,
                                                cwd=HERE,stdout=log,stderr=subprocess.STDOUT,creationflags=flags,env=worker_environment(output/'console.log'))
            finally:
                log.close()
            self.active = name
            return dict(run=name)

    def recover(self,name):
        root=self.folder(name)
        request=read_json(root/'request.json')
        if not request or not (root/'run_manifest.json').exists():
            raise ValueError('No recoverable request/checkpoints for this run')
        return self.start(request,recover_from=name)

    def extensive_search(self,name,start=False,guided=False,deep=False,expand=True):
        from extensive_search import plan
        root=self.folder(name);raw=read_json(root/'request.json')
        if not raw:raise ValueError('Original search settings not found')
        proposed=plan(dict(raw,cache=str(self.cache)),HERE,guided=guided,deep=deep,expand=expand)
        if not start:return {k:v for k,v in proposed.items() if k!='request'}
        result=self.start(proposed['request'],extensive_from=name)
        atomic_json(self.folder(result['run'])/'extensive_search.json',dict(parent_run=name,guided=guided,deep=deep,changes=proposed['changes'],route_changes=proposed.get('route_changes',[]),added_sequences=proposed['added_sequences']))
        return result

    def share_candidate(self,name,identifier,confirmed=False):
        """Explicit user action, including for imports which bypass search uploads."""
        if confirmed is not True:raise ValueError('Confirm public sharing of this trajectory first')
        if not re.fullmatch(r'[a-f0-9]{12}',identifier):raise ValueError('Invalid candidate ID')
        from community import settings,public_record,exchange
        from trajectory_transfer import materialize
        pref=settings()
        if not pref['share_candidates'] or not pref['endpoint']:raise ValueError('Enable community sharing in Settings first')
        root=self.folder(name);q=read_json(root/'candidates'/(identifier+'.json'))
        if not q:raise ValueError('Candidate not found')
        manifest=read_json(root/'run_manifest.json',{})
        c=normalize(manifest.get('config') or read_json(root/'request.json'),HERE)
        route=next(r for r in routes_for(c) if r['id']==q['sequence'])
        record=public_record(q,c,route)
        if record is None:raise ValueError('Only eligible pass/yellow candidates can be shared')
        # Recompute the stored solution before publishing any science vectors.
        verified=materialize(record,c,route,get_ephemerides(c,[route]))
        record=public_record(verified,c,route)
        if record is None:raise ValueError('Rechecked trajectory does not meet public screening rules')
        from trajectory_prefixes import public_records
        records=public_records(verified,c,route);ids=[]
        from community import candidate_batches
        for batch in candidate_batches(records):ids.extend(exchange(pref['endpoint']+'/v1/candidates',dict(candidates=batch)).get('ids',[]))
        receipt=dict(ids=ids)
        if len(ids)!=len(records) or any(not isinstance(i,str) or not re.fullmatch(r'[a-f0-9]{64}',i) for i in ids):raise ValueError('No matching server receipt; please retry')
        result=dict(record_id=ids[0],prefixes_submitted=len(records)-1,message=f'Submitted to the community library with {len(records)-1} eligible planet-ending prefixes. Same-day duplicates keep the preferred representative.')
        atomic_json(root/'community_upload.json',result)
        return result

    def refine_candidate(self,name,identifier,days=30.,objective=None,prefer_outbound_encounters=None,inclination_target=None):
        from candidate_refinement import neighborhood_request
        if not re.fullmatch(r'[a-f0-9]{12}',identifier):raise ValueError('Invalid candidate ID')
        root=self.folder(name)
        candidate=read_json(root/'candidates'/(identifier+'.json'))
        if not candidate:raise ValueError('Candidate not found')
        target=None
        if objective=='inclination_target':
            from arrival_plane_objective import resolve_target
            target=resolve_target(candidate,inclination_target,self.cache);objective='inclination'
        if candidate.get('propulsion_mode')=='electric':
            from electric_refinement import request as refinement_request
            config=read_json(root/'request.json',{})
            options,search=refinement_request(candidate,config,HERE/'runs',days,objective or 'c3',target)
            return self.start_electric_search(options,search)
        manifest=read_json(root/'run_manifest.json',{})
        config=manifest.get('config') or normalize(read_json(root/'request.json'),HERE)
        route=next((r for r in manifest.get('routes',[]) if r['id']==candidate['sequence']),None)
        if route is None:route=next(r for r in routes_for(normalize(config,HERE)) if r['id']==candidate['sequence'])
        config=dict(config,arrival_plane_objective=target)
        if objective is not None:config['search_objective']=objective
        if prefer_outbound_encounters is not None:config['prefer_outbound_encounters']=prefer_outbound_encounters
        config=normalize(config,HERE)
        if candidate.get('lunar_departure'):
            from copy import deepcopy
            request=deepcopy(config)
            for key in ('launch_jd','effective_min_c3','event_windows_jd','arrival_window_jd'):request.pop(key,None)
            baseline={k:v for k,v in candidate.items() if k not in ('paths','planet_paths','manual_preview')}
            request.update(sequences=[route['id']],local_refinement=None,lunar_refinement=dict(candidate=baseline,days=float(days)))
            return self.start(request)
        request=neighborhood_request(config,route,candidate,name,days)
        return self.start(request)

    def append_candidate(self,name,identifier,body=None,count=1,minimum_days=80.,maximum_days=750.,dsm=False,target_object=None):
        from append_flyby import extension_request
        if not re.fullmatch(r'[a-f0-9]{12}',identifier):raise ValueError('Invalid candidate ID')
        root=self.folder(name);candidate=read_json(root/'candidates'/(identifier+'.json'))
        if not candidate:raise ValueError('Candidate not found')
        if self.selected_moon_export(name,identifier):raise ValueError('A moon trajectory is selected. Use the moon-aware onward search so its encounter and outgoing state are preserved.')
        manifest=read_json(root/'run_manifest.json',{})
        config=manifest.get('config') or normalize(read_json(root/'request.json'),HERE)
        route=next((r for r in manifest.get('routes',[]) if r['id']==candidate['sequence']),None)
        if route is None:route=next(r for r in routes_for(normalize(config,HERE)) if r['id']==candidate['sequence'])
        config=self.confirmed_source_config(config,candidate['bodies'])
        if target_object is not None:
            if not isinstance(target_object,dict):raise ValueError('Resolve and confirm the follow-on Horizons target first')
            confirmed=next((d for d in self.targets.values() if str(d['id'])==str(target_object.get('id')) and d['name']==target_object.get('name')),None)
            if confirmed is None:raise ValueError('Resolve and confirm the follow-on Horizons target first')
            return self.start(extension_request(config,route,candidate,name,body,count,minimum_days,maximum_days,dsm,target_object=dict(confirmed)))
        return self.start(extension_request(config,route,candidate,name,body,count,minimum_days,maximum_days,dsm))

    def return_to_earth(self,name,identifier,minimum_days=80.,maximum_days=750.,dsm=False):
        return self.append_candidate(name,identifier,body='Earth',count=1,
            minimum_days=minimum_days,maximum_days=maximum_days,dsm=dsm)

    def stop(self,name):
        with self.lock:
            if name!=self.active or self.process is None or self.process.poll() is not None:
                raise ValueError('This run is not active')
            (self.folder(name)/'stop.request').write_text('Stop requested by GUI\n',encoding='utf-8')
            return dict(stopping=True)

    def database_decision(self,name,run_local):
        if not isinstance(run_local,bool):raise ValueError('Choose whether to run the local search')
        with self.lock:
            if name!=self.active or self.process is None or self.process.poll() is not None:raise ValueError('This run is not awaiting a decision')
            root=self.folder(name)
            if read_json(root/'gui_status.json',{}).get('state')!='awaiting_database_decision':raise ValueError('This run is not awaiting a database decision')
            atomic_json(root/'database_decision.json',dict(run_local=run_local))
        return dict(run=name,run_local=run_local)

    def snapshot(self,name):
        output = self.folder(name)
        if not output.exists():
            raise ValueError('Run not found')
        electric_request=read_json(output/'request.json',{})
        electric_job=electric_request.get('electric_job') if electric_request.get('propulsion_mode')=='electric' else None
        if electric_job:self.electric_status(name,electric_job)
        status = read_json(output/'gui_status.json',{})
        error=read_json(output/'run_error.json')
        if error:
            status=dict(status,state='failed',message=error['type']+': '+error['message'])
        if name==self.active and self.process is not None and self.process.poll() is not None and status.get('state') in ('starting','preparing','checking_database','awaiting_database_decision','running'):
            status = dict(state='failed',message=f'Search process exited ({self.process.returncode}). See console log.')
            atomic_json(output/'gui_status.json',status)
        live = read_json(output/'live.json')
        if live is None and (output/'results.json').exists():
            with self.lock:
                if name not in self.building and name not in self.archive_errors:
                    self.building.add(name)
                    threading.Thread(target=self.build_archive,args=(name,),daemon=True).start()
            status = status or dict(state='loading',message='Preparing saved trajectory images…')
        if name in self.archive_errors:
            status = dict(state='failed',message=self.archive_errors[name])
        logs = ''
        log_path=output/'electric'/electric_job/'electric.log' if electric_job else output/'console.log'
        if log_path.exists():
            with log_path.open('rb') as stream:
                stream.seek(max(0,log_path.stat().st_size-12000))
                logs = stream.read().decode('utf-8',errors='replace')
        request=read_json(output/'request.json') or read_json(output/'run_manifest.json',{}).get('config',{})
        if live and live.get('candidates'):
            from live_gallery import plot_status
            # Older live.json files predate the hard launch-energy gate. Do not
            # hydrate or queue plots for those obsolete low-energy diagnostics.
            eligible=[q for q in live['candidates'] if supported_launch_energy(q.get('launch_c3_km2_s2'))]
            hydrated=[self._hydrate_render_row(name,q,request) for q in eligible]
            self._register_render_run(name)
            live=dict(live,revision=max(float(live.get('revision',0)),self.render_revision.get(name,0)),
                      distinct_accepted=max(0,live.get('distinct_accepted',0)-sum(q.get('status','').startswith('passes') for q in live['candidates'])+sum(q.get('status','').startswith('passes') for q in eligible)),
                      excluded_below_hard_c3_floor=len(live['candidates'])-len(eligible),
                      candidates=[dict(q,**plot_status(output/'candidates',q,request)) for q in hydrated])
        index=self.tour_index()
        if live and live.get('candidates'):live=dict(live,candidates=[dict(q,system_tours=index.summary(q['id'])) for q in live['candidates']])
        index.refresh()
        limits={k:request.get(k) for k in ('target','target_object','moon_target','min_c3','max_c3','arrival_date','arrival_tolerance_days','max_dsm_kms','max_single_dsm_kms','max_powered_flyby_kms','max_arrival_vinf_kms','vinf_tolerance_mps','max_years','search_objective','prefer_outbound_encounters')}
        limits['effective_min_c3']=max(float(request.get('min_c3') if request.get('min_c3') is not None else DEFAULT_MIN_C3),HARD_MIN_C3)
        return dict(run=name,status=status or dict(state='finished'),live=live,log=logs,system_tour_revision=index.revision,candidate_names=read_json(output/'candidate_names.json',{}),
                    heartbeat=read_json(output/'heartbeat.json'),database=read_json(output/'database_first.json',{}),
                    limits=limits,
                    can_retry=bool(request and not electric_job and request.get('propulsion_mode','chemical')=='chemical'
                                   and not any(request.get(k) for k in ('append_flyby','local_refinement','lunar_refinement'))
                                   and (output/'run_manifest.json').is_file() and (output/'results.json').is_file()),
                    deep_search=bool(request.get('deep_search')),
                    propulsion_mode=request.get('propulsion_mode','chemical'),electric_job=electric_job,
                    active=(self.electric_processes.get((name,electric_job)) is not None and self.electric_processes[(name,electric_job)].poll() is None) if electric_job else name==self.active and self.process is not None and self.process.poll() is None)

    def _hydrate_render_row(self,name,row,config):
        from candidate_status import unresolved_mismatch_sum,unresolved_mismatch_peak,modeled_plus_unresolved_mismatch
        q=row
        if not isinstance(row.get('total_unresolved_vinf_mismatch_mps'),(int,float)):
            path=self.folder(name)/'candidates'/(row['id']+'.json')
            try:stamp=path.stat().st_mtime_ns
            except OSError:stamp=None
            cache=getattr(self,'render_metadata',None)
            if cache is None:self.render_metadata=cache={}
            key=(name,row['id']);saved=cache.get(key)
            if saved is None or saved[0]!=stamp:
                full=read_json(path) or row
                fields=dict(total_unresolved_vinf_mismatch_mps=unresolved_mismatch_sum(full),
                            max_unresolved_vinf_mismatch_mps=unresolved_mismatch_peak(full),
                            modeled_plus_unresolved_mismatch_kms=modeled_plus_unresolved_mismatch(full))
                cache[key]=(stamp,fields)
                if len(cache)>10000:cache.pop(next(iter(cache)))
            else:fields=saved[1]
            q=dict(row,**fields)
        total=modeled_plus_unresolved_mismatch(q)
        return dict(q,modeled_plus_unresolved_mismatch_kms=total,
                    mismatch_screening_budget_exceeded=unresolved_mismatch_sum(q)>1e-6 and config.get('max_dsm_kms') is not None and total>config['max_dsm_kms']+1e-9)

    def _register_render_run(self,name):
        with self.lock:
            self.render_runs[name]=time.monotonic()
            if self.render_thread is None or not self.render_thread.is_alive():
                self.render_stop.clear()
                self.render_thread=threading.Thread(target=self._render_loop,daemon=True,name='trajectory-previews')
                self.render_thread.start()
            self.render_event.set()

    def render_candidate(self,name,identifier):
        if not re.fullmatch(r'[a-f0-9]{12}',identifier):raise ValueError('Invalid candidate ID')
        root=self.folder(name);q=read_json(root/'candidates'/(identifier+'.json'))
        if not q:raise ValueError('Candidate has not been published yet')
        from live_gallery import LiveGallery,plot_status
        config=read_json(root/'request.json') or read_json(root/'run_manifest.json',{}).get('config',{})
        gallery=LiveGallery(root,None,deferred=True,config=config)
        gallery.placeholder(q,force=True)
        status=plot_status(gallery.folder,q,config)
        if status['render_skipped']:
            state,message='skipped','Plot skipped for red diagnostic. Its science data and export options remain available.'
        elif status['image_ready']:
            state,message='ready','Trajectory preview is ready.'
        elif status['render_error']:
            state,message='failed',status['render_error']
        else:
            with self.lock:self.render_priority=(name,identifier,time.monotonic_ns())
            self._register_render_run(name)
            state,message='queued','Selected trajectory has priority over background previews. Numerical optimization continues.'
        return dict(state=state,message=message,card_url='/files/'+urllib.parse.quote(name)+'/candidates/'+identifier+'.card.json')

    def _next_render_task(self):
        from live_gallery import plot_status
        with self.lock:
            priority=self.render_priority
            names=sorted(self.render_runs,key=self.render_runs.get,reverse=True)
        if priority:
            name,identifier,_=priority;root=self.folder(name)
            q=read_json(root/'candidates'/(identifier+'.json'))
            config=read_json(root/'request.json') or read_json(root/'run_manifest.json',{}).get('config',{})
            if q and supported_launch_energy(q.get('launch_c3_km2_s2')) and plot_status(root/'candidates',q,config)['render_pending']:
                return name,q,config,priority
            with self.lock:
                if self.render_priority==priority:self.render_priority=None
        for name in names:
            root=self.folder(name);live=read_json(root/'live.json',{})
            config=read_json(root/'request.json') or read_json(root/'run_manifest.json',{}).get('config',{})
            for row in live.get('candidates',[]):
                if not supported_launch_energy(row.get('launch_c3_km2_s2')):continue
                row=self._hydrate_render_row(name,row,config)
                if not plot_status(root/'candidates',row,config)['render_pending']:continue
                q=read_json(root/'candidates'/(row['id']+'.json'))
                if q and plot_status(root/'candidates',q,config)['render_pending']:return name,q,config,None
        return None

    def _render_ephemeris(self,name,config):
        if config.get('propulsion_mode')=='electric':return None
        if name not in self.render_ephemerides:
            c=normalize(config,HERE)
            if not Path(c['cache']).exists():c['cache']=str(self.cache)
            ep=get_ephemerides(c,routes_for(c))
            if len(self.render_ephemerides)>=3:self.render_ephemerides.pop(next(iter(self.render_ephemerides)))
            self.render_ephemerides[name]=ep
        return self.render_ephemerides[name]

    def _render_loop(self):
        from live_gallery import LiveGallery
        while not self.render_stop.is_set():
            task=self._next_render_task()
            if task is None:
                self.render_event.wait(.25);self.render_event.clear();continue
            name,q,config,priority=task
            def preempted():
                with self.lock:current=self.render_priority
                return self.render_stop.is_set() or (current is not None and current[:2]!=(name,q['id']))
            try:
                if preempted():continue
                ep=self._render_ephemeris(name,config)
                with self.render_lock:
                    result=LiveGallery(self.folder(name),ep,deferred=True,config=config).render(q,cancel=preempted,force=priority is not None)
                if result!='preempted':
                    with self.lock:
                        self.render_revision[name]=time.time()
                        if self.render_priority==priority:self.render_priority=None
            except Exception as exc:
                from ephemeris import atomic_json
                folder=self.folder(name)/'candidates'
                atomic_json(folder/(q['id']+'.plot_error.json'),dict(message=str(exc),candidate_id=q['id']))
                atomic_json(folder/(q['id']+'.card.json'),dict(q,paths=[],planet_paths=[],render_pending=False,render_skipped=None,render_error=str(exc)))
                (folder/(q['id']+'.render_pending.json')).unlink(missing_ok=True)
                with self.lock:
                    self.render_revision[name]=time.time()
                    if self.render_priority==priority:self.render_priority=None

    def close_renderer(self):
        self.render_stop.set();self.render_event.set()
        if self.render_thread is not None:self.render_thread.join(timeout=3)

    def build_archive(self,name):
        try:
            from live_gallery import LiveGallery
            p = self.folder(name)
            c = normalize(read_json(p/'run_manifest.json')['config'],HERE)
            if not Path(c['cache']).exists():
                c['cache'] = str(self.cache)
            results = read_json(p/'results.json')
            LiveGallery(p,None,deferred=True,config=c).update(results,dict(state='finished',completed_jobs=results['completed_jobs'],
                                         total_jobs=results['completed_jobs']),final=True)
            self._register_render_run(name)
        except Exception as exc:
            self.archive_errors[name] = str(exc)
        finally:
            self.building.discard(name)




    def moon_export(self,name,identifier,branch):
        if not re.fullmatch(r'[a-f0-9]{12}',identifier) or not re.fullmatch(r'[a-f0-9]{12}',str(branch)):raise ValueError('Invalid candidate or moon branch ID')
        root=self.folder(name);output=root/'moon_targets'/identifier/branch
        if read_json(output/'status.json',{}).get('state')!='finished':raise ValueError('Select a completed moon-targeting branch')
        from celestia_package import export_report
        report=export_report(output,branch)
        candidate=root/'candidates'/(identifier+'.json');q=read_json(candidate,{})
        source_hash=report.get('source_candidate_sha256') or read_json(output/'source_export/integration_report.json',{}).get('source_candidate_sha256')
        from moon_targets import canonical_parent
        final=q.get('bodies',[])[-1:]
        same_parent=bool(final) and canonical_parent(final[0])==canonical_parent(report.get('parent_body'))
        if report.get('source_candidate_id')!=identifier or not same_parent or source_hash!=hashlib.sha256(candidate.read_bytes()).hexdigest():
            raise ValueError('Moon branch belongs to a different candidate revision. Recalculate moon targeting.')
        digest=hashlib.sha256((output/'trajectory.xyzv').read_bytes()).hexdigest()
        if report.get('trajectory_sha256') and report['trajectory_sha256']!=digest:raise ValueError('Moon trajectory checksum changed; recalculate moon targeting')
        return output,report,digest

    def selected_moon_export(self,name,identifier):
        if not re.fullmatch(r'[a-f0-9]{12}',identifier):raise ValueError('Invalid candidate ID')
        selection=read_json(self.folder(name)/'moon_targets'/identifier/'selection.json',{})
        if not selection.get('branch'):return None
        output,report,digest=self.moon_export(name,identifier,selection['branch'])
        if selection.get('trajectory_sha256')!=digest:raise ValueError('Selected moon trajectory changed. Select it again before exporting.')
        return output,report

    def select_moon_export(self,name,identifier,branch=None):
        if not re.fullmatch(r'[a-f0-9]{12}',identifier):raise ValueError('Invalid candidate ID')
        selection={}
        if branch:
            output,report,digest=self.moon_export(name,identifier,branch)
            selection=dict(branch=branch,trajectory_sha256=digest)
        atomic_json(self.folder(name)/'moon_targets'/identifier/'selection.json',selection)
        return self.export_status(name,identifier)

    def share_export(self,name,identifier,output,moon_branch=None):
        if read_json(self.folder(name)/'candidates'/(identifier+'.json'),{}).get('propulsion_mode')=='electric':
            return dict(state='local_only',message='Electric exports are saved locally; shared Lambert upload is not used for finite-thrust candidates.')
        """Nonblocking sharing never changes success or availability of local exports."""
        from community import settings
        pref=settings()
        if not pref['share_candidates'] or not pref['endpoint']:return dict(state='disabled',message='Export sharing is off or not configured.')
        output=Path(output)
        if not (output/'trajectory.xyzv').is_file():return dict(state='none')
        stamp=(output/'trajectory.xyzv').stat().st_mtime_ns
        key=str(output)
        with self.lock:
            prior=self.export_shares.get(key) or read_json(output/'export_sharing.json',{})
            if prior.get('stamp')==stamp and (prior.get('state') in ('sharing','shared','not_shared') or prior.get('retry_after',0)>time.time()):return prior
            status=dict(state='sharing',stamp=stamp,message='Sharing integrated trajectory in the background...')
            self.export_shares[key]=status
        def upload():
            try:
                from export_sharing import publish,bundle
                root=self.folder(name);candidate=read_json(root/'candidates'/(identifier+'.json'))
                config=normalize(read_json(root/'run_manifest.json',{}).get('config') or read_json(root/'request.json'),HERE)
                route=next(r for r in routes_for(config) if r['id']==candidate['sequence'])
                with self.lock:
                    if (output/'trajectory.xyzv').stat().st_mtime_ns!=stamp:return
                    prepared=bundle(output,candidate,config,route,moon_branch)
                result=publish(output,candidate,config,route,moon_branch,prepared=prepared)
            except ValueError as exc:result=dict(state='not_shared',message=str(exc))
            except Exception as exc:
                pending=getattr(exc,'code',None)==503
                result=dict(state='pending',message='Export sharing pending: '+('Cloudflare file storage is not enabled yet.' if pending else 'Upload unavailable; local files are saved.'),retry_after=time.time()+300)
            result['stamp']=stamp;self.export_shares[key]=result;atomic_json(output/'export_sharing.json',result)
        threading.Thread(target=upload,daemon=True).start()
        return status

    def watch_export(self,name,identifier,output,moon_branch=None):
        process=self.integrations[(name,identifier)]
        if not callable(getattr(process,'wait',None)):return
        def finished():
            process.wait()
            if read_json(output/'integration_status.json',{}).get('state')=='finished':self.share_export(name,identifier,output,moon_branch)
        threading.Thread(target=finished,daemon=True).start()

    def active_integration(self):
        """Terminal worker status releases the slot even during frozen-app shutdown."""
        with self.lock:
            for (name,identifier),process in self.integrations.items():
                if process.poll() is not None:continue
                output=self.integration_outputs.get((name,identifier),self.folder(name)/'exports'/identifier)
                status=read_json(output/'integration_status.json',{})
                if status.get('state') in ('failed','cancelled'):
                    process.terminate()
                    try:process.wait(timeout=2)
                    except subprocess.TimeoutExpired:process.kill();process.wait(timeout=3)
                    continue
                if status.get('state')=='finished':continue
                return dict(run=name,candidate=identifier,message=status.get('message','Integration running'))
        return None

    def cancel_integration(self,name,identifier):
        self.folder(name)
        if not re.fullmatch(r'[a-f0-9]{12}',identifier):raise ValueError('Invalid candidate ID')
        with self.lock:
            process=self.integrations.get((name,identifier))
            output=self.integration_outputs.get((name,identifier),self.folder(name)/'exports'/identifier)
            status=read_json(output/'integration_status.json',dict(state='none'))
            if not process or process.poll() is not None or status.get('state')=='finished':
                return dict(stopped=False,state=status.get('state','none'))
            process.terminate()
            try:process.wait(timeout=2)
            except subprocess.TimeoutExpired:process.kill();process.wait(timeout=3)
            status=dict(state='cancelled',message='Integration cancelled. Saved candidates and previous completed exports are preserved. Change the settings and integrate again.')
            atomic_json(output/'integration_status.json',status)
            return dict(status,stopped=True)

    def integrate(self,name,identifier,arrival_altitude_km=None,powered_flybys=None,post_flyby_months=0.,arrival_inclination_deg=None,refine_patches=True,patch_epoch_shift_days=2.):
        from integrate_export import validate_post_flyby_months,validate_patch_epoch_shift
        post_flyby_months=validate_post_flyby_months(post_flyby_months)
        selected=self.selected_moon_export(name,identifier)
        if selected:return self.integrate_moon_continuation(name,identifier,selected,post_flyby_months)
        from arrival_geometry import validate_inclination
        arrival_inclination_deg=validate_inclination(arrival_inclination_deg)
        post_flyby_months=validate_post_flyby_months(post_flyby_months)
        patch_epoch_shift_days=validate_patch_epoch_shift(patch_epoch_shift_days)
        if not isinstance(refine_patches,bool):raise ValueError('Patch refinement option must be boolean')
        if powered_flybys is not None and not isinstance(powered_flybys,bool):raise ValueError('Powered flyby option must be boolean')
        if arrival_altitude_km is not None:
            import math
            arrival_altitude_km=float(arrival_altitude_km)
            if not math.isfinite(arrival_altitude_km) or arrival_altitude_km<=0:raise ValueError('Arrival altitude must be positive and finite')
        if not re.fullmatch(r'[a-f0-9]{12}',identifier):
            raise ValueError('Invalid candidate ID')
        root=self.folder(name)
        candidate=root/'candidates'/(identifier+'.json')
        if not candidate.is_file():
            raise ValueError('Candidate not found')
        with self.lock:
            if self.active_integration():
                raise ValueError('An integration is already running. Use Cancel integration to stop it before retrying.')
            output=root/'exports'/identifier
            if (output/'integration_report.json').is_file():
                shutil.copytree(output,root/'export_history'/(identifier+'_'+datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')))
            output.mkdir(parents=True,exist_ok=True)
            request=read_json(root/'request.json') or read_json(root/'run_manifest.json',{})['config']
            request['cache']=str(self.cache)
            if powered_flybys is not None:request['powered_flybys']=powered_flybys
            config=output/'request.json'
            atomic_json(config,request)
            atomic_json(output/'integration_status.json',dict(state='running',message='Starting finite-radius integration…'))
            self.integration_outputs[(name,identifier)]=output
            flags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
            with (output/'integration.log').open('w',encoding='utf-8') as log:
                self.integrations[(name,identifier)]=subprocess.Popen(worker_command('integrate_export',
                       '--candidate',str(candidate),'--config',str(config),'--output',str(output),'--post-flyby-months',str(post_flyby_months),'--refine-patches' if refine_patches else '--no-refine-patches','--patch-epoch-shift-days',str(patch_epoch_shift_days))+(['--arrival-altitude-km',str(arrival_altitude_km)] if arrival_altitude_km is not None else [])+(['--powered-flybys' if powered_flybys else '--no-powered-flybys'] if powered_flybys is not None else [])+(['--arrival-inclination-deg',str(arrival_inclination_deg)] if arrival_inclination_deg is not None else []),
                       cwd=HERE,stdout=log,stderr=subprocess.STDOUT,creationflags=flags,env=worker_environment(output/'integration.log'))
            self.watch_export(name,identifier,output)
            return dict(started=True)

    def integrate_moon_continuation(self,name,identifier,selected,months):
        from moon_continuation import continuation_path
        source,report=selected
        if months==0:
            atomic_json(source/'continuation_selection.json',{})
            return dict(started=False,selected_moon=True)
        if report['target_mode']!='approach':raise ValueError('Post-moon continuation requires closest-approach mode; impact/entry stops at its interface')
        output=continuation_path(source,months)
        with self.lock:
            if self.active_integration():
                raise ValueError('An integration is already running. Use Cancel integration to stop it before retrying.')
            output.mkdir(parents=True,exist_ok=True)
            atomic_json(source/'continuation_selection.json',dict(folder=output.name,months=months))
            if read_json(output/'integration_status.json',{}).get('state')=='finished':return dict(started=False,selected_moon=True)
            atomic_json(output/'integration_status.json',dict(state='running',message='Starting unpowered moon-flyby continuation...'))
            self.integration_outputs[(name,identifier)]=output
            with (output/'integration.log').open('w',encoding='utf-8') as log:
                self.integrations[(name,identifier)]=subprocess.Popen(worker_command('moon_continuation',
                    '--source',str(source),'--output',str(output),'--cache',str(self.cache),'--months',str(months)),
                    cwd=HERE,stdout=log,stderr=subprocess.STDOUT,env=worker_environment(output/'integration.log'),
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        self.watch_export(name,identifier,output,selected[0].name)
        return dict(started=True,selected_moon=True)

    def moon_continuation_status(self,name,identifier,selected):
        source,report=selected;choice=read_json(source/'continuation_selection.json',{})
        if not choice:return source,dict(state='finished',report=report)
        from moon_continuation import continuation_path
        output=continuation_path(source,choice['months'])
        if output.name!=choice.get('folder'):raise ValueError('Moon continuation belongs to a changed source')
        status=read_json(output/'integration_status.json',dict(state='none'))
        process=self.integrations.get((name,identifier))
        if status['state']=='running' and (process is None or process.poll() is not None):
            status=dict(state='failed',message='Moon continuation exited unexpectedly. See its integration.log.')
        if status['state']=='finished':
            from celestia_package import export_report
            status['report']=export_report(output,source.name)
            digest=hashlib.sha256((output/'trajectory.xyzv').read_bytes()).hexdigest()
            if digest!=status['report'].get('trajectory_sha256'):raise ValueError('Moon continuation checksum changed; integrate it again')
        else:status['report']=report
        return output,status

    def export_status(self,name,identifier):
        if not re.fullmatch(r'[a-f0-9]{12}',identifier):
            raise ValueError('Invalid candidate ID')
        active=self.active_integration()
        selected=self.selected_moon_export(name,identifier)
        if selected:
            output,status=self.moon_continuation_status(name,identifier,selected)
            if status['state']=='finished':status['sharing']=self.share_export(name,identifier,output,selected[0].name)
            return dict(status,active_integration=active,export_kind='moon',branch=selected[0].name,
                file_base=output.relative_to(self.folder(name)).as_posix(),message=status.get('message','Selected moon-targeted branch is ready for export.'))
        output=self.folder(name)/'exports'/identifier
        status=read_json(output/'integration_status.json',dict(state='none'))
        process=self.integrations.get((name,identifier))
        if status['state']=='running' and (process is None or process.poll() is not None):
            status=dict(state='failed',message='Integration exited unexpectedly. See its integration.log.')
            atomic_json(output/'integration_status.json',status)
        if status['state']=='finished':
            status['report']=read_json(output/'integration_report.json',{})
            status['sharing']=self.share_export(name,identifier,output)
        return dict(status,active_integration=active)

    def _system_ops_source(self,name,identifier):
        if not isinstance(identifier,str) or not re.fullmatch(r'[a-f0-9]{12}',identifier):raise ValueError('Invalid candidate ID')
        root=self.folder(name).resolve();source=(root/'candidates'/(identifier+'.json')).resolve()
        if not source.is_relative_to(root) or not source.is_file():raise ValueError('Candidate not found in this run')
        candidate=read_system_json(source)
        if not isinstance(candidate,dict) or candidate.get('id')!=identifier:raise ValueError('Candidate identity differs from the selected file')
        config=read_system_json(root/'request.json') or read_system_json(root/'run_manifest.json',{}).get('config')
        if not isinstance(config,dict):raise ValueError('Saved search settings not found')
        return root,source,candidate,dict(config,cache=str(self.cache))

    def _system_ops_output(self,name,identifier,job):
        if not isinstance(identifier,str) or not re.fullmatch(r'[a-f0-9]{12}',identifier):raise ValueError('Invalid candidate ID')
        if not isinstance(job,str) or not re.fullmatch(r'[a-f0-9]{12}',job):raise ValueError('Invalid system exploration job ID')
        root=self.folder(name).resolve();output=(root/'system_ops'/identifier/job).resolve()
        if not output.is_relative_to(root):raise ValueError('System exploration folder is outside this run')
        return root,output

    def _system_ops_description(self,root,source,candidate,config):
        from system_ops import describe
        baseline=root/'exports'/candidate['id'];report=read_system_json(baseline/'integration_report.json',{})
        digest=hashlib.sha256(source.read_bytes()).hexdigest()
        if report.get('numerical_validation_passed') and report.get('source_candidate_sha256')==digest:
            arrival=read_system_json(baseline/'arrival_state.json')
            if isinstance(arrival,dict):config=dict(config,_system_ops_finite_arrival=arrival)
        return describe(candidate,config,self.cache)

    def arrival_inclination(self,name,identifier):
        from arrival_plane_objective import inclination_summary
        _,_,candidate,_=self._system_ops_source(name,identifier)
        return inclination_summary(candidate)

    def tour_index(self):
        from system_tour_index import TourIndex
        if not hasattr(self,'_tour_index'):self._tour_index=TourIndex(HERE/'runs')
        return self._tour_index

    def system_scene(self,name,identifier,job=None,display_moon_ids=None):
        from system_scene import SystemScenes
        _,_,candidate,_=self._system_ops_source(name,identifier)
        if not hasattr(self,'system_scenes'):self.system_scenes=SystemScenes(HERE/'system_scenes',self.cache)
        parent=candidate['bodies'][-1];start=candidate['dates_jd_tdb'][-1];end=None;previous=None
        if job:
            _,folder=self._system_ops_output(name,identifier,job);report=read_system_json(folder/'report.json',{})
            if report:
                start=report['start_jd_tdb'];end=report['end_jd_tdb'];previous=(report.get('source') or {}).get('ephemeris_sources')
        return self.system_scenes.start(parent,start,end,previous,display_moon_ids)

    def system_scene_status(self,key):
        return self.system_scenes.status(key) if hasattr(self,'system_scenes') else dict(state='none')

    def system_ops_info(self,name,identifier):
        from system_ops import describe
        root,source,candidate,config=self._system_ops_source(name,identifier)
        info=self._system_ops_description(root,source,candidate,config)
        return dict(info,run=name,candidate=identifier,system_tours=self.tour_index().summary(identifier),related_tours=self.tour_index().related(candidate))

    def truncate_system_ops(self,name,identifier,job,keep_encounters,limits=None):
        from system_ops_truncate import truncate
        from system_ops_continuation import read_parent
        root,previous=self._system_ops_output(name,identifier,job)
        if self.system_ops_status(name,identifier,job)['state']!='finished':raise ValueError('Finish or select a completed tour before undoing flybys')
        saved,_,hashes=read_parent(previous,identifier)
        if isinstance(keep_encounters,bool) or not isinstance(keep_encounters,int) or not 0<=keep_encounters<=len(saved.get('encounters',[])):raise ValueError('Invalid retained flyby count')
        new_job=secrets.token_hex(6);_,output=self._system_ops_output(name,identifier,new_job)
        try:
            report=truncate(previous,output,keep_encounters,identifier,hashes,limits=limits)
            atomic_json(output/'request.json',dict(operation='truncate',parent_job=job,keep_encounters=keep_encounters,next_leg_limits={k:report['options'].get(k) for k in ('max_inclination_deg','max_apoapsis_km')},source_candidate_id=identifier,source_run=name))
            atomic_json(output/'status.json',dict(state='finished',phase='complete',message=report['message'],started_unix=time.time(),updated_unix=time.time(),elapsed_seconds=0))
        except Exception as error:
            if output.exists():atomic_json(output/'status.json',dict(state='failed',message=str(error),started_unix=time.time(),updated_unix=time.time()))
            raise
        return dict(self.system_ops_status(name,identifier,new_job),run=name,candidate=identifier)

    def start_system_ops(self,name,identifier,options=None,continue_from_job=None,disposal_options=None,capture_moon_options=None,restore_checkpoint=None):
        from system_ops import describe,normalize_options
        if (capture_moon_options is not None or restore_checkpoint is not None) and continue_from_job is None:raise ValueError('Select a saved tour first')
        root,source,candidate,config=self._system_ops_source(name,identifier)
        info=self._system_ops_description(root,source,candidate,config)
        if not info.get('supported') or not info.get('ready'):raise ValueError(info.get('reason') or 'This arrival is not ready for system exploration')
        if options is not None and not isinstance(options,dict):raise ValueError('System exploration options must be an object')
        if capture_moon_options is not None and (not isinstance(capture_moon_options,dict) or set(capture_moon_options)!={'event_index'} or isinstance(capture_moon_options['event_index'],bool) or not isinstance(capture_moon_options['event_index'],int)):
            raise ValueError('Choose a verified moon encounter for insertion')
        options=normalize_options(options or {},info.get('parent'))
        if restore_checkpoint is not None and (not isinstance(restore_checkpoint,str) or not re.fullmatch(r'[a-f0-9]{32}',restore_checkpoint)):raise ValueError('Invalid plan checkpoint')
        continuation=None
        if disposal_options is not None:
            from system_disposal import normalize as disposal_settings
            disposal_options=disposal_settings(disposal_options,info['parent'])
            if continue_from_job is None:raise ValueError('Select a saved tour before targeting disposal')
        if continue_from_job is not None:
            from system_ops_continuation import read_parent
            _,previous=self._system_ops_output(name,identifier,continue_from_job)
            if self.system_ops_status(name,identifier,continue_from_job)['state']!='finished':raise ValueError('Select a finished tour before continuing')
            saved,rows,hashes=read_parent(previous,identifier)
            if saved.get('moon_capture',{}).get('completed'):raise ValueError('This branch is already in a moon orbit; select the pre-insertion tour to resume parent-system flybys')
            if saved.get('disposal',{}).get('completed'):raise ValueError('This branch already ends at atmospheric entry; select an earlier tour')
            if saved.get('source_candidate_sha256') and saved['source_candidate_sha256']!=hashlib.sha256(source.read_bytes()).hexdigest():raise ValueError('The source candidate changed since this tour was created')
            if options.get('correction_budget_scope')!='additional_leg' and options['max_total_correction_mps']+1e-6<saved.get('total_correction_mps',0):raise ValueError('Total correction budget is below the amount already spent')
            from system_ops_limits import check_state
            from system_ops import prepare_reference
            check_options=dict(options)
            from arrival_plane_objective import system_reference
            pending=system_reference(info['parent'],saved['start_jd_tdb'],check_options)
            prior=saved.get('inclination_reference') or {}
            if pending.get('pole_vector') is not None:check_options['_reference_pole']=pending['pole_vector']
            elif pending.get('moon_id')==prior.get('moon_id') and prior.get('pole_vector') is not None:check_options['_reference_pole']=prior['pole_vector']
            else:prepare_reference(self.cache,info['parent'],saved['start_jd_tdb'],check_options,lambda *a,**k:None,lambda:False,(saved.get('source') or {}).get('ephemeris_sources'))
            check_state(rows[-1,1:],info['parent'],check_options,'Saved starting orbit; raise/clear the limit or keep an earlier flyby')
            continuation=dict(continuation_folder=str(previous),continuation_hashes=hashes,continue_from_job=continue_from_job)
        if hasattr(self,'system_scenes'):self.system_scenes.cancel()
        with self.lock:
            # Include unfinished persisted jobs so restarting the GUI cannot
            # silently create another heavy worker behind the old one.
            for status_file in (HERE/'runs').glob('*/system_ops/*/*/status.json'):
                run,cand,job=status_file.parents[3].name,status_file.parents[1].name,status_file.parent.name
                if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',run) or not re.fullmatch(r'[a-f0-9]{12}',cand) or not re.fullmatch(r'[a-f0-9]{12}',job):continue
                if read_system_json(status_file,{}).get('state') in ('running','stopping'):
                    active=self.system_ops_status(run,cand,job)
                    if active['state'] in ('running','stopping'):raise ValueError('A system exploration is already running. Stop it or wait for it to finish.')
            job=secrets.token_hex(6);_,output=self._system_ops_output(name,identifier,job);output.mkdir(parents=True)
            # Immutable job inputs leave the selected interplanetary candidate unchanged.
            shutil.copy2(source,output/'source_candidate.json');atomic_json(output/'source_config.json',config)
            digest=hashlib.sha256(source.read_bytes()).hexdigest()
            request=dict(candidate_file=str(output/'source_candidate.json'),config_file=str(output/'source_config.json'),
                cache=str(self.cache),options=options,source_candidate_id=identifier,source_candidate_sha256=digest,
                source_run=name,created_unix=time.time())
            if continuation:request.update(continuation)
            if capture_moon_options is not None:
                if not continuation:raise ValueError('Select a finished, validated tour before confirming moon insertion')
                request.update(capture_moon_folder=str(previous),capture_moon_options=capture_moon_options)
            if restore_checkpoint is not None:
                if not continuation or not (previous/'checkpoints'/(restore_checkpoint+'.npz')).is_file():raise ValueError('That saved plan is no longer available')
                request.update(restore_checkpoint_folder=str(previous),restore_checkpoint=restore_checkpoint)
            if disposal_options is not None:request['disposal_options']=disposal_options
            baseline=root/'exports'/identifier;baseline_report=read_system_json(baseline/'integration_report.json',{})
            if (baseline/'trajectory.xyzv').is_file() and baseline_report.get('numerical_validation_passed') and baseline_report.get('source_candidate_sha256')==digest:
                request['baseline_folder']=str(baseline)
            atomic_json(output/'request.json',request)
            atomic_json(output/'status.json',dict(state='running',message='Starting system exploration...',phase='preparing',started_unix=time.time(),updated_unix=time.time()))
            try:
                with (output/'worker.log').open('w',encoding='utf-8') as log:
                    self.system_jobs[(name,identifier,job)]=subprocess.Popen(worker_command('system_ops_worker','--request',str(output/'request.json')),
                        cwd=HERE,stdout=log,stderr=subprocess.STDOUT,env=worker_environment(output/'worker.log'),creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
            except Exception as error:
                atomic_json(output/'status.json',dict(state='failed',message='Unable to start system exploration: '+str(error),updated_unix=time.time()));raise
        return dict(self.system_ops_status(name,identifier,job),started=True,run=name,candidate=identifier)

    def system_ops_status(self,name,identifier,job=None):
        if not isinstance(identifier,str) or not re.fullmatch(r'[a-f0-9]{12}',identifier):raise ValueError('Invalid candidate ID')
        root=self.folder(name).resolve();parent=(root/'system_ops'/identifier).resolve()
        if not parent.is_relative_to(root):raise ValueError('System exploration folder is outside this run')
        paths=sorted((p for p in parent.glob('*/status.json') if re.fullmatch(r'[a-f0-9]{12}',p.parent.name)),key=lambda p:p.parent.name) if parent.exists() else []
        histories=[]
        for path in paths:
            if not path.resolve().is_relative_to(root):continue
            row=read_system_json(path,{})
            started=float(row.get('started_unix',0))
            report=read_system_json(path.parent/'report.json',{})
            modified=max(f.stat().st_mtime for f in (path,path.parent/'report.json',path.parent/'request.json') if f.is_file())
            histories.append(dict(flybys=report.get('count'),focus_moon=report.get('focus_moon'),final_inclination_deg=report.get('final_inclination_deg'),capture_only=report.get('capture_only'),modified_unix=modified,job=path.parent.name,state=row.get('state','unknown'),message=row.get('message',''),started_unix=started,started_utc=datetime.fromtimestamp(started,timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z')))
        histories.sort(key=lambda q:q['started_unix'],reverse=True)
        if job is None:
            if not histories:return dict(state='none',job=None,report=None,preview=None,files=[],histories=[])
            job=histories[0]['job']
        _,output=self._system_ops_output(name,identifier,job)
        status=read_system_json(output/'status.json',dict(state='none'))
        process=self.system_jobs.get((name,identifier,job))
        if status.get('state') in ('running','stopping'):
            if process is not None and process.poll() is not None:
                status=dict(status,state='stopped' if (output/'stop.request').exists() else 'failed',
                    message='System exploration stopped; saved outputs preserved.' if (output/'stop.request').exists() else 'System worker exited unexpectedly; inspect worker.log.',updated_unix=time.time())
                atomic_json(output/'status.json',status)
            elif process is None:
                # An app restart loses the subprocess handle. Ask the old worker
                # to stop; its heartbeat/terminal status remains authoritative.
                (output/'stop.request').touch()
                fresh=time.time()-float(status.get('updated_unix',status.get('started_unix',0)))<30.
                status=dict(status,state='stopping' if fresh else 'failed',message='The app restarted; stopping the previous system worker.' if fresh else 'System worker was interrupted by an app restart; saved outputs preserved.')
                atomic_json(output/'status.json',status)
        files=[p.name for p in output.iterdir() if p.is_file() and p.suffix.lower() in ('.json','.csv','.xyzv','.png','.txt','.log','.html','.zip')] if output.is_dir() else []
        package=None
        packages=sorted(output.glob('packages/*/status.json'),key=lambda p:p.stat().st_mtime,reverse=True) if output.is_dir() else []
        if packages and re.fullmatch(r'[a-f0-9]{12}',packages[0].parent.name):
            package=self.system_package_status(name,identifier,job,packages[0].parent.name)
        progress={k:v for k,v in status.items() if k not in ('state','message','pid','started_unix','updated_unix','elapsed_seconds','report','preview')}
        from system_ops_ephemerides import repair_preview_lighting
        preview=repair_preview_lighting(read_system_json(output/'preview.json'),self.cache)
        recovery=None
        if status.get('state') in ('failed','stopped'):
            requested=read_system_json(output/'request.json',{}).get('continue_from_job')
            available=[h['job'] for h in histories if h['state']=='finished' and h['job']!=job]
            for previous_job in ([requested] if requested in available else [])+available:
                previous_report=read_system_json(parent/previous_job/'report.json',{})
                if previous_report.get('complete') and previous_report.get('numerical_validation_passed'):
                    recovery=previous_job;break
        from system_plan_history import list_rows as plan_history
        return dict(status,progress=progress,job=job,run=name,candidate=identifier,report=read_system_json(output/'report.json'),preview=preview,plan_checkpoints=plan_history(output),
            error=read_system_json(output/'error.json'),file_base=output.relative_to(root).as_posix(),files=files,histories=histories,package=package,recovery_job=recovery)

    def system_ops_attempts(self,name,identifier,job,offset=0,limit=100):
        from system_attempt_log import read
        _,folder=self._system_ops_output(name,identifier,job)
        return read(folder,offset,limit)

    def stop_system_ops(self,name,identifier,job,keep_checkpoint=None):
        status=self.system_ops_status(name,identifier,job);_,output=self._system_ops_output(name,identifier,job)
        if keep_checkpoint is not None and status['state'] not in ('running','stopping'):
            report=status.get('report') or {}
            if report.get('checkpoint_id')!=keep_checkpoint or not report.get('complete'):
                raise ValueError('The search ended before this stop request; the displayed earlier revision could not be retained. The completed study is preserved.')
            return dict(status,stopping=False)
        if status['state'] in ('running','stopping'):
            if status.get('phase') in ('clearance_audit','retained_tour_audit'):
                # Exploration is already over. Let its finite checks finish;
                # cancellation here would strand an otherwise resumable tour.
                return dict(status,stopping=True)
            if keep_checkpoint is None:
                keep_checkpoint=(status.get('report') or {}).get('checkpoint_id')
            if keep_checkpoint is not None:
                if not isinstance(keep_checkpoint,str) or not re.fullmatch(r'[a-f0-9]{32}',keep_checkpoint):raise ValueError('Invalid displayed tour checkpoint')
                (output/'keep.request').write_text(keep_checkpoint,encoding='ascii')
            (output/'stop.request').touch()
            saved=read_system_json(output/'status.json',{});atomic_json(output/'status.json',dict(saved,state='stopping',message='Stopping system exploration; preserving saved outputs.'))
            process=self.system_jobs.get((name,identifier,job))
            if process is not None:
                def finish_stop():
                    try:process.wait(timeout=300. if keep_checkpoint else 10.)
                    except subprocess.TimeoutExpired:
                        process.terminate()
                        try:process.wait(timeout=3.)
                        except subprocess.TimeoutExpired:process.kill();process.wait(timeout=3.)
                    with self.lock:
                        latest=read_system_json(output/'status.json',{})
                        if latest.get('state') in ('running','stopping') and output.is_dir():
                            try:atomic_json(output/'status.json',dict(latest,state='stopped',message='System exploration stopped; saved outputs preserved.',updated_unix=time.time()))
                            except FileNotFoundError:pass  # A removed run should not be recreated by a late stop callback.
                threading.Thread(target=finish_stop,daemon=True).start()
        return dict(self.system_ops_status(name,identifier,job),stopping=status['state'] in ('running','stopping'))

    def close_system_jobs(self):
        for (name,identifier,job,export),process in list(self.system_package_jobs.items()):
            if process.poll() is None:
                _,out=self._system_ops_output(name,identifier,job)
                (out/'packages'/export/'stop.request').touch()
        for (name,identifier,job),process in list(self.system_jobs.items()):
            if process.poll() is None:self.stop_system_ops(name,identifier,job)

    def transfer_system_ops(self,name,identifier,job):
        from system_mission_transfer import build
        _,study=self._system_ops_output(name,identifier,job)
        document=build(study,self.cache);atomic_json(study/'portable_mission.json',document)
        return dict(file=(study/'portable_mission.json').relative_to(self.folder(name)).as_posix())

    def import_system_mission(self,document):
        from system_mission_transfer import install
        if document.get('format')=='rolamgas-electric-mission':
            from electric_community import install as install_electric
            return install_electric(document,HERE/'runs',self.cache)
        owner=install(document,HERE/'runs',self.cache)
        self.tour_index().updated=0.
        return owner

    def share_system_mission(self,name,identifier,job):
        from mission_sharing import share_tour
        _,study=self._system_ops_output(name,identifier,job)
        return share_tour(study,self.cache)

    def package_system_ops(self,name,identifier,job,options=None):
        from system_ops_export import validate_options
        from system_ops_continuation import read_parent
        root,study=self._system_ops_output(name,identifier,job)
        if self.system_ops_status(name,identifier,job)['state']!='finished':raise ValueError('Finish the system tour before packaging')
        report,rows,hashes=read_parent(study,identifier)
        options=validate_options(options or {},report['parent'])
        with self.lock:
            for key,proc in self.system_package_jobs.items():
                if proc.poll() is None:raise ValueError('A system package is already being built')
            export=secrets.token_hex(6);output=study/'packages'/export;output.mkdir(parents=True)
            request=dict(study_folder=str(study),study_hashes=hashes,cache=str(self.cache),options=options,
                candidate_file=str(study/'source_candidate.json'),config_file=str(study/'source_config.json'))
            atomic_json(output/'request.json',request)
            atomic_json(output/'status.json',dict(state='running',message='Preparing the Celestia system-tour package...',started_unix=time.time()))
            try:
                with (output/'worker.log').open('w',encoding='utf-8') as log:
                    self.system_package_jobs[(name,identifier,job,export)]=subprocess.Popen(worker_command('system_ops_export','--request',str(output/'request.json')),
                        cwd=HERE,stdout=log,stderr=subprocess.STDOUT,env=worker_environment(output/'worker.log'),creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
            except Exception as error:
                atomic_json(output/'status.json',dict(state='failed',message=str(error)));raise
        return self.system_package_status(name,identifier,job,export)

    def stop_system_package(self,name,identifier,job,export):
        status=self.system_package_status(name,identifier,job,export)
        _,study=self._system_ops_output(name,identifier,job);output=study/'packages'/export
        if status['state'] in ('running','stopping'):
            (output/'stop.request').touch()
            saved=read_system_json(output/'status.json',{})
            atomic_json(output/'status.json',dict(saved,state='stopping',message='Stopping package export; the saved tour is unchanged.'))
            process=self.system_package_jobs.get((name,identifier,job,export))
            if process is not None:
                def finish():
                    try:process.wait(timeout=10.)
                    except subprocess.TimeoutExpired:
                        process.terminate()
                        try:process.wait(timeout=3.)
                        except subprocess.TimeoutExpired:process.kill();process.wait(timeout=3.)
                    with self.lock:
                        latest=read_system_json(output/'status.json',{})
                        if latest.get('state') in ('running','stopping') and output.is_dir():
                            try:atomic_json(output/'status.json',dict(latest,state='stopped',message='Package export stopped; the saved tour is unchanged.',updated_unix=time.time()))
                            except FileNotFoundError:pass
                threading.Thread(target=finish,daemon=True).start()
        return self.system_package_status(name,identifier,job,export)

    def system_package_status(self,name,identifier,job,export):
        root,study=self._system_ops_output(name,identifier,job)
        if not isinstance(export,str) or not re.fullmatch(r'[a-f0-9]{12}',export):raise ValueError('Invalid package ID')
        output=(study/'packages'/export).resolve()
        if not output.is_relative_to(root):raise ValueError('Package folder is outside this run')
        status=read_system_json(output/'status.json',dict(state='none'))
        process=self.system_package_jobs.get((name,identifier,job,export))
        if status.get('state') in ('running','stopping') and (process is None or process.poll() is not None):
            if process is None:(output/'stop.request').touch()
            status=dict(status,state='failed',message='Package worker interrupted; saved tour is unchanged.')
            atomic_json(output/'status.json',status)
        result=read_system_json(output/'report.json',{})
        return dict(status,export=export,job=job,file_base=output.relative_to(root).as_posix(),package_filename=result.get('package_filename'),report=result)

    def start_moon_bridge(self,name,identifier,moon_id,arrival_date,body=None,target_object=None,altitude_km=450.,max_added_mps=700.,arrival_window_days=1.,moon_date=None):
        from moon_targets import canonical_parent,target_options
        from ephemeris import jd
        if not re.fullmatch(r'[a-f0-9]{12}',identifier):raise ValueError('Invalid candidate ID')
        root=self.folder(name);candidate=root/'candidates'/(identifier+'.json');q=read_json(candidate)
        if not q:raise ValueError('Candidate not found')
        parent=canonical_parent(q['bodies'][-1]);moon=next((m for m in target_options(parent) if m['id']==str(moon_id)),None)
        if moon is None or not moon.get('gm') or not moon.get('radius_km'):raise ValueError('Select a moon with measured gravity and radius')
        selected=self.selected_moon_export(name,identifier)
        if selected:
            _,selected_report=selected
            if str(selected_report['moon_id'])!=str(moon_id):raise ValueError('The onward moon must match the selected moon trajectory. Cancel that selection to retarget a different moon.')
            if selected_report.get('target_mode')=='impact':raise ValueError('An impact branch cannot continue to another body; choose a moon approach instead.')
            moon_date=selected_report['target_date'].replace(' TDB','')
            altitude_km=selected_report['target_altitude_km']
        arrival=jd(arrival_date)
        if moon_date and abs(jd(moon_date)-q['dates_jd_tdb'][-1])>30:raise ValueError('Moon epoch must be within 30 days of the parent arrival')
        if not q['dates_jd_tdb'][-1]+30<arrival<q['dates_jd_tdb'][-1]+365.25*50:raise ValueError('Next arrival must be 30 days to 50 years after the parent encounter')
        altitude_km,max_added_mps,arrival_window_days=map(float,(altitude_km,max_added_mps,arrival_window_days))
        if not all(math.isfinite(v) for v in (altitude_km,max_added_mps,arrival_window_days)) or altitude_km<0 or not 0<max_added_mps<=10000 or not 0<=arrival_window_days<=365.:raise ValueError('Invalid moon altitude, correction cap or arrival window')
        if target_object is not None:
            if not isinstance(target_object,dict):raise ValueError('Resolve the next target first')
            confirmed=next((t for t in self.targets.values() if str(t['id'])==str(target_object.get('id')) and t['name']==target_object.get('name')),None)
            if confirmed is None:raise ValueError('Resolve the next target first')
            target_object=dict(confirmed)
        elif body not in BODIES:raise ValueError('Select a planet or resolve a Horizons object')
        with self.lock:
            if any(p.poll() is None for p in self.moon_jobs.values()):raise ValueError('Another moon solve is running; stop it or wait')
            branch=secrets.token_hex(6);output=root/'moon_bridges'/identifier/branch;output.mkdir(parents=True)
            config=read_json(root/'request.json') or read_json(root/'run_manifest.json',{}).get('config')
            if not config:raise ValueError('Saved search settings not found')
            atomic_json(output/'source_config.json',dict(config,cache=str(self.cache)))
            baseline=root/'exports'/identifier;old=read_json(baseline/'integration_report.json',{})
            if not old.get('numerical_validation_passed') or old.get('source_candidate_sha256')!=hashlib.sha256(candidate.read_bytes()).hexdigest():baseline=output/'source_export'
            request=dict(candidate_file=str(candidate),config_file=str(output/'source_config.json'),baseline_folder=str(baseline),cache=str(self.cache),parent=parent,moon_id=moon['id'],body=body,target_object=target_object,arrival_date=arrival_date,moon_date=moon_date,altitude_km=altitude_km,max_added_mps=max_added_mps,arrival_window_days=arrival_window_days)
            if selected:request.update(selected_moon_folder=str(selected[0]),selected_moon_sha256=hashlib.sha256((selected[0]/'trajectory.xyzv').read_bytes()).hexdigest(),source_candidate_id=identifier)
            atomic_json(output/'request.json',request);atomic_json(output/'status.json',dict(state='running',message='Starting finite moon-to-target bridge…'))
            with (output/'worker.log').open('w',encoding='utf-8') as log:
                self.moon_jobs[(name,identifier,branch)]=subprocess.Popen(worker_command('moon_bridge_worker','--request',str(output/'request.json')),cwd=HERE,stdout=log,stderr=log,env=worker_environment(output/'worker.log'),creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            return dict(branch=branch,state='running')

    def moon_bridge_status(self,name,identifier,branch,stop=False):
        if not re.fullmatch(r'[a-f0-9]{12}',identifier) or not re.fullmatch(r'[a-f0-9]{12}',branch):raise ValueError('Invalid moon bridge ID')
        root=self.folder(name);output=root/'moon_bridges'/identifier/branch;status=read_json(output/'status.json',dict(state='none'))
        process=self.moon_jobs.get((name,identifier,branch))
        if stop and status.get('state')=='running':(output/'stop.request').touch()
        if status.get('state')=='running' and (process is None or process.poll() is not None):status=dict(state='failed',message='Moon bridge worker interrupted. Saved source is unchanged.')
        return dict(status,file_base=output.relative_to(root).as_posix(),branch=branch)

    def target_moon(self,name,identifier,moon_id,mode='approach',altitude_km=1000.,max_added_mps=700.,effort='quick',inclination_deg=None,target_latitude_deg=None,target_longitude_deg=None,allow_projection=False):
        from moon_targets import validate_options
        if not re.fullmatch(r'[a-f0-9]{12}',identifier):raise ValueError('Invalid candidate ID')
        root=self.folder(name);candidate=root/'candidates'/(identifier+'.json');q=read_json(candidate)
        if not q:raise ValueError('Candidate not found')
        options=validate_options(q['bodies'][-1],moon_id,mode,altitude_km,max_added_mps,effort,inclination_deg,target_latitude_deg,target_longitude_deg,allow_projection)
        with self.lock:
            if any(p.poll() is None for p in self.moon_jobs.values()):raise ValueError('A moon-targeting branch is already running. Stop it or wait for it to finish.')
            branch=secrets.token_hex(6);output=root/'moon_targets'/identifier/branch;output.mkdir(parents=True)
            config=read_json(root/'request.json') or read_json(root/'run_manifest.json',{}).get('config')
            if not config:raise ValueError('Saved search settings not found')
            config=dict(config,cache=str(self.cache));atomic_json(output/'source_config.json',config)
            baseline=root/'exports'/identifier;baseline_report=read_json(baseline/'integration_report.json',{})
            reusable=(baseline/'trajectory.xyzv').is_file() and (baseline/'burns.csv').is_file() and baseline_report.get('numerical_validation_passed') and baseline_report.get('source_candidate_sha256')==hashlib.sha256(candidate.read_bytes()).hexdigest()
            worker_options=dict(allow_projection=options['allow_projection'],parent=options['parent'],moon_id=options['moon']['id'],mode=mode,altitude=options['altitude_km'],max_added_mps=options['max_added_mps'],effort=effort,inclination_deg=options['inclination_deg'],target_latitude_deg=None if options['target_point'] is None else options['target_point']['latitude_deg'],target_longitude_deg=None if options['target_point'] is None else options['target_point']['longitude_east_deg'])
            request=dict(candidate_file=str(candidate),config_file=str(output/'source_config.json'),cache=str(self.cache),options=worker_options)
            if reusable:request['baseline_folder']=str(baseline)
            atomic_json(output/'request.json',request);atomic_json(output/'status.json',dict(state='running',message='Starting moon-targeted branch...',started_unix=time.time()))
            with (output/'worker.log').open('w',encoding='utf-8') as log:
                self.moon_jobs[(name,identifier,branch)]=subprocess.Popen(worker_command('moon_targeting','--request',str(output/'request.json')),cwd=HERE,stdout=log,stderr=subprocess.STDOUT,env=worker_environment(output/'worker.log'),creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
            return dict(started=True,branch=branch,parent=options['parent'],moon=options['moon']['name'])

    def moon_target_status(self,name,identifier,branch=None):
        if not re.fullmatch(r'[a-f0-9]{12}',identifier):raise ValueError('Invalid candidate ID')
        parent=self.folder(name)/'moon_targets'/identifier
        if branch is None:
            paths=sorted(parent.glob('*/status.json'),key=lambda p:p.stat().st_mtime,reverse=True) if parent.exists() else []
            if not paths:return dict(state='none')
            branch=paths[0].parent.name
        if not re.fullmatch(r'[a-f0-9]{12}',branch):raise ValueError('Invalid moon branch ID')
        output=parent/branch;status=read_json(output/'status.json',dict(state='none'));process=self.moon_jobs.get((name,identifier,branch))
        if status['state']=='running' and process is not None and process.poll() is not None:
            status=dict(status,state='failed',message='Moon worker exited unexpectedly; inspect worker.log.');atomic_json(output/'status.json',status)
        selection=read_json(parent/'selection.json',{})
        return dict(status,branch=branch,selected_branch=selection.get('branch'))

    def stop_moon_target(self,name,identifier,branch):
        status=self.moon_target_status(name,identifier,branch)
        output=self.folder(name)/'moon_targets'/identifier/branch
        if status['state']=='running':(output/'stop.request').touch()
        return dict(stopping=status['state']=='running')

    def close_moon_jobs(self):
        for (name,identifier,branch),process in self.moon_jobs.items():
            if process.poll() is None:
                root=self.folder(name)
                for kind in ('moon_bridges','moon_targets','lunar_departures'):
                    folder=root/kind/identifier/branch
                    if folder.is_dir():(folder/'stop.request').touch();break

    def package(self,name,identifier,model='auto',arrival_altitude_km=None,powered_flybys=None,post_flyby_months=0.,arrival_inclination_deg=None,patch_dwarf_planet=False,dwarf_catalog_path=None,refine_patches=True,patch_epoch_shift_days=2.,patch_planet=False,patch_moon=False,patch_days=None,patch_step_days=None):
        if not re.fullmatch(r'[a-f0-9]{12}',identifier):raise ValueError('Invalid candidate ID')
        if patch_planet or patch_moon:
            from planet_moon_patch import validate_patch_days
            if patch_days is not None:patch_days=validate_patch_days(patch_days)
        from celestia_package import build_package
        root=self.folder(name)
        candidate=read_json(root/'candidates'/(identifier+'.json'))
        config=read_json(root/'request.json') or read_json(root/'run_manifest.json',{})['config']
        config=dict(config,cache=str(self.cache))
        selected=self.selected_moon_export(name,identifier)
        if selected:
            if patch_dwarf_planet:raise ValueError('The selected moon branch uses planet/moon patches, not a small-body patch')
            from integrate_export import validate_post_flyby_months
            post_flyby_months=validate_post_flyby_months(post_flyby_months)
            output,status=self.moon_continuation_status(name,identifier,selected)
            if status['state']!='finished' or status['report'].get('post_flyby_months',0.)!=post_flyby_months:
                self.integrate_moon_continuation(name,identifier,selected,post_flyby_months)
                return dict(state='integrating',message='Preparing the selected moon trajectory with the requested post-flyby duration.')
            result=build_package(output,candidate,config,model,moon_branch=selected[0].name,patch_planet=patch_planet,patch_moon=patch_moon,patch_days=patch_days,patch_step_days=patch_step_days)
            return dict(result,file_base=output.relative_to(root).as_posix())
        if patch_moon:raise ValueError('Use a completed moon-targeting branch before enabling its JPL moon patch')
        from integrate_export import validate_post_flyby_months,validate_patch_epoch_shift
        from arrival_geometry import validate_inclination
        arrival_inclination_deg=validate_inclination(arrival_inclination_deg)
        post_flyby_months=validate_post_flyby_months(post_flyby_months)
        patch_epoch_shift_days=validate_patch_epoch_shift(patch_epoch_shift_days)
        if not isinstance(refine_patches,bool):raise ValueError('Patch refinement option must be boolean')
        if model not in ('auto','Panels','RTG'):
            raise ValueError('Invalid model choice')
        status=self.export_status(name,identifier)
        requested_altitude=float(arrival_altitude_km) if arrival_altitude_km is not None else None
        if status['state']=='finished' and (status.get('report',{}).get('arrival_altitude_option_km')!=requested_altitude or
            (powered_flybys is not None and status.get('report',{}).get('powered_flybys_active',False)!=powered_flybys) or
            status.get('report',{}).get('post_flyby_months',0.)!=post_flyby_months or
            status.get('report',{}).get('arrival_inclination_option_deg')!=arrival_inclination_deg or
            status.get('report',{}).get('refine_patches_option',False)!=refine_patches or
            status.get('report',{}).get('patch_epoch_shift_days_option',2.)!=patch_epoch_shift_days):
            self.integrate(name,identifier,arrival_altitude_km,powered_flybys,post_flyby_months,arrival_inclination_deg,refine_patches,patch_epoch_shift_days)
            return dict(state='integrating',message='Updating trajectory export options; the previous export is preserved.')
        if status['state']!='finished':
            if status['state']!='running':
                self.integrate(name,identifier,arrival_altitude_km,powered_flybys,post_flyby_months,arrival_inclination_deg,refine_patches,patch_epoch_shift_days)
            return dict(state='integrating',message='Integrating the trajectory before packaging.')
        result=build_package(root/'exports'/identifier,candidate,config,model,patch_dwarf_planet,dwarf_catalog_path,patch_planet=patch_planet,patch_days=patch_days,patch_step_days=patch_step_days)
        return dict(result,file_base='exports/'+identifier)

    def open_package_folder(self,name,identifier):
        if not re.fullmatch(r'[a-f0-9]{12}',identifier):
            raise ValueError('Invalid candidate ID')
        selected=self.selected_moon_export(name,identifier)
        folder=(self.moon_continuation_status(name,identifier,selected)[0] if selected else self.folder(name)/'exports'/identifier)/'celestia_package'
        if not folder.is_dir():
            raise ValueError('Export a Celestia package first')
        if os.name=='nt':
            os.startfile(str(folder))
        else:
            subprocess.Popen(['open' if sys.platform=='darwin' else 'xdg-open',str(folder)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        return dict(opened=True)


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    @property
    def app(self):
        return self.server.app

    def json(self,value,status=200):
        raw = json.dumps(value,allow_nan=False).encode()
        self.send_response(status)
        self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Length',str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        try:
            url = urllib.parse.urlparse(self.path)
            params = urllib.parse.parse_qs(url.query)
            if url.path=='/api/ping':
                return self.json(dict(app='trajectory-explorer-gui',version=APP_VERSION,instance_id=self.server.instance_id,runtime_path=runtime_path()))
            if url.path=='/api/bootstrap':
                return self.json(self.app.bootstrap())
            if url.path=='/api/update-status':
                return self.json(self.app.update_check.snapshot())
            if url.path=='/api/cache':
                return self.json(self.app.cache_status())
            if url.path=='/api/electric/presets':
                from electric_propulsion import study_presets,vehicle_presets,MASS_SCALED_FIELDS
                from electric_search import REFERENCE_VEHICLES
                return self.json(dict(missions=study_presets(),vehicles=vehicle_presets(),recommended_vehicles=REFERENCE_VEHICLES,mass_scaled_fields=MASS_SCALED_FIELDS,jobs=self.app.electric_catalog()))
            if url.path=='/api/system-ops/library':
                index=self.app.tour_index();index.updated=0.;index.refresh()
                return self.json(dict(candidates=[dict(candidate=identifier,summary=index.summary(identifier),studies=items) for identifier,items in index.by_id.items()]))
            if url.path=='/api/arrival-inclination':
                return self.json(self.app.arrival_inclination(params.get('run',[''])[0],params.get('candidate',[''])[0]))
            if url.path=='/api/system-ops/info':
                return self.json(self.app.system_ops_info(params.get('run',[''])[0],params.get('candidate',[''])[0]))
            if url.path=='/api/system-ops/status':
                return self.json(self.app.system_ops_status(params.get('run',[''])[0],params.get('candidate',[''])[0],params.get('job',[None])[0]))
            if url.path=='/api/system-ops/attempts':
                return self.json(self.app.system_ops_attempts(params.get('run',[''])[0],params.get('candidate',[''])[0],params.get('job',[''])[0],params.get('offset',[0])[0],params.get('limit',[100])[0]))
            if url.path=='/api/electric/status':
                return self.json(self.app.electric_status(params.get('run',[''])[0],params.get('job',[''])[0],params.get('candidate',[None])[0]))
            if url.path=='/api/runs':
                return self.json(self.app.catalog())
            if url.path=='/api/preset':
                name = params.get('name',[''])[0]
                if not re.fullmatch(r'[A-Za-z0-9_-]+',name):
                    raise ValueError('Invalid preset')
                return self.json(read_json(RESOURCE_ROOT/'examples'/(name+'.json')))
            if url.path=='/api/moon-bridge-status':
                return self.json(self.app.moon_bridge_status(params.get('run',[''])[0],params.get('candidate',[''])[0],params.get('branch',[''])[0]))
            if url.path=='/api/request':
                root=self.app.folder(params.get('run',[''])[0])
                return self.json(read_json(root/'request.json') or read_json(root/'run_manifest.json',{}).get('config'))
            if url.path=='/api/live':
                return self.json(self.app.snapshot(params.get('run',[''])[0]))
            if url.path=='/api/export-status':
                return self.json(self.app.export_status(params.get('run',[''])[0],params.get('candidate',[''])[0]))
            if url.path=='/api/moon-target-status':
                return self.json(self.app.moon_target_status(params.get('run',[''])[0],params.get('candidate',[''])[0],params.get('branch',[None])[0]))
            if url.path.startswith('/files/'):
                parts = urllib.parse.unquote(url.path).split('/',3)
                if len(parts)!=4:
                    raise ValueError('Invalid file path')
                root = self.app.folder(parts[2]).resolve()
                path = (root/parts[3]).resolve()
                if not path.is_relative_to(root) or path.suffix.lower() not in ('.json','.png','.tsv','.html','.md','.log','.csv','.xyzv','.ssc','.txt','.zip'):
                    raise ValueError('File is outside this run')
            elif url.path in ('/gui_assets/launch_mass_c3.png','/gui_assets/rolamgas-icon.png','/gui_assets/launch_performance_curves.json','/gui_assets/international_launch_performance.png','/gui_assets/launch_energy_reference.json','/gui_assets/interface_theme.css','/gui_assets/body_rotation.json','/gui_assets/TEXTURE_CREDITS.txt','/gui_assets/mission_dv_reference.json'):
                path=RESOURCE_ROOT/'gui_assets'/url.path.rsplit('/',1)[-1]
            elif url.path.startswith('/gui_assets/body_textures/'):
                root=(RESOURCE_ROOT/'gui_assets/body_textures').resolve()
                name=urllib.parse.unquote(url.path[len('/gui_assets/body_textures/'):])
                path=(root/name).resolve()
                if Path(name).name!=name or not path.is_relative_to(root) or path.suffix.lower() not in ('.jpg','.png','.js','.json','.txt','.license'):
                    raise ValueError('Invalid body texture path')
            elif url.path in tuple('/gui_assets/planet_textures/2k_'+name+'.jpg' for name in ('mercury','venus_atmosphere','earth_daymap','mars','jupiter','saturn','uranus','neptune','moon'))+tuple('/gui_assets/planet_textures/'+name for name in ('zula_mars.jpg','zula_jupiter.jpg','zula_neptune.jpg','zula_saturn.png','zula_uranus.png')):
                path=RESOURCE_ROOT/'gui_assets'/'planet_textures'/url.path.rsplit('/',1)[-1]
            elif url.path in ('/gui_assets/fonts/Orbitron-Variable.ttf','/gui_assets/fonts/Exo2-Variable.ttf','/gui_assets/fonts/Exo2-Italic-Variable.ttf','/gui_assets/fonts/Greyscale_Basic_Bold.ttf','/gui_assets/fonts/Greyscale_Basic_Bold_Italic.ttf','/gui_assets/fonts/Greyscale_Basic_Regular.ttf','/gui_assets/fonts/Greyscale_Basic_Regular_Italic.ttf'):
                path=RESOURCE_ROOT/'gui_assets'/'fonts'/url.path.rsplit('/',1)[-1]
            elif url.path in ('/','/gui.html','/gui.js','/extensive_search_gui.js','/api_errors.js','/viewer_time.js','/tour_library.js','/mission_budget.js','/body_rotation.js','/planet_preview.js','/electric_gui.js','/system_ops_gl.js','/system_ops_view.js','/system_ops_gui.js','/browser_lifecycle.js','/mission_metrics.js','/launch_energy_review.js','/gui.css'):
                path = RESOURCE_ROOT/('gui.html' if url.path=='/' else url.path[1:])
            else:
                self.send_error(404)
                return
            if not path.is_file():
                self.send_error(404)
                return
            raw = path.read_bytes()
            self.send_response(200)
            self.send_header('Content-Type',mimetypes.guess_type(path.name)[0] or 'application/octet-stream')
            self.send_header('Cache-Control','no-cache')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Content-Length',str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        except (ValueError,OSError,KeyError) as exc:
            self.json(dict(error=str(exc)),400)
        except (BrokenPipeError,ConnectionResetError):
            pass

    def do_POST(self):
        try:
            origin = self.headers.get('Origin','')
            allowed = (f'http://127.0.0.1:{self.server.server_port}',f'http://localhost:{self.server.server_port}')
            # Unload beacons cannot set a custom header. Accept the session
            # token in their small JSON body only on this lifecycle endpoint.
            if self.path=='/api/browser-tab':
                size=int(self.headers.get('Content-Length','0'))
                if not 0<size<=4096:raise ValueError('Invalid tab event size')
                value=json.loads(self.rfile.read(size))
                if not isinstance(value,dict):raise ValueError('Invalid tab event')
                token=self.headers.get('X-Explorer-Token') or value.get('token')
                if not isinstance(token,str) or not secrets.compare_digest(token,self.app.token) or (origin and origin not in allowed):
                    return self.json(dict(error='Invalid local application session'),403)
                return self.json(self.app.browser_tabs.update(value.get('tab'),value.get('event','alive'),value.get('visible',True)))
            if self.headers.get('X-Explorer-Token')!=self.app.token or (origin and origin not in allowed):
                return self.json(dict(error='Invalid local application session'),403)
            size = int(self.headers.get('Content-Length','0'))
            maximum=110000000 if self.path=='/api/system-ops/import' else 1024*1024 if self.path in ('/api/options/export','/api/options/import','/api/trajectory/import') else 200000
            if not 0<size<=maximum:
                raise ValueError('Invalid request size')
            value = json.loads(self.rfile.read(size))
            if self.path=='/api/community-settings':
                return self.json(save_community_settings(value))
            if self.path=='/api/check-updates':
                self.app.update_check.start()
                return self.json(self.app.update_check.snapshot())
            if self.path=='/api/options/export':
                return self.json(self.app.export_search_options(value.get('config'),value.get('run')))
            if self.path=='/api/options/import':
                return self.json(self.app.import_search_options(value.get('document')))
            if self.path=='/api/trajectory/import':
                return self.json(self.app.import_website_candidate(value.get('document')))
            if self.path=='/api/launch-performance':
                return self.json(self.app.launch_performance(value.get('c3')))
            if self.path=='/api/resolve':
                return self.json(self.app.lookup(value['query'],value.get('epoch','2030-01-01'),value.get('refresh',False)))
            if self.path=='/api/start':
                return self.json(self.app.start(value))
            if self.path=='/api/recover':
                return self.json(self.app.recover(value['run']))
            if self.path=='/api/refine':
                return self.json(self.app.refine_candidate(value['run'],value['candidate'],value.get('days',30.),value.get('objective'),value.get('prefer_outbound_encounters'),value.get('inclination_target')))
            if self.path=='/api/system-ops/transfer':return self.json(self.app.transfer_system_ops(value['run'],value['candidate'],value['job']))
            if self.path=='/api/system-ops/import':return self.json(self.app.import_system_mission(value['document']))
            if self.path=='/api/system-ops/share':return self.json(self.app.share_system_mission(value['run'],value['candidate'],value['job']))
            if self.path=='/api/share-candidate':
                return self.json(self.app.share_candidate(value['run'],value['candidate'],value.get('confirmed',False)))
            if self.path=='/api/return-earth':
                return self.json(self.app.return_to_earth(value['run'],value['candidate'],value.get('minimum_days',80.),value.get('maximum_days',750.),value.get('dsm',False)))
            if self.path=='/api/append-flyby':
                return self.json(self.app.append_candidate(value['run'],value['candidate'],value.get('body'),value.get('count',1),
                    value.get('minimum_days',80.),value.get('maximum_days',750.),value.get('dsm',False),value.get('target_object')))
            if self.path=='/api/database-decision':
                return self.json(self.app.database_decision(value['run'],value.get('run_local')))
            if self.path=='/api/deep-plan':return self.json(self.app.extensive_search(value['run'],deep=True,expand=value.get('expand',True)))
            if self.path=='/api/deep-start':return self.json(self.app.extensive_search(value['run'],True,deep=True,expand=value.get('expand',True)))
            if self.path=='/api/guided-start':return self.json(self.app.extensive_search(value['run'],True,guided=True))
            if self.path=='/api/extensive-plan':return self.json(self.app.extensive_search(value['run']))
            if self.path=='/api/extensive-start':return self.json(self.app.extensive_search(value['run'],True))
            if self.path=='/api/stop':
                return self.json(self.app.stop(value['run']))
            if self.path=='/api/name-candidate':
                return self.json(self.app.name_candidate(value['run'],value['candidate'],value.get('name','')))
            if self.path=='/api/render-candidate':
                return self.json(self.app.render_candidate(value['run'],value['candidate']))
            if self.path=='/api/integrate':
                return self.json(self.app.integrate(value['run'],value['candidate'],value.get('arrival_altitude_km'),value.get('powered_flybys'),value.get('post_flyby_months',0.),value.get('arrival_inclination_deg'),value.get('refine_patches',True),value.get('patch_epoch_shift_days',2.)))
            if self.path=='/api/system-ops/scene':
                return self.json(self.app.system_scene(value['run'],value['candidate'],value.get('job'),value.get('display_moon_ids')))
            if self.path=='/api/system-ops/scene-stop':
                if hasattr(self.app,'system_scenes'):self.app.system_scenes.cancel(value.get('key'))
                return self.json(dict(state='stopped'))
            if self.path=='/api/system-ops/scene-status':
                return self.json(self.app.system_scene_status(value['key']))
            if self.path=='/api/system-ops/start':
                return self.json(self.app.start_system_ops(value['run'],value['candidate'],value.get('options'),value.get('continue_from_job'),value.get('disposal_options'),value.get('capture_moon_options'),value.get('restore_checkpoint')))
            if self.path=='/api/system-ops/truncate':
                return self.json(self.app.truncate_system_ops(value['run'],value['candidate'],value['job'],value['keep_encounters'],value.get('limits')))
            if self.path=='/api/system-ops/package':
                return self.json(self.app.package_system_ops(value['run'],value['candidate'],value['job'],value.get('options')))
            if self.path=='/api/system-ops/package-stop':
                return self.json(self.app.stop_system_package(value['run'],value['candidate'],value['job'],value['export']))
            if self.path=='/api/system-ops/package-status':
                return self.json(self.app.system_package_status(value['run'],value['candidate'],value['job'],value['export']))
            if self.path=='/api/system-ops/stop':
                return self.json(self.app.stop_system_ops(value['run'],value['candidate'],value['job'],value.get('keep_checkpoint')))
            if self.path=='/api/electric/start':
                if value.get('search') is not None:return self.json(self.app.start_electric_search(value.get('options'),value['search']))
                return self.json(self.app.start_electric(value.get('options'),value.get('run'),value.get('candidate'),value.get('preset')))
            if self.path=='/api/electric/cancel':
                return self.json(self.app.cancel_electric(value['run'],value['job']))
            if self.path=='/api/integration/cancel':
                return self.json(self.app.cancel_integration(value['run'],value['candidate']))
            if self.path=='/api/target-moon':
                return self.json(self.app.target_moon(value['run'],value['candidate'],value.get('moon_id'),value.get('mode','approach'),value.get('altitude_km',1000.),value.get('max_added_mps',700.),value.get('effort','quick'),value.get('inclination_deg'),value.get('target_latitude_deg'),value.get('target_longitude_deg'),value.get('allow_projection',False)))
            if self.path=='/api/moon-bridge':
                return self.json(self.app.start_moon_bridge(value['run'],value['candidate'],value['moon_id'],value['arrival_date'],value.get('body'),value.get('target_object'),value.get('altitude_km',450.),value.get('max_added_mps',700.),value.get('arrival_window_days',1.),value.get('moon_date')))
            if self.path=='/api/stop-moon-bridge':
                return self.json(self.app.moon_bridge_status(value['run'],value['candidate'],value['branch'],True))
            if self.path=='/api/stop-moon-target':
                return self.json(self.app.stop_moon_target(value['run'],value['candidate'],value['branch']))
            if self.path=='/api/select-moon-export':
                return self.json(self.app.select_moon_export(value['run'],value['candidate'],value.get('branch')))
            if self.path=='/api/package':
                return self.json(self.app.package(value['run'],value['candidate'],value.get('model','auto'),value.get('arrival_altitude_km'),value.get('powered_flybys'),value.get('post_flyby_months',0.),value.get('arrival_inclination_deg'),value.get('patch_dwarf_planet',False),value.get('dwarf_catalog_path'),value.get('refine_patches',True),value.get('patch_epoch_shift_days',2.),value.get('patch_target',value.get('patch_planet',False)),value.get('patch_moon',False),value.get('patch_days'),value.get('patch_step_days')))
            if self.path=='/api/dwarf-patch-info':
                from dwarf_planet_patch import patch_info
                root=self.app.folder(value['run'])
                config=read_json(root/'request.json') or read_json(root/'run_manifest.json',{})['config']
                return self.json(patch_info(config,value.get('dwarf_catalog_path')))
            if self.path=='/api/open-package-folder':
                return self.json(self.app.open_package_folder(value['run'],value['candidate']))
            if self.path=='/api/shutdown':
                self.json(dict(closing=True))
                request_server_close(self.server)
                return
            self.send_error(404)
        except Exception as exc:
            self.json(dict(error=str(exc)),400)


def request_server_close(server):
    with server.app.lock:
        if server.app._closing_requested:return
        server.app._closing_requested=True
    def close():
        try:server.app.close_workers()
        finally:server.shutdown()
    threading.Thread(target=close,daemon=True).start()


def watch_browser_tabs(server,finished):
    while not finished.wait(.5):
        if server.app.browser_tabs.should_close() is True:
            print('Last RoLaMGAS tab closed; saving work and shutting down.',flush=True)
            request_server_close(server)
            return


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--no-browser',action='store_true')
    p.add_argument('--port',type=int,default=0)
    p.add_argument('--instance-file',default=str(HERE/'gui_instance.json'))
    args = p.parse_args()
    instance_file = Path(args.instance_file)
    previous = read_json(instance_file,{})
    if previous and not args.no_browser:
        try:
            with urllib.request.urlopen(previous['url']+'api/ping',timeout=2) as response:
                ping = json.load(response)
            if (ping.get('app')=='trajectory-explorer-gui' and ping.get('version')==APP_VERSION
                    and ping.get('instance_id')==previous.get('instance_id') and ping.get('runtime_path')==runtime_path()):
                webbrowser.open(previous['url'])
                return
        except (OSError,ValueError,KeyError):
            pass
    app = App()
    app.update_check.start()
    server = ThreadingHTTPServer(('127.0.0.1',args.port),Handler)
    server.app = app
    server.instance_id = secrets.token_hex(12)
    url = f'http://127.0.0.1:{server.server_port}/'
    atomic_json(instance_file,dict(url=url,version=APP_VERSION,instance_id=server.instance_id,pid=os.getpid(),runtime_path=runtime_path()))
    print('RoLaMGAS: '+url,flush=True)
    browser_finished=threading.Event()
    browser_watch=threading.Thread(target=watch_browser_tabs,args=(server,browser_finished),daemon=True)
    browser_watch.start()
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever(poll_interval=.25)
    finally:
        browser_finished.set()
        browser_watch.join(timeout=1.)
        app.close_workers()
        app.close_renderer()
        server.server_close()
        if read_json(instance_file,{}).get('instance_id')==server.instance_id:
            instance_file.unlink(missing_ok=True)


if __name__=='__main__':
    main()
