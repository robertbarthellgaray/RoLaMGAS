"""Package downloaded USGS maps without changing pixels or old manifest entries.

Source files reside in .build/texture_sources; this tool makes no requests.
"""
from pathlib import Path
import hashlib,json,shutil

ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/'.build/texture_sources'
ASSETS=ROOT/'gui_assets'
MAPS={
 'Europa':dict(page='https://astrogeology.usgs.gov/search/map/europa_voyager_galileo_ssi_global_mosaic_500m',
   download='https://astrogeology.usgs.gov/ckan/dataset/4080036f-afc5-422e-abe9-1c0c8e4f98ea/resource/3647e7b3-425e-4dcf-951b-cc4a22fb0129/download/europa_voyager_galileossi_global_mosaic_500m_1024.jpg',
   credit='NASA/JPL/USGS; Archinal, Colvin, Davies, Gitlin, Kirk and Weller. Voyager/Galileo SSI global mosaic, USGS Astrogeology.'),
 'Callisto':dict(page='https://astrogeology.usgs.gov/search/map/callisto_galileo_voyager_global_mosaic_1km',
   download='https://astrogeology.usgs.gov/ckan/dataset/a80abd68-7ed9-440e-829a-76376779164f/resource/ac628525-cb1c-4742-928b-5a0a60f372cd/download/callisto_voyager_galileossi_global_mosaic_1024.jpg',
   credit='NASA/JPL/USGS; USGS Astrogeology Science Center. Voyager/Galileo SSI global mosaic.')}

def main():
    folder=ASSETS/'body_textures';manifest=json.loads((folder/'manifest.json').read_text(encoding='utf8'))
    for name,source in MAPS.items():
        file=name.lower()+'.jpg';shutil.copy2(SOURCE/(name.lower()+'_map.jpg'),folder/file)
        license_text=(f'SPDX-FileCopyrightText: {source["credit"]}\nSPDX-License-Identifier: LicenseRef-Public-Domain\n'
            f'Source: {source["page"]}\nDownload: {source["download"]}\n'
            'USGS-produced image/data, public domain; copied unchanged from the 1024 x 512 global preview.\n'
            'Unmapped polar areas remain unmapped. No fictional details added.\n'
            'https://www.usgs.gov/information-policies-and-instructions/copyrights-and-credits\n')
        (folder/(file+'.license')).write_text(license_text,encoding='utf8')
        manifest['textures'][name]=dict(url='/gui_assets/body_textures/'+file,license='LicenseRef-Public-Domain',
            attribution=license_text,sha256=hashlib.sha256((folder/file).read_bytes()).hexdigest(),source=source['page'],download=source['download'])
    manifest['skipped']=[x for x in manifest.get('skipped',[]) if x not in MAPS]
    (folder/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
    (folder/'texture_manifest.js').write_text('window.RoLaMGASBodyTextures='+json.dumps({k:v['url'] for k,v in manifest['textures'].items()})+';\n',encoding='utf8')
    credits=['RoLaMGAS planet and moon texture credits and licenses','',
        'Texture licenses are separate from the GPL application license. No agency endorsement is implied.','',
        (ASSETS/'planet_textures/ATTRIBUTION.txt').read_text(encoding='utf8'),'','Moon and small-world maps','']
    for name,row in manifest['textures'].items():
        license_id=row['license']
        license_url=('https://creativecommons.org/licenses/'+license_id[3:].lower().replace('-3.0','/3.0').replace('-4.0','/4.0')+'/' if license_id.startswith('CC-BY') else
            'https://creativecommons.org/publicdomain/zero/1.0/' if license_id=='CC0-1.0' else
            'https://www.usgs.gov/information-policies-and-instructions/copyrights-and-credits')
        credits.extend([name+' - '+Path(row['url']).name,row['attribution'].strip(),'Source: '+row['source'],'License: '+license_url,''])
    credits.extend(['Rotation data','NASA/JPL NAIF pck00011.tpc (2022-12-27), mean IAU orientation constants.',
        'https://naif.jpl.nasa.gov/pub/naif/generic_kernels/pck/pck00011.tpc',
        'Mean spin follows simulation time, including signed retrograde rates. Periodic terms, libration, clouds and differential rotation are omitted.',
        'Preview orientation is illustrative; it is not a surface-navigation or landing-longitude model.'])
    (ASSETS/'TEXTURE_CREDITS.txt').write_text('\n'.join(credits)+'\n',encoding='utf8')
    print(json.dumps(dict(textures=len(manifest['textures']))))

if __name__=='__main__':main()
