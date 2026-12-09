"""Actual HTTP serving of preview maps, manifests and license credits."""
import threading,unittest,urllib.request,urllib.error
from pathlib import Path
from gui import Handler,ThreadingHTTPServer,RESOURCE_ROOT

class TextureRoutes(unittest.TestCase):
    def test_texture_assets_are_served_and_traversal_is_rejected(self):
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        base=f'http://127.0.0.1:{server.server_port}'
        try:
            for relative,content in [('TEXTURE_CREDITS.txt','text/plain'),('body_rotation.json','application/json'),('body_textures/europa.jpg','image/jpeg'),('body_textures/callisto.jpg','image/jpeg'),('body_textures/ceres.jpg','image/jpeg'),('body_textures/pluto.jpg','image/jpeg'),('body_textures/charon.jpg','image/jpeg'),('body_textures/triton.jpg','image/jpeg'),('body_textures/texture_manifest.js','javascript'),('body_textures/CREDITS.txt','text/plain'),('planet_textures/2k_mars.jpg','image/jpeg'),('planet_textures/2k_earth_daymap.jpg','image/jpeg'),('planet_textures/zula_mars.jpg','image/jpeg'),('planet_textures/zula_jupiter.jpg','image/jpeg'),('planet_textures/zula_neptune.jpg','image/jpeg'),('planet_textures/zula_saturn.png','image/png'),('planet_textures/zula_uranus.png','image/png')]:
                with urllib.request.urlopen(base+'/gui_assets/'+relative,timeout=3) as reply:
                    self.assertIn(content,reply.headers['Content-Type'])
                    self.assertEqual(reply.read(),(RESOURCE_ROOT/'gui_assets'/relative).read_bytes())
            for relative in ('../fonts/Orbitron-Variable.ttf','%2e%2e%2fplanet_textures%2f2k_jupiter.jpg','../manifest.json'):
                with self.assertRaises(urllib.error.HTTPError):urllib.request.urlopen(base+'/gui_assets/body_textures/'+relative,timeout=3)
        finally:server.shutdown();server.server_close();thread.join(3)

if __name__=='__main__':unittest.main()
