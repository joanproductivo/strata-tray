import atexit, os, shutil, tempfile

DATA = tempfile.mkdtemp(prefix="strata-tray-test-")       # never the app's own data folder
atexit.register(shutil.rmtree, DATA, True)
os.environ.setdefault("STRATA_TRAY_DATA", DATA)

import sys, time, types, unittest
from unittest import mock

import engine
import settings as S
import system
from i18n import T


class Item:
    def __init__(self, text, action=None, default=False, enabled=True, **_):
        self.text, self.action, self.default, self.enabled = text, action, default, enabled


class Menu:
    SEPARATOR = None

    def __init__(self, *items):
        self.items = [i for i in items if i]


class Tray(unittest.TestCase):
    """The tray's logic with a fake icon and a fake engine."""

    def setUp(self):
        self.notes, self.starts = [], []
        icon = types.SimpleNamespace(notify=lambda text, title: self.notes.append(text), menu=None)
        fakes = {"pystray": types.SimpleNamespace(Icon=lambda *a: icon, MenuItem=Item, Menu=Menu),
                 "icon": types.SimpleNamespace(draw=lambda state: state)}
        self.stopped = []
        for p in (mock.patch.dict(sys.modules, fakes), mock.patch("tkinter.Tk"),
                  mock.patch.object(system, "has_shortcut", lambda f: False),
                  mock.patch.object(S, "needs_setup", lambda s: False),
                  mock.patch.object(engine, "gpu_others", lambda: []),
                  mock.patch.object(engine, "stop", lambda s: self.stopped),
                  mock.patch.object(engine, "start", self.start)):
            p.start()
            self.addCleanup(p.stop)
        S.save(dict(S.DEFAULTS, profiles=["a", "b"], active="a"))
        import app
        self.app = app.App()
        self.load_s = 0.3

    def start(self, s, say):
        self.starts.append(s["active"])
        return (False, "cancelled") if engine.CANCEL.wait(self.load_s) else (True, "ready")

    def click(self):
        """What pystray does on a click on the icon: the default item, enabled or not."""
        for item in self.app.tray.menu.items:
            if item.default:
                return item.action()

    def wait(self, state):
        end = time.time() + 5
        while (self.app.state != state or self.app._job.locked()) and time.time() < end:
            time.sleep(0.01)
        self.assertEqual(self.app.state, state)

    def test_clicks_while_loading_do_not_start_twice(self):
        self.click()
        self.app.job(self.app.do_start)
        time.sleep(0.1)
        self.click()
        self.wait("serving")
        self.click()
        time.sleep(0.1)
        self.assertEqual(self.starts, ["a"])

    def test_stop_ends_a_load(self):
        self.load_s = 5
        self.click()
        time.sleep(0.1)
        self.app.do_stop()
        self.assertEqual((self.app.state, self.notes), ("stopped", [T("stopped_note")]))

    def test_stop_ends_the_wait_for_the_address(self):
        self.app.s = dict(self.app.s, listen="192.0.2.1")                 # an address this PC never has
        with mock.patch.object(engine, "probe", lambda *a: ("closed", None)):
            self.app.job(self.app.autostart)
            time.sleep(0.2)
            t0 = time.time()
            self.app.do_stop()
        self.assertLess(time.time() - t0, 2)
        self.assertEqual((self.app.state, self.starts), ("stopped", []))

    def test_an_exception_does_not_leave_it_loading(self):
        with mock.patch.object(engine, "switch_profile", side_effect=RuntimeError("boom")), \
                mock.patch.object(engine, "probe", lambda *a: ("strata", {})):
            self.app.choose("b")()
            self.wait("failed")
        self.assertIn("boom", self.app.detail)

    def test_stop_says_who_keeps_the_port(self):
        self.stopped = [(7, r'"C:\node\node.exe" x')]
        self.app.do_stop()
        self.assertIn("node.exe", self.notes[-1])

    def test_setup_closes_the_old_proxy(self):
        old = dict(S.load(), listen="0.0.0.0", proxy=True)
        with mock.patch.object(system, "close_proxies") as close:
            self.app.after_setup(dict(S.load()), False)
            close.assert_not_called()
            self.app.after_setup(old, False)
            close.assert_called_once_with()
