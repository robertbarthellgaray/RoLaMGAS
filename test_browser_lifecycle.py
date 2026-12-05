import unittest
from browser_lifecycle import BrowserTabs


class BrowserTabTests(unittest.TestCase):
    def setUp(self):
        self.now=0.
        self.tabs=BrowserTabs(clock=lambda:self.now)

    def test_no_browser_attached_never_stops_cli_server(self):
        self.now=99999;self.assertFalse(self.tabs.should_close())

    def test_last_close_has_grace_and_then_stops(self):
        self.tabs.update('a'*32);self.tabs.update('a'*32,'close')
        self.now=7.9;self.assertFalse(self.tabs.should_close())
        self.now=8.;self.assertTrue(self.tabs.should_close())

    def test_refresh_or_another_tab_cancels_close(self):
        self.tabs.update('a'*32);self.tabs.update('a'*32,'close')
        self.now=4.;self.tabs.update('b'*32)
        self.now=10.;self.assertFalse(self.tabs.should_close())

    def test_one_of_two_tabs_can_close_without_quitting(self):
        self.tabs.update('a'*32);self.tabs.update('b'*32)
        self.tabs.update('a'*32,'close');self.now=100.
        self.assertFalse(self.tabs.should_close())

    def test_background_timer_suspension_does_not_stop_search(self):
        self.tabs.update('a'*32,visible=False);self.now=90000.
        self.assertFalse(self.tabs.should_close())
        self.tabs.update('a'*32,'close');self.now+=8.
        self.assertTrue(self.tabs.should_close())

    def test_visible_browser_crash_eventually_expires(self):
        self.tabs.update('a'*32);self.now=181.
        self.assertFalse(self.tabs.should_close());self.now=189.
        self.assertTrue(self.tabs.should_close())

    def test_bad_or_unknown_close_cannot_stop_never_opened_server(self):
        self.tabs.update('a'*32,'close');self.now=500.
        self.assertFalse(self.tabs.should_close())
        with self.assertRaises(ValueError):self.tabs.update('../bad')
        with self.assertRaises(ValueError):self.tabs.update('a'*32,event='quit')


class BrowserShutdownIntegrationTests(unittest.TestCase):
    def test_shutdown_requests_all_owned_worker_groups_once(self):
        import threading
        from unittest.mock import Mock
        from gui import App
        app=App.__new__(App);app.lock=threading.RLock();app._workers_closed=False
        app.close_moon_jobs=Mock();app.close_system_jobs=Mock();app.stop=Mock();app.cancel_electric=Mock();app.cancel_integration=Mock()
        app.active='search';app.process=Mock();app.process.poll.return_value=None
        ep=Mock();ep.poll.return_value=None;integration=Mock();integration.poll.return_value=None
        app.electric_processes={('electric','a'*12):ep};app.integrations={('cruise','b'*12):integration};app.moon_jobs={};app.system_jobs={}
        app.close_workers();app.close_workers()
        app.close_moon_jobs.assert_called_once();app.close_system_jobs.assert_called_once()
        app.stop.assert_called_once_with('search');app.cancel_electric.assert_called_once_with('electric','a'*12)
        app.cancel_integration.assert_called_once_with('cruise','b'*12)

    def test_beacon_requires_session_token_and_same_origin(self):
        import json,tempfile,threading,urllib.request,urllib.error
        from pathlib import Path
        from unittest.mock import patch
        from http.server import ThreadingHTTPServer
        import gui
        with tempfile.TemporaryDirectory() as folder,patch('gui.HERE',Path(folder)),patch('gui.ensure_data'):
            app=gui.App();server=ThreadingHTTPServer(('127.0.0.1',0),gui.Handler);server.app=app
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            origin='http://127.0.0.1:'+str(server.server_port)
            def send(token,source):
                raw=json.dumps(dict(tab='a'*32,event='alive',token=token,visible=True)).encode()
                request=urllib.request.Request(origin+'/api/browser-tab',data=raw,headers={'Content-Type':'application/json','Origin':source})
                try:
                    with urllib.request.urlopen(request,timeout=3) as response:return response.status,json.load(response)
                except urllib.error.HTTPError as error:return error.code,json.load(error)
            try:
                self.assertEqual(send('wrong',origin)[0],403)
                self.assertEqual(send(app.token,'https://example.org')[0],403)
                code,result=send(app.token,origin);self.assertEqual(code,200);self.assertEqual(result['tabs'],1)
            finally:server.shutdown();server.server_close();thread.join(timeout=2)
