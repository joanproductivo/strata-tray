import atexit, os, shutil, tempfile

DATA = tempfile.mkdtemp(prefix="strata-tray-test-")       # never the app's own data folder
atexit.register(shutil.rmtree, DATA, True)
os.environ.setdefault("STRATA_TRAY_DATA", DATA)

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

    def test_profiles(self):
        d = tempfile.mkdtemp(dir=DATA)
        for name, data in (("a-128k.json", {"args": ["--x"], "model_name": "m"}),
                           ("a-128k.choices.json", {"args": ["--x"], "model_name": "m"}),
                           ("b.json", {"model_name": "m"}), ("c.json", "not json")):
            with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                f.write(data if isinstance(data, str) else json.dumps(data))
        self.assertEqual(list(S.list_profiles(d)), ["a-128k"])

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
                           ("port", 70000), ("proxy_port", 8080), ("listen", ""), ("listen", "1.2.3"),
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
