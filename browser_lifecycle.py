"""Local browser-tab leases: reload-safe, last-tab-close shutdown."""
import re
import threading
import time


class BrowserTabs:
    def __init__(self, grace_seconds=8., visible_timeout_seconds=180., clock=time.monotonic):
        self.grace = grace_seconds
        self.timeout = visible_timeout_seconds
        self.clock = clock
        self.lock = threading.Lock()
        self.tabs = {}
        self.seen = False
        self.empty_since = None

    def update(self, tab, event='alive', visible=True):
        if not isinstance(tab, str) or not re.fullmatch(r'[a-f0-9]{32}', tab):
            raise ValueError('Invalid browser tab identity')
        if event not in ('alive', 'close') or not isinstance(visible, bool):
            raise ValueError('Invalid browser tab event')
        with self.lock:
            now = self.clock()
            if event == 'close':
                self.tabs.pop(tab, None)
                if self.seen and not self.tabs and self.empty_since is None:
                    self.empty_since = now
            else:
                if tab not in self.tabs and len(self.tabs) >= 128:
                    raise ValueError('Too many browser tabs for this app session')
                self.tabs[tab] = dict(seen=now, visible=visible)
                self.seen = True
                self.empty_since = None
            return dict(registered=True, tabs=len(self.tabs), close_grace_seconds=self.grace)

    def should_close(self):
        with self.lock:
            now = self.clock()
            # Sleeping/background tabs can have timers suspended by the browser.
            # They remain registered until their explicit pagehide close signal.
            for tab in list(self.tabs):
                item = self.tabs[tab]
                if item['visible'] and now-item['seen'] > self.timeout:
                    del self.tabs[tab]
            if self.tabs or not self.seen:
                return False
            if self.empty_since is None:
                self.empty_since = now
            return now-self.empty_since >= self.grace
