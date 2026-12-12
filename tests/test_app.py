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
        d = tempfile.mkdtemp(dir=DATA)
        for name, ctx in (("a-128k", 131072), ("a-256k", 262144), ("b-128k", 131072)):
            S.write_json(os.path.join(d, name + ".json"), {"args": ["--max-ctx", str(ctx)], "model_name": "m",
                                                           "arch": "qwen4exp_q4_lite"})
        S.save(dict(S.DEFAULTS, launch_dir=d, models=["a", "b"], names={"a": "Mine"}, active="a", context=131072))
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
        with mock.patch.object(engine, "switch", side_effect=RuntimeError("boom")), \
                mock.patch.object(engine, "probe", lambda *a: ("strata", {})):
            self.app.choose("active", "b")()
            self.wait("failed")
        self.assertIn("boom", self.app.detail)

    def submenu(self, key):
        return next(i for i in self.app.tray.menu.items if i.text == T(key)).action.items

    def test_model_and_context_are_two_menus(self):
        self.assertEqual([i.text for i in self.submenu("model")], ["Mine", "b"])
        self.assertEqual([i.text for i in self.submenu("context")], ["64K" + T("context_new"), "128K", "256K"])
        with mock.patch.object(engine, "probe", lambda *a: ("closed", None)):
            for menu, n in (("context", 2), ("model", 1)):            # 256K, and then the other model
                self.submenu(menu)[n].action()
                time.sleep(0.2)
        s = S.load()
        self.assertEqual((s["active"], s["context"], self.starts), ("b", 262144, []))    # the context stays
        self.assertEqual(self.notes, [T("model_next_start", name=n) for n in ("Mine, 256K", "b, 256K")])

    def test_a_click_while_serving_switches(self):
        asked = []
        with mock.patch.object(engine, "switch", lambda choice, say: (asked.append(choice), (True, "ready"))[1]), \
                mock.patch.object(engine, "probe", lambda *a: ("strata", {})):
            self.submenu("context")[1].action()                        # the one it has: nothing
            self.submenu("context")[2].action()
            self.wait("serving")
        self.assertEqual(asked, [{"context": 262144}])

    def test_a_context_the_model_lacks(self):
        S.write_json(os.path.join(S.load()["launch_dir"], "h-64k.json"),
                     {"args": ["--ctx", "65536"], "model_name": "h", "arch": "hy4"})
        self.app.s = dict(S.load(), models=["h"], active="h")           # the choice is 128K, it only has 64K
        S.save(self.app.s)
        self.app.set("serving")
        with mock.patch.object(self.app, "job") as job:
            self.submenu("context")[0].action()                        # the one in use: it does not load it again
            job.assert_not_called()

    def test_a_choice_while_a_switch_loads_is_not_only_saved(self):
        with mock.patch.object(engine, "probe", lambda *a: ("closed", None)), \
                mock.patch.object(engine.SwitchLock, "busy", lambda: True), \
                mock.patch.object(engine, "switch", return_value=(True, "ready")) as switch:
            self.assertEqual(self.app.switch({"active": "b"}), (True, "ready"))
        switch.assert_called_once()

    def test_setup_with_another_model_says_to_restart(self):
        self.app.state = "serving"
        self.app.after_setup(dict(S.load(), active="b"), False)
        self.assertEqual(self.notes, [T("model_restart", name="Mine, 128K")])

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
