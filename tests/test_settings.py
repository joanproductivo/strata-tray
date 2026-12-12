import atexit, os, shutil, tempfile

DATA = tempfile.mkdtemp(prefix="strata-tray-test-")       # never the app's own data folder
atexit.register(shutil.rmtree, DATA, True)
os.environ.setdefault("STRATA_TRAY_DATA", DATA)
os.environ["STRATA_COMPONENTS_DIR"] = DATA                 # nor the Strata installed on this PC

import json, threading, time, unittest

import settings as S


class Settings(unittest.TestCase):
    def test_validate_ranges(self):
        s = dict(S.DEFAULTS)
        self.assertEqual(S.validate(s), [])
        s.update(top_k=65, top_p=0, temperature=-1, reasoning_budget=-5, loop_recovery="off", effort="medium")
        self.assertEqual(S.validate(s),
                         ["effort", "loop_recovery", "reasoning_budget", "temperature", "top_k", "top_p"])
        s = dict(S.DEFAULTS, top_k=2.5, idle_unload_s=True)
        self.assertEqual(S.validate(s), ["idle_unload_s", "top_k"])
        s = dict(S.DEFAULTS, top_k=64, top_p=1, temperature=0, reasoning_budget=0, loop_recovery=False, effort="off")
        self.assertEqual(S.validate(s), [])

    def folder(self, **files):
        """A launch folder: file name without .json = its run config (or its raw text)."""
        d = tempfile.mkdtemp(dir=DATA, prefix="launch [x] ")
        for name, data in files.items():
            with open(os.path.join(d, name + ".json"), "w", encoding="utf-8") as f:
                f.write(data if isinstance(data, str) else json.dumps(data))
        return d

    @staticmethod
    def cfg(ctx=None, flag="--max-ctx", arch="qwen4exp_q4_lite", **more):
        args = ["--kv", "int8"] + ([flag, str(ctx)] if ctx else [])
        return dict({"args": args, "model_name": "real", "arch": arch}, **more)

    def test_model_and_context_are_separate(self):
        d = self.folder(**{"a-128k": self.cfg(131072), "a-256k": self.cfg(262144, "--max-context"),
                           "a-128k.choices": self.cfg(131072), "b-v3-7500-128k": self.cfg(131072),
                           "big-1m": self.cfg(1 << 20),
                           "office": self.cfg(65536), "odd-64k": self.cfg(131072), "plain": self.cfg(),
                           "noargs": {"model_name": "m"}, "bad": "not json"})
        found = {m: sorted(c, key=lambda x: x or 0) for m, c in S.list_models(d).items()}
        self.assertEqual(found, {"a": [131072, 262144], "b-v3-7500": [131072], "big": [1 << 20], "office": [65536],
                                 "odd-64k": [131072], "plain": [None]})
        self.assertEqual([S.context_label(c) for c in (131072, 1 << 20, 100000, None)], ["128K", "1M", "100K", "?"])

    def test_the_context_stays_when_the_model_changes(self):
        d = self.folder(**{"a-128k": self.cfg(131072), "a-256k": self.cfg(262144), "q-128k": self.cfg(131072),
                           "o-64k": self.cfg(65536, arch="hy4"), "o-128k": self.cfg(131072, arch="hy4"),
                           "p": self.cfg()})
        s = dict(S.DEFAULTS, launch_dir=d, active="a", context=262144)
        for model, want in (("a", ("a-256k", 262144)), ("q", ("q-256k", 262144)),     # q: made at the next start
                            ("o", ("o-128k", 131072)), ("p", ("p", None)), ("gone", ("gone", None))):
            path, ctx = S.resolve(s, model)
            self.assertEqual((os.path.basename(path)[:-5], ctx), want)
        self.assertEqual(S.contexts(s), [(65536, False), (131072, True), (262144, True)])
        self.assertEqual(S.contexts(dict(s, active="o")), [(65536, True), (131072, True)])   # nothing to offer beyond
        self.assertEqual(S.contexts(dict(s, active="p")), [])
        self.assertEqual(S.resolve(dict(s, context=None))[1], 131072)

    def test_a_new_context_is_made_from_the_nearest(self):
        args = ["--max-ctx", "131072", "--ram-budget-mib", "131072"]
        one = self.cfg(args_written=args, user_args=["--ram-budget-mib", "5000"], api_key="k", log="old.log")
        one["args"] = args
        d = self.folder(**{"a-128k": one})
        s = dict(S.DEFAULTS, launch_dir=d, active="a", context=262144)
        path = S.derive_config(s)
        self.assertEqual(os.path.basename(path), "a-256k.json")
        c, new = S.read_config(path), ["--max-ctx", "262144", "--ram-budget-mib", "131072"]
        self.assertEqual((c["args"], c["args_written"], c["user_args"]), (new, new, one["user_args"]))
        self.assertEqual((c["api_key"], c["log"]), ("k", os.path.join(d, "a-256k.engine.log")))
        self.assertEqual(S.read_config(os.path.join(d, "a-128k.json")), one)          # the source is not touched
        self.assertEqual((S.derive_config(s), S.resolve(s)), ("", (path, 262144)))    # second time: nothing to do
        self.assertEqual(S.derive_config(dict(s, active="gone")), "")

    def test_odd_hand_edits_do_not_break_it(self):
        S.write_json(S.SETTINGS, {"context": "128K", "names": {"a": 5}, "models": "a", "fixes": None, "port": 5})
        s = S.load()
        self.assertEqual([s[k] for k in ("context", "names", "models", "fixes", "port")], [None, {}, [], [], 5])

    def test_what_status_shows(self):
        self.assertEqual(S.ram_budget({"args": ["--ram-budget-mib", "1"], "user_args": ["--ram-budget-mib", 2]}), "2")
        self.assertIsNone(S.ram_budget({"args": ["--ctx", "1"]}))
        self.assertEqual(S.strata_version(""), "?")
        self.assertTrue(S.build().startswith(S.VERSION + "-") and S.build() == S.build())

    def test_names(self):
        s = dict(S.DEFAULTS, models=["a", "b"], names={"a": "Qwen4-Compact"})
        self.assertEqual([S.model_named(s, n) for n in ("qwen4-compact", " A ", "b", "a-128k", "", None, 7)],
                         ["a", "a", "b", None, None, None, None])
        self.assertEqual(S.bad_names(["a", "b"], s["names"]), [])
        self.assertEqual(S.bad_names(["a", "b"], {"a": "X", "b": "x"}), ["x"])
        self.assertEqual(S.bad_names(["a", "b"], {"a": "B"}), ["b"])

    def test_keys(self):
        s = dict(S.DEFAULTS)
        S.write_key(s, "  sk-abc \n")
        self.assertEqual(S.read_key(s), "sk-abc")
        self.assertTrue(S.new_key().startswith("sk-") and len(S.new_key()) > 30)
        d = tempfile.mkdtemp(dir=DATA)
        for value, want in ((["k1", "k2"], "k1"), ("k1, k2", "k1"), ("none", ""), (None, "")):
            p = os.path.join(d, "x.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"api_key": value}, f)
            self.assertEqual(S.config_key(p), want)

    def test_save_load(self):
        s = S.load()
        s["port"] = 9999
        S.save(s)
        self.assertEqual(S.load()["port"], 9999)
        self.assertTrue(S.SETTINGS.startswith(os.environ["STRATA_TRAY_DATA"]))

    def test_is_local(self):
        for host in ("127.0.0.1", "127.5.0.1", "::1", "localhost"):
            self.assertTrue(S.is_local(host), host)
        for host in ("0.0.0.0", "::", "", "100.64.1.2", "192.168.1.5", "example.com"):
            self.assertFalse(S.is_local(host), host)

    def test_validate_edges(self):
        nan, inf = float("nan"), float("inf")
        for key, value in (("temperature", nan), ("temperature", inf), ("top_p", nan), ("reasoning_budget", 1.5),
                           ("idle_unload_s", inf), ("loop_recovery", 0), ("loop_recovery", True), ("port", 0),
                           ("port", 70000), ("proxy_port", 8080), ("context", 0), ("context", "128k"),
                           ("listen", ""), ("listen", "1.2.3"),
                           ("listen", "a&b"), ("listen", "::"), ("listen", "::1")):
            self.assertIn(key, S.validate(dict(S.DEFAULTS, **{key: value})), (key, value))
        self.assertEqual(S.validate(dict(S.DEFAULTS, listen="0.0.0.0", reasoning_budget=2.0, loop_recovery="stop")), [])

    def test_choose_key(self):
        old, cfg = "sk-old", ["", "sk-cfg"]
        self.assertEqual(S.choose_key("keep", old, cfg, "0.0.0.0"), old)
        self.assertEqual(S.choose_key("config", old, cfg, "127.0.0.1"), "sk-cfg")
        self.assertEqual(S.choose_key("config", old, [], "127.0.0.1"), "")              # the old key is not kept
        self.assertTrue(S.choose_key("config", old, [], "0.0.0.0").startswith("sk-"))   # beyond this PC: always one
        self.assertTrue(S.choose_key("keep", "", [], "::").startswith("sk-"))
        self.assertNotIn(S.choose_key("new", old, cfg, "127.0.0.1"), (old, "sk-cfg", ""))

    def test_key_file_details(self):
        s = dict(S.DEFAULTS)
        with open(S.key_file(s), "w", encoding="utf-8-sig") as f:      # written by Notepad with a BOM
            f.write("sk-bom\n")
        self.assertEqual(S.read_key(s), "sk-bom")
        S.write_key(s, "")
        self.assertFalse(os.path.exists(S.key_file(s)))
        self.assertTrue(S.key_ok_for_strata("sk-x"))
        self.assertFalse(S.key_ok_for_strata("a,b") or S.key_ok_for_strata("None"))

    def test_own_key_file_is_never_touched(self):
        mine = os.path.join(tempfile.mkdtemp(dir=DATA), "mine.txt")
        with open(mine, "w", encoding="utf-8") as f:
            f.write("sk-mine\n")
        for key, want in (("sk-mine", mine), ("sk-other", ""), ("", "")):
            s = dict(S.DEFAULTS, api_key_file=mine)
            S.write_key(s, key)
            self.assertEqual((s["api_key_file"], S.read_key(s)), (want, key))
            with open(mine, encoding="utf-8") as f:
                self.assertEqual(f.read(), "sk-mine\n")

    def test_unreadable_key_is_not_no_key(self):
        folder = tempfile.mkdtemp(dir=DATA)             # opening a folder gives PermissionError
        s = dict(S.DEFAULTS, api_key_file=folder)
        self.assertEqual(S.read_key(s), "")
        self.assertRaises(OSError, S.read_key, s, strict=True)
        self.assertRaises(OSError, S.read_key, dict(s, api_key_file=os.path.join(folder, "gone")), strict=True)

    def test_reading_while_another_writes(self):
        S.save(dict(S.DEFAULTS, active="me"))
        stop, errors = threading.Event(), []

        def writer():
            while not stop.is_set():
                try:
                    S.save(dict(S.DEFAULTS, active="me"))
                except OSError as e:
                    errors.append(e)
                time.sleep(0.001)
        t = threading.Thread(target=writer)
        t.start()
        try:
            seen = {S.load()["active"] for _ in range(1500)}
        finally:
            stop.set()
            t.join()
        self.assertEqual((seen, errors), ({"me"}, []))
        self.assertEqual([n for n in os.listdir(S.DATA) if n.endswith(".tmp")], [])
