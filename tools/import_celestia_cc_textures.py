"""Copy explicitly licensed, commercially reusable Celestia preview textures."""
from pathlib import Path
import hashlib,json,re,shutil

source=Path(r'C:\Program Files\Celestia\textures\lores')
output=Path(__file__).resolve().parents[1]/'gui_assets/body_textures'
output.mkdir(parents=True,exist_ok=True)
allowed={'CC0-1.0','CC-BY-3.0','CC-BY-4.0','CC-BY-SA-3.0','CC-BY-SA-4.0'}
names=['Phobos','Deimos','Io','Europa','Ganymede','Callisto','Titan','Enceladus','Rhea','Dione','Tethys','Iapetus','Mimas','Ariel','Umbriel','Titania','Oberon','Miranda','Triton','Pluto','Charon']
records={};skipped=[];credits=['Celestia body texture credits\n','Files copied unmodified from the installed Celestia low-resolution texture set.','Each image retains its individual license and attribution. Texture licenses are separate from the application code license.','Upstream: https://github.com/CelestiaProject/CelestiaContent\n']
# Retain separately verified Wikimedia downloads on subsequent Celestia imports.
existing=json.loads((output/'manifest.json').read_text(encoding='utf-8')) if (output/'manifest.json').is_file() else {}
for name,row in existing.get('textures',{}).items():
    if not row.get('source','').startswith('https://commons.wikimedia.org/wiki/File:'):continue
    file=output/Path(row['url']).name
    if row['license'] not in allowed|{'LicenseRef-Public-Domain'}:raise ValueError('Unsupported supplemental map license')
    if hashlib.sha256(file.read_bytes()).hexdigest()!=row['sha256']:raise ValueError('Supplemental texture checksum changed')
    records[name]=row;credits.extend([name+' · '+file.name,row['attribution'],''])
for name in names:
    if name in records:continue
    found=None
    for ext in ('png','jpg'):
        file=source/(name.lower()+'.'+ext);license_file=file.with_name(file.name+'.license')
        if not file.exists() or not license_file.exists():continue
        license_text=license_file.read_text(encoding='utf-8')
        match=re.search(r'SPDX-License-Identifier:\s*([^\r\n]+)',license_text)
        if match and match.group(1).strip() in allowed:found=(file,license_file,license_text,match.group(1).strip());break
    if found is None:skipped.append(name);continue
    file,license_file,license_text,license_id=found
    shutil.copy2(file,output/file.name);shutil.copy2(license_file,output/license_file.name)
    records[name]=dict(url='/gui_assets/body_textures/'+file.name,license=license_id,attribution=license_text,sha256=hashlib.sha256(file.read_bytes()).hexdigest(),source=str(file))
    credits.extend([name+' · '+file.name,license_text.strip(),'License: https://creativecommons.org/'+('publicdomain/zero/1.0/' if license_id=='CC0-1.0' else 'licenses/'+license_id.removeprefix('CC-').lower().replace('-3.0','/3.0').replace('-4.0','/4.0')+'/'),''])
(output/'manifest.json').write_text(json.dumps(dict(textures=records,skipped=skipped),indent=2),encoding='utf-8')
(output/'CREDITS.txt').write_text('\n'.join(credits),encoding='utf-8')
(output/'texture_manifest.js').write_text('window.RoLaMGASBodyTextures='+json.dumps({name:row['url'] for name,row in records.items()})+';\n',encoding='utf-8')
print(json.dumps(dict(copied=list(records),excluded_without_compatible_explicit_license=skipped,texture_bytes=sum((output/Path(row['url']).name).stat().st_size for row in records.values())),indent=2))
