import atexit, os, shutil, tempfile

DATA = tempfile.mkdtemp(prefix="strata-tray-test-")       # never the app's own data folder
atexit.register(shutil.rmtree, DATA, True)
os.environ.setdefault("STRATA_TRAY_DATA", DATA)
os.environ["STRATA_COMPONENTS_DIR"] = DATA                 # nor the Strata installed on this PC

import http.server, json, socket, subprocess, sys, threading, time, unittest, warnings
from unittest import mock

import engine
import fixes
import settings as S


engine.SwitchLock.NAME = "Local\\StrataTrayTest"        # not the one of the app in use


def text(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def config(**extra):
    d = tempfile.mkdtemp(dir=DATA)
    p = os.path.join(d, "m-128k.json")
    c = {"args": ["--max-context", "131072"], "model_name": "qwen4-35b-a3b-x", "arch": "qwen4exp_q4_lite",
         "sampling": {"temperature": 1.0, "min_p": 0.05}, "ui_effort_base": {"effort": "high"}}
    c.update(extra)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(c, f)
    return p


class Engine(unittest.TestCase):
    def test_nothing_set_writes_nothing(self):
        p = config()
        before = text(p)
        self.assertEqual(engine.apply_config(dict(S.DEFAULTS), p), (False, ""))
        self.assertEqual(text(p), before)
        self.assertFalse(os.path.exists(p + ".strata-tray.bak"))
        self.assertEqual(engine.check_config(dict(S.DEFAULTS), p), [])

    def test_values_are_written_and_merged(self):
        p = config()
        s = dict(S.DEFAULTS, reasoning_budget=10000, top_k=20, loop_recovery=False, effort="off", idle_unload_s=0)
        changed, _ = engine.apply_config(s, p)
        self.assertTrue(changed)
        c = json.loads(text(p))
        self.assertEqual(c["reasoning_budget_tokens"], 10000)
        self.assertEqual(c["sampling"], {"temperature": 1.0, "min_p": 0.05, "top_k": 20})
        self.assertIs(c["reasoning_loop_recovery"], False)
        self.assertEqual((c["effort"], c["thinking"], c["ui_thinking_written"]), ("off", "off", "off"))
        self.assertEqual(c["ui_effort_base"], {"effort": "high"})          # setup's stamp is not touched
        self.assertEqual(c["idle_unload_s"], 0)
        self.assertTrue(os.path.exists(p + ".strata-tray.bak"))
        self.assertTrue(all(ok for *_, ok in engine.check_config(s, p)))
        self.assertEqual(engine.apply_config(s, p), (False, ""))           # second time: nothing to change

    def test_effort_only_for_qwen4(self):
        p = config(arch="ling_air")
        s = dict(S.DEFAULTS, effort="high")
        self.assertEqual(engine.apply_config(s, p), (False, ""))
        self.assertNotIn("effort", json.loads(text(p)))

    def test_bad_values_are_refused(self):
        p = config()
        before = text(p)
        changed, msg = engine.apply_config(dict(S.DEFAULTS, top_k=100), p)
        self.assertFalse(changed)
        self.assertIn("top_k", msg)
        self.assertEqual(text(p), before)

    def test_root_and_reach(self):
        d = tempfile.mkdtemp(dir=DATA)
        os.makedirs(os.path.join(d, "bin"))
        with open(os.path.join(d, "strata.py"), "w"):
            pass
        self.assertEqual(S.strata_root(os.path.join(d, "bin", "strata.cmd")), d)
        self.assertEqual(engine.reach("0.0.0.0"), "127.0.0.1")
        self.assertEqual(engine.reach("100.64.1.2"), "100.64.1.2")

    def test_strata_runs_its_python_without_cmd(self):
        d = tempfile.mkdtemp(dir=DATA, prefix="R&D 100% ^x ")
        os.makedirs(os.path.join(d, "bin"))
        os.makedirs(os.path.join(d, "python"))
        for f in ("strata.py", os.path.join("python", "python.exe")):
            open(os.path.join(d, f), "w").close()
        os.environ["PYTHONPATH"] = "elsewhere"
        try:
            cmd, env = engine.strata(os.path.join(d, "bin", "strata.cmd"), "serve", "--port", 8080)
        finally:
            del os.environ["PYTHONPATH"]
        self.assertEqual(cmd, [os.path.join(d, "python", "python.exe"), os.path.join(d, "strata.py"), "serve",
                               "--port", "8080"])
        self.assertNotIn("PYTHONPATH", env)
        self.assertEqual((env["PYTHONNOUSERSITE"], env["PYTHONUTF8"]), ("1", "1"))

    def test_created_identifies_a_process(self):
        me = engine.created(os.getpid())
        self.assertIsNotNone(me)
        self.assertEqual(engine.created(os.getpid()), me)
        p = subprocess.Popen([sys.executable, "-c", "pass"])
        p.wait()
        self.assertIsNone(engine.created(p.pid))

    def test_is_strata_needs_more_than_the_word(self):
        d = tempfile.mkdtemp(dir=DATA, prefix="Jos\u00e9 ")
        os.makedirs(os.path.join(d, "bin"))
        for f in ("strata.py", os.path.join("bin", "strata.cmd")):
            open(os.path.join(d, f), "w").close()
        cmd = os.path.join(d, "bin", "strata.cmd")
        for line, want in ((r'"C:\py\python.exe"  "E:\S t\strata.py" serve --config x', True),
                           (r'"C:\py\python.exe" "%s\serve\server.py"' % d, True),
                           (r'python.exe C:\me\my-strata-notes\web.py', False),
                           (r'"C:\py\python.exe" "C:\me\strata-tray\proxy.py"', False),
                           (r'python.exe E:\s\strata.py launch', False), ("", False)):
            self.assertIs(engine.is_strata(line, cmd), want, line)
            if d not in line:
                self.assertIs(engine.is_strata(line, ""), want, line)

    def test_program_name(self):
        self.assertEqual(engine.program_name(r'"C:\Program Files\node\node.exe" server.js'), "node.exe")
        self.assertEqual(engine.program_name(r"C:\py\python.exe -m http.server"), "python.exe")
        self.assertEqual(engine.program_name(""), "?")


class Processes(unittest.TestCase):
    """stop() and start() against a real process that is not Strata."""

    def setUp(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        self.other = subprocess.Popen([sys.executable, "-c", "import socket, time; s = socket.socket(); "
                                       "s.bind(('127.0.0.1', %d)); s.listen(); time.sleep(120)" % self.port])
        t0 = time.time()
        while not engine.port_open("127.0.0.1", self.port, 1) and time.time() - t0 < 20:
            time.sleep(0.2)
        self.s = dict(S.DEFAULTS, port=self.port)

    def tearDown(self):
        self.other.kill()
        self.other.wait()

    def test_listeners_sees_it(self):
        self.assertIn(self.other.pid, [pid for pid, _cmd in engine.listeners(self.port)])

    def test_stop_leaves_other_programs_alone(self):
        S.write_json(engine.PIDFILE, {"pid": self.other.pid, "created": 1})    # a stale file with a reused PID
        busy = engine.stop(self.s)
        self.assertIsNone(self.other.poll())
        self.assertEqual([pid for pid, _cmd in busy], [self.other.pid])
        self.assertFalse(os.path.exists(engine.PIDFILE))

    def test_probe_tells_strata_from_other_programs(self):
        self.assertIn(engine.probe(self.s, 1)[0], ("silent", "other"))         # it listens and never answers
        self.assertEqual(engine.probe(dict(self.s, port=1), 1), ("closed", None))

        class H(http.server.BaseHTTPRequestHandler):
            code, body = 200, b'{"live": {"state": "idle"}}'

            def log_message(self, *a):
                pass

            def do_GET(self):
                self.send_response(self.code)
                self.end_headers()
                self.wfile.write(self.body)
        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        s = dict(self.s, port=srv.server_port)
        for code, body, want in ((200, H.body, "strata"), (401, b"", "strata"), (404, b"", "other"),
                                 (200, b"<html>", "other"), (200, b"[]", "other")):
            H.code, H.body = code, body
            self.assertEqual(engine.probe(s)[0], want, (code, body))
        srv.shutdown()
        srv.server_close()

    def test_stop_kills_what_it_started(self):
        S.write_json(engine.PIDFILE, {"pid": self.other.pid, "created": engine.created(self.other.pid)})
        self.assertEqual(engine.stop(self.s), [])
        self.assertIsNotNone(self.other.wait(10))


class Crashes(unittest.TestCase):
    def setUp(self):
        for p in engine.crashes():
            os.remove(p)
        self.addCleanup(engine.set_stopped, False)
        with open(engine.LAST_START, "w") as f:
            f.write("its last words")

    def server(self, alive):
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(%d)" % (60 if alive else 0)])
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        S.write_json(engine.PIDFILE, {"pid": p.pid, "created": engine.created(p.pid) or 1})
        if not alive:
            p.wait()

    def test_a_server_that_is_gone_is_a_crash_once(self):
        self.server(True)
        self.assertFalse(engine.check_crash())
        self.server(False)
        kept = engine.check_crash()
        self.assertEqual((text(kept), engine.crashes()), ("its last words", [kept]))
        self.assertFalse(engine.check_crash())
        self.server(False)
        with mock.patch("shutil.copyfile", side_effect=OSError("disk full")):
            self.assertTrue(engine.check_crash())

    def test_only_the_last_outputs_are_kept(self):
        for n in range(7):
            open(os.path.join(S.DATA, "crash-20200101-00000%d.log" % n), "w").close()
        self.server(False)
        engine.check_crash()
        self.assertEqual(len(engine.crashes()), engine.CRASH_LOGS)

    def test_stop_is_not_a_crash(self):
        self.server(True)
        with mock.patch.object(engine, "port_open", lambda *a: False), \
                mock.patch.object(engine, "listeners", lambda p: []):
            engine.stop(dict(S.DEFAULTS))
        self.assertFalse(engine.check_crash())

    def test_opening_the_tray_forgets(self):
        engine.set_stopped(True)
        self.server(False)                      # the PC was turned off with the model loaded
        engine.new_session()
        self.assertFalse(engine.stopped_by_hand() or engine.check_crash())
        self.server(True)                       # the tray was closed and the model kept serving
        engine.new_session()
        self.assertTrue(os.path.exists(engine.PIDFILE))
        os.remove(engine.PIDFILE)


class Start(unittest.TestCase):
    def setUp(self):
        self.cfg = config()
        self.cmd = os.path.join(tempfile.mkdtemp(dir=DATA), "strata.cmd")
        open(self.cmd, "w").close()
        d, name = os.path.split(self.cfg)
        self.s = dict(S.DEFAULTS, strata_cmd=self.cmd, launch_dir=d, active=name[:-len("-128k.json")], context=131072,
                      reasoning_budget=5)
        S.write_key(self.s, "")

    def test_no_key_beyond_this_pc_is_refused_before_anything_is_written(self):
        for listen in ("0.0.0.0", "100.64.1.2", "192.168.1.5"):
            before = text(self.cfg)
            ok, msg = engine.start(dict(self.s, listen=listen))
            self.assertFalse(ok)
            self.assertEqual(msg, engine.T("no_key"))
            self.assertEqual(text(self.cfg), before)

    def test_switch_saves_the_choice_and_keeps_the_other(self):
        S.save(self.s)
        with mock.patch.object(engine, "stop", lambda s: []), mock.patch.object(engine, "port_open", lambda *a: True), \
                mock.patch.object(engine, "start", lambda s, say: (True, (s["active"], s["context"]))):
            self.assertEqual(engine.switch({"active": "m"}), (True, engine.T("already_loaded")))
            self.assertEqual(engine.switch({"context": 262144}), (True, ("m", 262144)))
            self.assertEqual(engine.switch({"active": "other"}), (True, ("other", 262144)))
            with mock.patch.object(engine, "stop", lambda s: S.save(dict(S.load(), language="es"))):
                engine.switch({"active": "m"})                  # what was saved while it stopped is kept
        self.assertEqual([S.load()[k] for k in ("active", "context", "language")], ["m", 262144, "es"])

    def test_a_broken_or_edited_config_is_not_started(self):
        for content in ("{", json.dumps({"args": ["--max-context", "4096"], "model_name": "x"})):
            path = self.cfg.replace("128k", "256k")
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)
            self.assertEqual(engine.start(dict(self.s, context=262144)), (False, engine.T("no_config", path=path)))

    def test_start_makes_the_context_and_puts_the_fixes_back(self):
        """`python strata.py serve` is a script that says it is ready and keeps its command line."""
        root = os.path.dirname(self.cmd)
        with open(os.path.join(root, "strata.py"), "w", encoding="utf-8") as f:
            f.write("import os, sys, time\nif sys.argv[1] == 'serve':\n"
                    "    open(sys.argv[sys.argv.index('--ready-file') + 1], 'w').write(' '.join(sys.argv + [os.environ.get('STRATA_QWEN4_REUSE', '-')]))\n"
                    "    time.sleep(60)\n")
        os.makedirs(os.path.join(root, "strata_control"))
        family = os.path.join(root, "strata_control", "qwen4_family.py")
        with open(family, "w", encoding="utf-8") as f:
            f.write(fixes.ANCHOR + "\n")
        s = dict(self.s, context=262144, fixes=["ram_budget", "wrap_up", "reuse"], retries=1, port=1)
        engine.CANCEL.clear()
        engine.set_stopped(False)
        with mock.patch.dict(os.environ, STRATA_PYTHON=sys.executable), warnings.catch_warnings():
            warnings.simplefilter("ignore", ResourceWarning)            # start() leaves the server running
            ok, msg = engine.start(s)
            self.assertTrue(ok, msg)
            with open(engine.READY, encoding="utf-8") as f:
                line = f.read()
            engine.stop(s)
        self.assertIn("m-256k.json", line)
        self.assertTrue(line.endswith(" 1"), line)                      # the switch of the reuse fix
        self.assertIn(engine.T("fix_name_wrap_up"), msg)                # no server.py there: it says so
        self.assertNotIn(engine.T("fix_name_ram_budget"), msg)
        self.assertIn(fixes.ADDED, text(family))
        self.assertIn('"262144"', text(self.cfg.replace("128k", "256k")))

    def test_stop_ends_a_load_of_another_process(self):
        """Stop in the tray while the proxy is loading: only the file tells it."""
        with open(os.path.join(os.path.dirname(self.cmd), "strata.py"), "w") as f:
            f.write("import time\ntime.sleep(60 if 'serve' in __import__('sys').argv else 0)\n")
        engine.CANCEL.clear()
        engine.set_stopped(False)
        self.addCleanup(engine.set_stopped, False)
        t0 = time.time()
        with mock.patch.dict(os.environ, STRATA_PYTHON=sys.executable), warnings.catch_warnings():
            warnings.simplefilter("ignore", ResourceWarning)
            say = lambda text: engine.set_stopped(True) if text.startswith(engine.T("attempt", n=1, of=3)) else None
            self.assertEqual(engine.start(dict(self.s, port=1), say), (False, engine.T("cancelled")))
        self.assertLess(time.time() - t0, 50)

    def test_bad_key_is_refused(self):
        S.write_key(self.s, "a,b")
        self.assertEqual(engine.start(self.s), (False, engine.T("bad_key")))
