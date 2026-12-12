"""Strata Tray: start, stop and switch Strata models from the Windows notification area.

Run without a console:  pythonw app.py      Shortcuts:  python app.py --shortcuts install [--desktop] | remove
"""
import os, sys, threading, time, tkinter as tk
from tkinter import messagebox

import engine
import settings as S
import system
from i18n import T

_MUTEX = None
CRASH_AGAIN_S = 1800        # a server that ends on its own twice within this time is not started again


class App:
    def __init__(self):
        import pystray, icon
        self.pystray, self.icon_mod = pystray, icon
        self.s = S.load()
        self.state, self.detail = "stopped", ""
        self.root = tk.Tk()
        self.root.withdraw()
        self.at_login = system.has_shortcut("Startup")
        self.tray = pystray.Icon("strata-tray", icon.draw("stopped"), system.NAME)
        self.tray.menu = self.menu()
        self._ka_stop = None
        self._job = threading.Lock()            # held while a start, stop or switch of this tray runs
        self.status_win = None
        self.build = S.build()
        self.old_proxy = None                   # whether the proxy has to be replaced; None = not looked yet
        self.crashes, self.crash_at = set(engine.crashes()), 0
        self.failure = engine.load_failure()

    # ----- state ------------------------------------------------------------------------------------------------
    def set(self, state, detail=""):
        self.state, self.detail = state, detail
        self.tray.icon = self.icon_mod.draw("loading" if state == "switching" else state)
        self.tray.title = (system.NAME + ": %s%s" % (T("state_" + state), (" - " + detail) if detail else ""))[:127]
        self.tray.menu = self.menu()

    def watch(self):
        """Background thread: keeps the state up to date."""
        last_proxy = quiet = 0
        while True:
            try:
                if self.state != "loading":
                    self.s = S.load()
                if self.old_proxy is None:
                    self.old_proxy = system.proxy_is_old(self.build)
                self.look_for_crash()
                self.look_for_failure()
                if time.time() - last_proxy > 15:
                    last_proxy = time.time()
                    if system.watch_proxy(self.s) == "relaunched":
                        self.note(T("proxy_relaunched", port=self.s["proxy_port"]))
                if self.state != "loading" and engine.SwitchLock.busy():
                    quiet = 0
                    self.set("switching", T("switch_by_app"))
                    time.sleep(3)
                    continue
                what, m = engine.probe(self.s, 4)
                live = (m or {}).get("live") or {}
                idle = what == "closed" or live.get("state") in ("idle", "unloaded")
                quiet = quiet + 1 if idle and not self._job.locked() else 0
                if self.old_proxy and quiet > 1:        # nobody is being served: the new code takes over
                    with engine.SwitchLock(0) as mine:
                        if mine:
                            self.replace_proxy()
                if self._job.locked():
                    pass                        # the job says its own state
                elif what == "strata" and live.get("state") == "unloaded":
                    if self.state == "serving" and S.read_config(S.resolve(self.s)[0]).get("idle_unload_s") == 0:
                        self.note(T("engine_gone"))     # it is never unloaded for being idle
                    self.set("idle", T("unloaded"))
                elif what == "strata":
                    tok = live.get("tok_s")
                    self.set("serving", self.serving_what() + ((", %.0f tok/s" % tok) if tok else "")
                             + ("" if m else T("other_key")))
                elif what == "other":
                    self.set("stopped", T("port_other", port=self.s["port"]))
                elif what == "closed" and self.state != "failed":
                    self.set("stopped")
            except Exception:
                pass
            time.sleep(5)

    def look_for_crash(self):
        """The server ended and nobody stopped it: says so, and starts it again unless it has just done the same. If
        a request came first, the proxy found it and is already loading it."""
        with engine.SwitchLock(0) as mine:
            found = engine.check_crash() if mine and not self._job.locked() else ""
        new = {found} - {""} | set(engine.crashes()) - self.crashes
        if not new:
            return
        self.crashes |= new
        again = time.time() - self.crash_at < CRASH_AGAIN_S
        self.crash_at, name = time.time(), os.path.basename(found or max(new))
        if found and again:
            self.set("failed", T("crashed_again", file=name))
            return self.note(self.detail)
        self.note(T("crashed", file=name))
        if found:
            self.job(self.do_start)

    def look_for_failure(self):
        """A request asked for a model and the proxy could not load it. The same reason is told once in a while."""
        failure = engine.load_failure()
        if failure == self.failure or self._job.locked():
            return
        (when, why), (before, same) = failure, self.failure
        self.failure = failure
        if engine.stopped_by_hand() or engine.port_open(self.s["listen"], self.s["port"]):
            return
        self.set("failed", T("switch_failed", why=why))
        if why != same or when - before > CRASH_AGAIN_S:
            self.note(self.detail)

    def replace_proxy(self):
        self.old_proxy = False
        system.close_proxies()
        if self.s.get("proxy"):
            system.launch_proxy()

    # ----- actions ----------------------------------------------------------------------------------------------
    def run(self, f):
        threading.Thread(target=f, daemon=True).start()

    def note(self, text):
        self.tray.notify(text[:255], system.NAME)          # the most that Windows takes

    def job(self, f):
        """Runs a start, restart or switch in the background. Only one at a time: while one runs, another click does
        nothing. Whatever happens, the menu does not stay in "loading"."""
        def work():
            if not self._job.acquire(blocking=False):
                return
            try:
                engine.CANCEL.clear()
                try:
                    ok, msg = f()
                except Exception as e:
                    ok, msg = False, repr(e)
                self.s = self._settings()
                if engine.CANCEL.is_set():
                    return                      # Stop was pressed: do_stop says how it ends
                if ok is None:                  # nothing was started: watch() knows the state
                    self.tray.menu = self.menu()
                    return
                self.set("serving" if ok else "failed", msg)
            finally:
                self._job.release()
            if ok:
                return self.note(T("serving_at", url=system.client_url(self.s), msg=msg))
            others = engine.gpu_others()
            self.note(T("start_failed", msg=msg) + ("\n" + T("gpu_others", names=", ".join(others)) if others else ""))
        self.run(work)

    def _settings(self):
        try:
            return S.load()
        except OSError:
            return self.s

    def say(self, text):
        self.set("loading", text)

    def do_start(self):
        self.say(T("preparing"))
        engine.set_stopped(False)
        with engine.SwitchLock():               # a request can have asked the proxy for it in the meantime
            s = S.load()
            if engine.probe(s)[0] in ("strata", "silent"):
                return True, T("already_loaded")
            return engine.start(s, self.say)

    def do_restart(self):
        self.say(T("stopping"))
        with engine.SwitchLock():               # held until it serves: no request loads it half-way
            engine.stop(S.load())
            return (False, T("cancelled")) if engine.CANCEL.is_set() else self.do_start()

    def do_stop(self):
        engine.CANCEL.set()                     # a job that is running gives up...
        self.set("loading", T("stopping"))
        try:
            engine.set_stopped(True)            # ...also a load that a request asked the proxy for...
        except OSError:
            pass                                # (tried again below)
        if self.old_proxy:
            self.replace_proxy()                # ...which an old version does not know
        with self._job:                         # ...and no other begins until this ends
            try:
                with engine.SwitchLock():
                    busy = engine.stop(S.load())
                    engine.set_stopped(True)    # a Start pressed just before Stop may have taken it away
                names = ", ".join(engine.program_name(c) for _pid, c in busy)
                text = T("port_busy", port=self.s["port"], who=names) if busy else T("stopped_note")
                self.set("stopped")
            except Exception as e:
                text = T("stop_failed", msg=repr(e))
                self.set("failed", text)
        self.note(text)

    def serving_what(self, s=None):
        """"name, 128K": the model and its context."""
        s = s or self.s
        return "%s, %s" % (S.name_of(s, s.get("active") or "-"), S.context_label(S.resolve(s)[1]))

    def choose(self, key, value):
        """The click on a model (key "active") or on a context (key "context")."""
        now = S.resolve(self.s)[1] if key == "context" else self.s.get(key)
        return lambda *_: self.job(lambda: self.switch({key: value})) if value != now else None

    def switch(self, choice):
        idle = not engine.SwitchLock.busy() and engine.probe(S.load())[0] in ("closed", "other")
        new = dict(S.load(), **choice)
        if idle:                                # nothing serves and nothing is being loaded
            S.save(new)
            self.note(T("model_next_start", name=self.serving_what(new)))
            return None, ""
        self.say(T("switching_to", name=self.serving_what(new)))
        engine.set_stopped(False)
        return engine.switch(choice, self.say)

    def toggle_autostart(self, *_):
        s = S.load()
        s["autostart_engine"] = not s.get("autostart_engine")
        S.save(s)
        self.s = s
        self.tray.menu = self.menu()

    def toggle_login(self, *_):
        system.shortcut("Startup", not self.at_login)
        self.at_login = system.has_shortcut("Startup")
        self.tray.menu = self.menu()

    def autostart(self):
        """When the tray opens: start the model if asked to and nothing serves yet. Waits for the address (a VPN
        such as Tailscale comes up after the login)."""
        if engine.probe(self.s)[0] in ("strata", "silent"):
            return None, ""
        self.set("loading", T("waiting_network"))
        if not engine.wait_ip(self.s["listen"], 180):
            return False, T("no_address", ip=self.s["listen"])
        return self.do_start()

    def restart_keepalive(self):
        if self._ka_stop:
            self._ka_stop.set()
        self._ka_stop = threading.Event()
        if int(self.s.get("keepalive_min") or 0) > 0:
            threading.Thread(target=engine.keepalive, args=(self.s, self._ka_stop), daemon=True).start()

    def copy(self, text, what):
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.note(T("copied", what=what))

    def open_engine_log(self):
        log = S.read_config(S.resolve(self.s)[0]).get("log")
        if log and os.path.exists(log):
            os.startfile(log)
        else:
            self.note(T("no_log"))

    def open_window(self, which):
        import windows, wizard
        if which == "status":
            windows.status_window(self)
        elif which == "settings":
            windows.settings_window(self)
        else:
            wizard.run(self.root, self.after_setup)

    def after_setup(self, old, key_changed):
        """After Setup or Settings saved. `old`: the settings before."""
        self.s = S.load()
        if any(old.get(k) != self.s.get(k) for k in ("proxy", "proxy_port", "listen", "api_key_file")):
            system.close_proxies()              # the old address must not stay open; watch() starts the new one
        self.restart_keepalive()
        self.tray.menu = self.menu()
        if self.state in ("serving", "idle"):
            if key_changed:
                self.note(T("key_restart"))
            elif any(old.get(k) != self.s.get(k) for k in ("active", "context", "launch_dir")):
                self.note(T("model_restart", name=self.serving_what()))

    # ----- menu -------------------------------------------------------------------------------------------------
    def menu(self):
        I, M = self.pystray.MenuItem, self.pystray.Menu
        serving = self.state in ("serving", "idle")
        busy = self.state in ("loading", "switching")
        ready = not S.needs_setup(self.s)
        models = [I(S.name_of(self.s, m), self.choose("active", m), radio=True, enabled=not busy,
                    checked=(lambda x: lambda item: self.s.get("active") == x)(m)) for m in self.s.get("models") or []]
        now = S.resolve(self.s)[1]
        contexts = [I(S.context_label(c) + ("" if there else T("context_new")), self.choose("context", c), radio=True,
                      enabled=not busy, checked=(lambda x: lambda item: x == now)(c))
                    for c, there in S.contexts(self.s)]
        return M(
            # pystray runs the default item on a click on the icon even when it is disabled
            I(T("start"), lambda: self.job(self.do_start), enabled=ready and not serving and not busy,
              default=ready and not serving and not busy),
            I(T("stop"), lambda: self.run(self.do_stop), enabled=serving or busy),
            I(T("restart"), lambda: self.job(self.do_restart), enabled=serving and not busy),
            I(T("model"), M(*models) if models else M(I(T("no_models"), None, enabled=False))),
            I(T("context"), M(*contexts) if contexts else M(I(T("no_contexts"), None, enabled=False))),
            I(T("autostart_engine"), self.toggle_autostart, checked=lambda item: bool(self.s.get("autostart_engine"))),
            I(T("open_at_login"), self.toggle_login, checked=lambda item: self.at_login),
            M.SEPARATOR,
            I(T("status_menu"), lambda: self.root.after(0, lambda: self.open_window("status"))),
            I(T("settings_menu"), lambda: self.root.after(0, lambda: self.open_window("settings"))),
            I(T("setup_menu"), lambda: self.root.after(0, lambda: self.open_window("wizard")), enabled=not busy),
            M.SEPARATOR,
            I(T("copy_url"), lambda: self.copy(system.client_url(self.s), "URL")),
            I(T("copy_key"), lambda: self.copy(S.read_key(self.s), T("key"))),
            I(T("open_log"), self.open_engine_log),
            I(T("open_data"), lambda: os.startfile(S.DATA)),
            M.SEPARATOR,
            I(T("quit"), self.quit),
        )

    def quit(self):
        self.tray.stop()
        self.root.after(0, self.root.destroy)


def already_open():
    """One tray at a time: a named Windows mutex, released when the process ends."""
    global _MUTEX
    import ctypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = ctypes.c_void_p
    _MUTEX = k32.CreateMutexW(None, False, "Local\\StrataTray")
    return ctypes.get_last_error() == 183           # ERROR_ALREADY_EXISTS


def shortcuts(argv):
    on = argv[0] == "install"
    ok = system.shortcut("Programs", on)
    if "--desktop" in argv or not on:
        ok = system.shortcut("Desktop", on) and ok
    if not on:
        ok = system.shortcut("Startup", False) and ok
    print(T("shortcuts_done") if ok else T("shortcuts_failed"))
    return 0 if ok else 1


def main():
    if len(sys.argv) > 2 and sys.argv[1] == "--shortcuts" and sys.argv[2] in ("install", "remove"):
        return shortcuts(sys.argv[2:])
    os.makedirs(S.DATA, exist_ok=True)
    if already_open():
        r = tk.Tk()
        r.withdraw()
        messagebox.showinfo(system.NAME, T("already_open"))
        r.destroy()
        return 0
    try:
        engine.new_session()
    except OSError:
        pass                                    # in use by the proxy at this moment
    app = App()
    app.restart_keepalive()
    threading.Thread(target=app.watch, daemon=True).start()
    app.tray.run_detached()
    if S.needs_setup(app.s):
        app.root.after(300, lambda: app.open_window("wizard"))
    elif app.s.get("autostart_engine"):
        app.job(app.autostart)
    app.root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
