"""Consolidate local Celestia orbit patches; keep exported addons portable.

No third-party Python packages required. Examples:
  python consolidate_celestia_patches.py --list
  python consolidate_celestia_patches.py --body Ganymede --body Callisto
  python consolidate_celestia_patches.py --body Ganymede --body Callisto --apply
  python consolidate_celestia_patches.py --package-addon Tianwen4 --zip Tianwen4.zip
  python consolidate_celestia_patches.py --restore

Without --apply, consolidation is a preview. --apply copies referenced files to
extras/patches/data, writes one merged Timeline per body, and renames originals
to .ssc.off. Mixed catalogs retain their spacecraft and appearance definitions.
Original data files and original exported ZIPs are untouched. The package command
restores only that addon's original catalogs INSIDE THE ZIP, not in Celestia.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import tempfile
import zipfile

try:
    from audit_celestia_addons import tokens, closing, properties, read_text, julian, readable, signature, ORBIT_KEYS
except ModuleNotFoundError:
    from tools.audit_celestia_addons import tokens, closing, properties, read_text, julian, readable, signature, ORBIT_KEYS

STATE_FILE='manifest.json'
PHASE_KEYS=ORBIT_KEYS|{'OrbitFrame','BodyFrame','CustomRotation','UniformRotation','FixedRotation',
                     'PrecessingRotation','SampledOrientation','ScriptedRotation','SpiceRotation',
                     'RotationPeriod','Obliquity','EquatorAscendingNode','RotationOffset','Orientation'}
ORBIT_ONLY=ORBIT_KEYS|{'OrbitFrame','Timeline','Beginning','Ending'}


def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):h.update(block)
    return h.hexdigest()


def objects(text):
    items=tokens(text);i=0;result=[]
    while i<len(items):
        begin=i;action='Add'
        if not items[i].quoted and items[i].value in ('Add','Replace','Modify'):
            action=items[i].value;i+=1
        if i+2>=len(items) or not items[i].quoted or not items[i+1].quoted or items[i+2].value!='{':
            i=begin+1
            if not items[begin].quoted and items[begin].value in ('{','['):i=closing(items,begin)+1
            continue
        stop=closing(items,i+2);names=[n for n in items[i].value.split(':') if n]
        if names:
            result.append(dict(names=names,parent=items[i+1].value,action=action,props=properties(items[i+3:stop]),
                start=items[begin].start,end=items[stop].end,line=items[begin].line))
        i=stop+1
    return result


def key(row):return row['parent'].casefold()+'/'+row['names'][0].casefold()


def quote(text):return '"'+text.replace('\\','\\\\').replace('"','\\"')+'"'


def render(props):
    return '\n'.join(name+' '+' '.join(t.raw for t in value) for name,value in props.items())


def phases(row):
    props=row['props'];begin=julian(props['Beginning'][0]) if 'Beginning' in props else -math.inf
    finish=julian(props['Ending'][0]) if 'Ending' in props else math.inf
    inherited={name:value for name,value in props.items() if name in PHASE_KEYS}
    if 'Timeline' not in props:
        return [dict(start=begin,end=finish,props=inherited)] if signature(props) else []
    items=props['Timeline'][1:-1];result=[];i=0;previous=begin
    while i<len(items):
        if items[i].value!='{' or items[i].quoted:i+=1;continue
        stop=closing(items,i);part=properties(items[i+1:stop]);i=stop+1
        a=julian(part['Beginning'][0]) if 'Beginning' in part else previous
        b=julian(part['Ending'][0]) if 'Ending' in part else finish
        active=dict(inherited)
        # A timeline phase supplies its own orbit, not a competing inherited orbit.
        if any(k in part for k in ORBIT_KEYS):
            active={k:v for k,v in active.items() if k not in ORBIT_KEYS}
        active.update({k:v for k,v in part.items() if k in PHASE_KEYS})
        if signature(active) and min(b,finish)>max(a,begin):result.append(dict(start=max(a,begin),end=min(b,finish),props=active))
        previous=b
    return result


def orbit_anchor(props):
    ellipse=props.get('EllipticalOrbit')
    if not ellipse:return None
    data=properties(ellipse[1:-1])
    try:return julian(data['Epoch'][0])
    except (KeyError,ValueError):return None


def safe_relative(root,name):
    target=(root/name).resolve()
    if not target.is_relative_to(root.resolve()):raise ValueError('Path leaves the Celestia extras directory: '+str(name))
    return target


def baseline_catalog(extras):
    result={};aliases={}
    for file in sorted((extras.parent/'data').glob('*.ssc')):
        text,_=read_text(file)
        if not re.search(r'"Sol(?:/|\")',text) or not any(name in text for name in ORBIT_KEYS):continue
        for row in objects(text):
            values=phases(row)
            if not values:continue
            # Core body catalogs normally use one timeless custom/Keplerian orbit.
            baseline=next((p for p in values if not math.isfinite(p['start']) and not math.isfinite(p['end'])),None)
            if baseline is None:continue
            result[key(row)]=dict(row,baseline=baseline)
            for name in row['names']:aliases[(row['parent']+'/'+name).casefold()]=key(row)
    return result,aliases


def load_state(extras):
    path=extras/'patches'/STATE_FILE
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else dict(schema_version=1,sources={},bodies={})


def source_catalogs(extras,state):
    """Replay saved originals, not generated appearance-only fragments."""
    result={}
    for name,record in state['sources'].items():
        backup=safe_relative(extras,record['backup'])
        if not backup.exists() or digest(backup)!=record['original_sha256']:raise ValueError('Saved original changed or is missing: '+record['backup'])
        active=safe_relative(extras,name)
        if record.get('active_sha256'):
            if not active.exists() or digest(active)!=record['active_sha256']:raise ValueError('Preserving an edited catalog; restore/review it before merging: '+name)
        elif active.exists():raise ValueError('A new catalog occupies a disabled original path: '+name)
        result[name]=dict(path=backup,original_path=active,existing=record)
    for file in extras.rglob('*'):
        if file.is_file() and file.suffix.casefold()=='.ssc' and not file.is_relative_to(extras/'patches'):
            name=file.relative_to(extras).as_posix()
            if name not in result:result[name]=dict(path=file,original_path=file,existing=None)
    return result


def candidates(extras,state):
    base,aliases=baseline_catalog(extras);sources=source_catalogs(extras,state);rows={}
    for name,source in sources.items():
        text,encoding=read_text(source['path']);source.update(text=text,encoding=encoding,objects=objects(text))
        for row in source['objects']:
            identity=next((aliases[(row['parent']+'/'+n).casefold()] for n in row['names'] if (row['parent']+'/'+n).casefold() in aliases),None)
            if identity and phases(row):rows.setdefault(identity,[]).append(dict(row,source=name))
    return base,sources,rows


def rewrite_dependencies(text,source,extras,staging,dependencies):
    items=tokens(text);changes=[]
    for i,item in enumerate(items[:-1]):
        if item.quoted or item.value not in ('Source','Kernels'):continue
        values=[items[i+1]]
        if item.value=='Kernels':
            if items[i+1].value!='[':raise ValueError('Unsupported SPICE kernel list in '+source)
            stop=closing(items,i+1);values=[t for t in items[i+2:stop] if t.quoted]
        for value in values:
            if not value.quoted:raise ValueError('Expected quoted trajectory filename in '+source)
            resource=value.value.replace('\\','/')
            if Path(resource).is_absolute() or re.match(r'^[A-Za-z]:',resource):raise ValueError('External absolute resource path in '+source)
            origin=extras/source
            options=[origin.parent/'data'/resource,origin.parent/resource]
            path=next((p.resolve() for p in options if p.is_file() and p.resolve().is_relative_to(extras)),None)
            if path is None:raise ValueError('Referenced data file missing or outside extras: '+source+' → '+resource)
            checksum=digest(path);filename=checksum[:16]+'_'+re.sub(r'[^\w.()-]+','_',path.name)
            target=staging/'data'/filename;target.parent.mkdir(parents=True,exist_ok=True)
            if not target.exists():shutil.copy2(path,target)
            dependencies[filename]=dict(source=path.relative_to(extras).as_posix(),sha256=checksum,bytes=path.stat().st_size)
            changes.append((value.start,value.end,quote(filename)))
    for start,end,replacement in sorted(set(changes),reverse=True):text=text[:start]+replacement+text[end:]
    return text


def merged_catalog(identity,baseline,rows,sources,extras,staging):
    default=baseline['baseline']['props'];default_sig=signature(default);values=[];boundaries={-math.inf,math.inf}
    for row in rows:
        for part in phases(row):
            if signature(part['props'])==default_sig:continue
            if any(k in part['props'] for k in ('ScriptedOrbit','ScriptedRotation')):
                raise ValueError('Scripted orbit/rotation needs manual dependency review: '+row['source'])
            anchor=orbit_anchor(part['props'])
            # A timeless alternate ellipse is not an encounter-fitted window.
            if not math.isfinite(part['start']) or not math.isfinite(part['end']) or anchor is not None and not part['start']<=anchor<=part['end']:anchor=None
            part.update(source=row['source'],line=row['line'],anchor=anchor,
                modified=(sources[row['source']]['existing'] or {}).get('source_mtime',sources[row['source']]['path'].stat().st_mtime))
            part['id']=len(values);values.append(part);boundaries.update((part['start'],part['end']))
    # If two fitted conics overlap, switch midway between their actual epochs.
    # Both flyby epochs then keep their own exact-state orbit.
    for i,a in enumerate(values):
        for b in values[i+1:]:
            if a['anchor'] is not None and b['anchor'] is not None:
                middle=(a['anchor']+b['anchor'])/2
                if max(a['start'],b['start'])<middle<min(a['end'],b['end']):boundaries.add(middle)
    edges=sorted(boundaries);segments=[];dependencies={}
    for start,end in zip(edges,edges[1:]):
        middle=(start+end)/2 if math.isfinite(start+end) else (end-1 if math.isfinite(end) else start+1 if math.isfinite(start) else 2451545.)
        available=[v for v in values if v['start']<=middle<v['end']]
        # Epoch-fitted encounters have priority; sampled overlaps use the newest
        # catalog. Every choice is recorded, never treated as a blended orbit.
        selected=min(available,key=lambda v:(0 if v['anchor'] is not None else 1,abs(middle-v['anchor']) if v['anchor'] is not None else 0,-v['modified'],v['source'])) if available else None
        chosen=selected['id'] if selected else None
        if segments and segments[-1]['id']==chosen:segments[-1]['end']=end;continue
        segments.append(dict(start=start,end=end,id=chosen,selected=selected))
    body=baseline['names'][0];parent=baseline['parent'];parts=[];history=[]
    for part in segments:
        selected=part['selected'];props=selected['props'] if selected else default
        phase=render(props)
        if selected:phase=rewrite_dependencies(phase,selected['source'],extras,staging,dependencies)
        ending=f'Ending {part["end"]:.12f}\n' if math.isfinite(part['end']) else ''
        label=selected['source'] if selected else 'Celestia core orbit'
        parts.append(f' # {readable(part["start"])} → {readable(part["end"])}\n # {label}\n {{ {ending}{phase}\n }}')
        history.append(dict(start_jd_tdb=part['start'] if math.isfinite(part['start']) else None,end_jd_tdb=part['end'] if math.isfinite(part['end']) else None,
            start_tdb=readable(part['start']),end_tdb=readable(part['end']),source=label,
            fit_epoch_jd_tdb=selected['anchor'] if selected else None))
    filename=re.sub(r'[^\w.-]+','_',parent+'_'+body)+'.ssc'
    text='# Local consolidated orbit patches; generated by consolidate_celestia_patches.py\n'+f'Modify {quote(body)} {quote(parent)}\n{{\n Timeline [\n'+'\n'.join(parts)+'\n ]\n}\n'
    (staging/filename).write_text(text,encoding='utf-8')
    return dict(body=body,parent=parent,catalog=filename,catalog_sha256=digest(staging/filename),sources=sorted({r['source'] for r in rows}),active_windows=len(values),timeline=history,dependencies=dependencies)


def stripped_catalog(source,managed,aliases):
    """Retain spacecraft and non-orbital appearance properties in mixed files."""
    text=source['text'];edits=[]
    for row in source['objects']:
        identity=next((aliases.get((row['parent']+'/'+n).casefold()) for n in row['names'] if aliases.get((row['parent']+'/'+n).casefold()) in managed),None)
        if identity is None or not phases(row):continue
        remaining={k:v for k,v in row['props'].items() if k not in ORBIT_ONLY}
        # Rotation is controlled by the merged Timeline, and must not replace it.
        remaining={k:v for k,v in remaining.items() if k not in PHASE_KEYS}
        replacement=f'Modify {quote(row["names"][0])} {quote(row["parent"])}\n{{\n{render(remaining)}\n}}' if remaining else ''
        edits.append((row['start'],row['end'],replacement))
    for start,end,replacement in sorted(edits,reverse=True):text=text[:start]+replacement+text[end:]
    return text if objects(text) else ''


def atomic_write(path,data):
    temporary=path.with_name(path.name+'.pending')
    try:temporary.write_bytes(data);os.replace(temporary,path)
    finally:temporary.unlink(missing_ok=True)


def consolidate(extras,requested,apply=False):
    extras=Path(extras).resolve();state=load_state(extras);base,sources,rows=candidates(extras,state)
    selected=set()
    for name in requested:
        matches=[k for k,b in base.items() if k in rows and (name.casefold()==k or name.casefold() in {n.casefold() for n in b['names']})]
        if len(matches)!=1:raise ValueError('Choose an unambiguous catalog body (or its full Sol/... path): '+name)
        selected.add(matches[0])
    if not selected:raise ValueError('Select at least one body with --body')
    managed=set(state['bodies'])|selected
    aliases={(b['parent']+'/'+n).casefold():k for k,b in base.items() for n in b['names']}
    with tempfile.TemporaryDirectory(prefix='celestia-patch-merge-') as temp:
        staging=Path(temp);new_bodies={}
        for identity in sorted(selected):
            new_bodies[identity]=merged_catalog(identity,base[identity],rows[identity],sources,extras,staging)
        touched={name for identity in selected for name in new_bodies[identity]['sources']}
        replacements={name:stripped_catalog(sources[name],managed,aliases) for name in touched}
        plan=dict(bodies=new_bodies,source_files=sorted(touched),apply=apply,
            policy='Closest fitted encounter epoch; otherwise newest sampled catalog. Core orbit outside patches. Original data copied, never moved.')
        if not apply:return plan
        # Check all conflicts and prepare every output before disabling a source.
        central=extras/'patches'
        for identity,body in new_bodies.items():
            destination=central/body['catalog'];previous=state['bodies'].get(identity)
            if destination.exists() and (not previous or previous.get('catalog_sha256')!=digest(destination)):
                raise ValueError('Preserving an edited or unmanaged central catalog: '+str(destination))
        for file in (staging/'data').glob('*') if (staging/'data').exists() else []:
            destination=central/'data'/file.name
            if destination.exists() and digest(destination)!=digest(file):raise ValueError('Preserving a conflicting central data file: '+str(destination))
        backups={}
        for name in touched:
            source=sources[name]
            if not source['existing']:
                original=source['original_path'];checksum=digest(original);backup=original.with_name(original.name+'.off')
                if backup.exists() and digest(backup)!=checksum:backup=original.with_name(original.name+'.'+checksum[:16]+'.off')
                if backup.exists() and digest(backup)!=checksum:raise ValueError('Backup collision; preserving existing files: '+str(backup))
                backups[name]=backup
        central.mkdir(exist_ok=True);changes=[]
        def write(path,data):
            changes.append((path,path.read_bytes() if path.exists() else None));path.parent.mkdir(parents=True,exist_ok=True);atomic_write(path,data)
        try:
            for file in staging.rglob('*'):
                if file.is_file():write(central/file.relative_to(staging),file.read_bytes())
            for name in sorted(touched):
                source=sources[name];original=source['original_path'];previous=source['existing']
                if previous:record=dict(previous)
                else:
                    backup=backups[name]
                    # Backups are copied before original removal so rollback is
                    # straightforward even if a later write is denied.
                    if not backup.exists():write(backup,original.read_bytes())
                    record=dict(backup=backup.relative_to(extras).as_posix(),original_sha256=digest(backup),source_mtime=original.stat().st_mtime)
                changes.append((original,original.read_bytes() if original.exists() else None))
                if replacements[name]:
                    atomic_write(original,('# Orbital patches consolidated into extras/patches; spacecraft/appearance retained.\n'+replacements[name]).encode('utf-8'))
                    record['active_sha256']=digest(original)
                else:original.unlink(missing_ok=True);record['active_sha256']=None
                state['sources'][name]=record
            state['bodies'].update(new_bodies);state['updated_utc']=datetime.now(timezone.utc).isoformat()
            write(central/STATE_FILE,json.dumps(state,indent=2,ensure_ascii=False,allow_nan=False).encode('utf-8'))
        except Exception:
            for path,old in reversed(changes):
                if old is None:path.unlink(missing_ok=True)
                else:atomic_write(path,old)
            raise
        return plan


def package_addon(extras,addon,output):
    extras=Path(extras).resolve();folder=safe_relative(extras,addon)
    if not folder.is_dir() or folder==extras or folder==extras/'patches':raise ValueError('Select one original addon folder, not extras or the shared patches folder')
    output=Path(output).resolve()
    if output.is_relative_to(extras):raise ValueError('Save the shareable ZIP outside Celestia extras')
    if output.exists():raise ValueError('ZIP already exists; choose a new output filename')
    state=load_state(extras);replacement={}
    for name,record in state['sources'].items():
        original=safe_relative(extras,name)
        if original.is_relative_to(folder):
            backup=safe_relative(extras,record['backup'])
            if not backup.exists() or digest(backup)!=record['original_sha256']:raise ValueError('Original patch backup changed: '+record['backup'])
            replacement[original]=backup
    files={p:p for p in folder.rglob('*') if p.is_file() and not p.name.casefold().endswith(('.off','.pending'))}
    if any(not p.resolve().is_relative_to(extras) for p in files):raise ValueError('An addon link points outside extras; review it before packaging')
    files.update(replacement);output.parent.mkdir(parents=True,exist_ok=True)
    temporary=output.with_name(output.name+'.pending')
    try:
        with zipfile.ZipFile(temporary,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
            for logical,source in sorted(files.items()):archive.write(source,Path(folder.name)/logical.relative_to(folder))
        os.replace(temporary,output)
    finally:temporary.unlink(missing_ok=True)
    return dict(zip=str(output),restored_catalogs=len(replacement),files=len(files),local_installation_changed=False)


def restore(extras):
    extras=Path(extras).resolve();state=load_state(extras)
    # Validates backups and rejects edits to generated mixed catalogs first.
    source_catalogs(extras,state)
    for body in state['bodies'].values():
        catalog=safe_relative(extras/'patches',body['catalog'])
        if catalog.exists() and digest(catalog)!=body.get('catalog_sha256'):raise ValueError('Preserving an edited central catalog: '+str(catalog))
    changes=[]
    def write(path,data):
        changes.append((path,path.read_bytes() if path.exists() else None));atomic_write(path,data)
    try:
        for body in state['bodies'].values():
            catalog=safe_relative(extras/'patches',body['catalog'])
            if catalog.exists():
                saved=catalog.with_name(catalog.name+'.off')
                if saved.exists() and digest(saved)!=digest(catalog):saved=catalog.with_name(catalog.name+'.'+digest(catalog)[:16]+'.off')
                if not saved.exists():write(saved,catalog.read_bytes())
                changes.append((catalog,catalog.read_bytes()));catalog.unlink()
        for name,record in state['sources'].items():
            original=safe_relative(extras,name);backup=safe_relative(extras,record['backup'])
            write(original,backup.read_bytes())
        write(extras/'patches'/STATE_FILE,json.dumps(dict(schema_version=1,sources={},bodies={},restored_utc=datetime.now(timezone.utc).isoformat()),indent=2).encode())
    except Exception:
        for path,old in reversed(changes):
            if old is None:path.unlink(missing_ok=True)
            else:atomic_write(path,old)
        raise
    return dict(restored_catalogs=len(state['sources']),note='Original addons restored; central catalogs disabled. Data copies and .off backups retained.')


def interactive(extras):
    print('Celestia local patch manager\nOriginal exported ZIPs and trajectory data stay untouched.')
    while True:
        print('\n1 Preview consolidation\n2 Consolidate patches (changes local SSC files)\n3 Make a shareable addon ZIP\n4 Restore original SSC files\n5 List patched bodies\n0 Exit')
        try:
            choice=input('Choose: ').strip()
            if choice=='0':return
            if choice in ('1','2'):
                names=[v.strip() for v in input('Body names, separated by commas (e.g. Ganymede, Callisto): ').split(',') if v.strip()]
                result=consolidate(extras,names,choice=='2')
                for body in result['bodies'].values():print(f"{body['body']}: {len(body['sources'])} source catalogs → {body['catalog']}; {body['active_windows']} patch windows")
                if choice=='1':print('Preview only. Nothing in Celestia was changed.')
                else:print('Consolidated. Restart Celestia. Use option 3 to share an individual addon.')
            elif choice=='3':
                addon=input('Original addon folder name (e.g. Tianwen4): ').strip()
                default=Path.home()/'Downloads'/(Path(addon).name+'-share-'+datetime.now().strftime('%Y%m%d-%H%M%S')+'.zip')
                output=Path(input(f'ZIP filename [Enter for {default}]: ').strip() or default)
                print(json.dumps(package_addon(extras,addon,output),indent=2))
            elif choice=='4':print(json.dumps(restore(extras),indent=2));print('Restart Celestia.')
            elif choice=='5':
                base,_,rows=candidates(extras,load_state(extras))
                for identity in sorted(rows):print(base[identity]['parent']+'/'+base[identity]['names'][0], '·',len(rows[identity]),'orbital definitions')
        except (EOFError,KeyboardInterrupt):return
        except (OSError,ValueError,KeyError) as error:print('Could not complete: '+str(error))


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--extras',type=Path,default=Path('C:/Program Files/Celestia/extras'))
    p.add_argument('--body',action='append',default=[]);p.add_argument('--apply',action='store_true')
    p.add_argument('--list',action='store_true');p.add_argument('--restore',action='store_true')
    p.add_argument('--interactive',action='store_true')
    p.add_argument('--package-addon');p.add_argument('--zip',type=Path)
    a=p.parse_args(argv)
    if not a.extras.is_dir():p.error('Celestia extras directory not found')
    if a.interactive:return interactive(a.extras.resolve())
    try:
        if a.package_addon:
            if not a.zip:p.error('Use --zip to choose the shareable ZIP destination')
            result=package_addon(a.extras,a.package_addon,a.zip)
        elif a.restore:result=restore(a.extras)
        elif a.list or not a.body:
            base,_,rows=candidates(a.extras.resolve(),load_state(a.extras.resolve()))
            for identity in sorted(rows):print(base[identity]['parent']+'/'+base[identity]['names'][0], '·',len(rows[identity]),'orbital definitions')
            return
        else:result=consolidate(a.extras,a.body,a.apply)
        print(json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False))
        if a.apply or a.restore:print('Restart Celestia to load the new catalogs.')
    except (OSError,ValueError,KeyError) as error:p.exit(1,'Could not complete: '+str(error)+'\n')


if __name__=='__main__':main()
