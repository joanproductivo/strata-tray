import atexit, os, shutil, tempfile

DATA = tempfile.mkdtemp(prefix="strata-tray-test-")       # never the app's own data folder
atexit.register(shutil.rmtree, DATA, True)
os.environ.setdefault("STRATA_TRAY_DATA", DATA)
os.environ["STRATA_COMPONENTS_DIR"] = DATA                 # nor the Strata installed on this PC

import unittest
from unittest import mock

import engine
import fixes
import settings as S

SERVER = ("class S:\r\n    def go(self):\r\n        if x:\r\n            if y:\r\n"
          "                " + fixes.ORIGINAL + "\r\n                return text\r\n")


FAMILY = ('STRATA_SERVE_FLAGS = {"--model": 1}\n# `"--ram-budget-mib"` would...\n' + fixes.ANCHOR + "\nMORE = 2\n")


def tree(text=SERVER, family=FAMILY):
    d = tempfile.mkdtemp(dir=DATA)
    os.makedirs(os.path.join(d, "bin"))
    os.makedirs(os.path.join(d, "serve"))
    with open(os.path.join(d, "strata.py"), "w"):
        pass
    with open(os.path.join(d, "serve", "server.py"), "w", encoding="utf-8", newline="") as f:
        f.write(text)
    os.makedirs(os.path.join(d, "strata_control"))
    with open(os.path.join(d, "strata_control", "qwen4_family.py"), "w", encoding="utf-8", newline="") as f:
        f.write(family)
    return os.path.join(d, "bin", "strata.cmd")


class Fixes(unittest.TestCase):
    def test_apply_revert(self):
        cmd = tree()
        self.assertEqual(fixes.status(cmd, "wrap_up"), "missing")
        self.assertTrue(fixes.apply(cmd, "wrap_up"))
        self.assertEqual(fixes.status(cmd, "wrap_up"), "applied")
        self.assertFalse(fixes.apply(cmd, "wrap_up"))                       # idempotent
        t = fixes._read(fixes.target(cmd, "wrap_up"))
        self.assertNotIn("\n", t.replace("\r\n", ""))           # line endings kept
        self.assertTrue(os.path.exists(fixes.target(cmd, "wrap_up") + ".strata-tray.orig"))
        compile(t.replace("\r\n", "\n"), "server.py", "exec")
        self.assertTrue(fixes.revert(cmd, "wrap_up"))
        self.assertEqual(fixes._read(fixes.target(cmd, "wrap_up")), SERVER)

    def test_earlier_copy_is_recognised_and_reverted(self):
        old = SERVER.replace("                " + fixes.ORIGINAL, "\r\n".join(
            ["                # LOCAL PATCH (as Niko1221/Strata PR #8562): Qwen4 ...",
             "                # second comment line, without the number ..."] +
            ["                " + l for l in fixes.PATCHED[2:]]))
        cmd = tree(old)
        self.assertEqual(fixes.status(cmd, "wrap_up"), "applied")
        self.assertTrue(fixes.revert(cmd, "wrap_up"))
        self.assertEqual(fixes._read(fixes.target(cmd, "wrap_up")), SERVER)

    def test_unknown_and_upstream(self):
        self.assertEqual(fixes.status(tree(SERVER.replace("opener", "opening")), "wrap_up"), "unknown")
        own = SERVER + "x = qwen4_dialect.REASONING_WRAP_UP\r\n"
        self.assertEqual(fixes.status(tree(own), "wrap_up"), "not_needed")
        self.assertEqual(fixes.status(os.path.join(tempfile.mkdtemp(dir=DATA), "bin", "strata.cmd"), "wrap_up"),
                         "absent")
        self.assertFalse(fixes.apply(tree(SERVER.replace("opener", "opening")), "wrap_up"))

    def test_ram_budget(self):
        cmd = tree()
        p = fixes.target(cmd, "ram_budget")
        self.assertEqual(fixes.status(cmd, "ram_budget"), "missing")
        self.assertTrue(fixes.apply(cmd, "ram_budget"))
        self.assertEqual(fixes.status(cmd, "ram_budget"), "applied")
        space = {}
        exec(fixes._read(p), space)
        self.assertEqual(space["STRATA_SERVE_FLAGS"], {"--model": 1, "--ram-reserve-mib": 1, "--ram-budget-mib": 1})
        self.assertEqual(fixes.status(cmd, "wrap_up"), "missing")                  # each one on its own
        self.assertTrue(fixes.revert(cmd, "ram_budget"))
        self.assertEqual(fixes._read(p), FAMILY)
        byhand = FAMILY.replace(fixes.ANCHOR, fixes.ANCHOR + "\n# PATCH by hand\n# why\n" + fixes.ADDED)
        cmd = tree(family=byhand)
        self.assertEqual(fixes.status(cmd, "ram_budget"), "applied")
        self.assertTrue(fixes.revert(cmd, "ram_budget"))
        self.assertEqual(fixes._read(fixes.target(cmd, "ram_budget")), FAMILY)
        own = FAMILY.replace('"--model": 1', '"--model": 1, "--ram-budget-mib": 1')
        self.assertEqual(fixes.status(tree(family=own), "ram_budget"), "not_needed")
        self.assertEqual(fixes.status(tree(family="X = 1\n"), "ram_budget"), "unknown")

    def test_an_update_beside_the_launcher(self):
        """`strata update` leaves the launcher's folder alone and the old version hands over to the new one."""
        cmd, comp = tree(), tempfile.mkdtemp(dir=DATA)
        old = S.launcher_root(cmd)
        control = os.path.join(comp, "control")
        new = os.path.join(control, "0.1.79")
        shutil.copytree(old, new)
        os.makedirs(os.path.join(new, "python"))
        for path, text in ((cmd, ""), (os.path.join(old, "VERSION"), "0.1.78\n"), (os.path.join(new, "VERSION"), "0.1.79\n"),
                           (os.path.join(new, "python", "python.exe"), ""),
                           (os.path.join(control, "active.json"), '{"folder": "0.1.79"}')):
            S.write_text(path, text)
        self.assertTrue(fixes.apply(cmd, "ram_budget"))
        with mock.patch.dict(os.environ, {"STRATA_COMPONENTS_DIR": comp}):
            self.assertEqual((S.strata_root(cmd), S.strata_version(cmd)), (new, "0.1.79"))
            self.assertEqual(fixes.put_back({"strata_cmd": cmd, "fixes": ["ram_budget"]}), [("ram_budget", "applied")])
            self.assertIn(fixes.ADDED, fixes._read(os.path.join(new, "strata_control", "qwen4_family.py")))
            line = engine.strata(cmd, "serve")[0]
            self.assertEqual(line[:2], [os.path.join(new, "python", "python.exe"), os.path.join(new, "strata.py")])
            for folder in (old, new):                       # the server of before the update is still Strata
                self.assertTrue(engine.is_strata('"%s"' % os.path.join(folder, "python", "python.exe"), cmd))
            for bad in ('{"folder": "..\\\\0.1.79"}', '{"folder": 3}', "{", '{"folder": "0.1.80"}'):
                S.write_text(os.path.join(control, "active.json"), bad)
                self.assertEqual(S.strata_root(cmd), old)
            S.write_text(os.path.join(control, "active.json"), '{"folder": "0.1.79"}')
            S.write_text(os.path.join(old, "VERSION"), "0.1.79")                    # never an equal or older one
            self.assertEqual(S.strata_root(cmd), old)
            S.write_text(os.path.join(old, "VERSION"), "0.1.9")                     # 9 < 79: numbers, not text
            self.assertEqual(S.strata_root(cmd), new)
            os.remove(os.path.join(new, "python", "python.exe"))                    # not whole: Strata runs the old one
            self.assertEqual(S.strata_root(cmd), old)

    def test_an_update_gets_the_chosen_fixes_back(self):
        S.save(dict(S.DEFAULTS, strata_cmd=tree()))
        self.assertTrue(fixes.turn("ram_budget", True))
        s = S.load()
        self.assertEqual((s["fixes"], fixes.put_back(s)), (["ram_budget"], []))
        s["strata_cmd"] = tree()                                                    # what `strata update` leaves
        self.assertEqual(fixes.put_back(s), [("ram_budget", "applied")])
        self.assertEqual(fixes.status(s["strata_cmd"], "wrap_up"), "missing")       # never chosen: not touched
        self.assertEqual(fixes.put_back(dict(s, fixes=["other"])), [])              # of a newer version: ignored
        s["strata_cmd"] = tree(family="X = 1\n")
        self.assertEqual(fixes.put_back(s), [("ram_budget", "unknown")])
        self.assertTrue(fixes.turn("ram_budget", False))
        self.assertEqual(S.load()["fixes"], [])


class Reuse(unittest.TestCase):
    """The fix that is a patch of three files (patches/reuse.patch), on made-up files with the lines it looks for."""

    def files(self, nl="\n", extra=""):
        cmd = tree()
        self.root = os.path.dirname(os.path.dirname(cmd))
        self.before = {}
        for name, hunks in fixes.patch.load(fixes.REUSE):
            lines = ["# top"]
            for i, (_, old, _) in enumerate(hunks):
                lines += ["# gap %d" % i] + old
            self.before[name] = nl.join(lines + [extra, ""])
            self.put(name, self.before[name])
        return cmd

    def put(self, name, text):
        fixes._write(os.path.join(self.root, *name.split("/")), text)

    def now(self):
        return {n: fixes._read(os.path.join(self.root, *n.split("/"))) for n in self.before}

    def test_apply_revert(self):
        for nl in ("\n", "\r\n"):
            cmd = self.files(nl)
            self.assertEqual(fixes.status(cmd, "reuse"), "missing")
            self.assertTrue(fixes.apply(cmd, "reuse"))
            self.assertEqual(fixes.status(cmd, "reuse"), "applied")
            self.assertFalse(fixes.apply(cmd, "reuse"))
            now = self.now()
            self.assertTrue(all(now[n] != self.before[n] for n in now))
            self.assertIn(fixes.REUSE_MARK, now["serve/server.py"])
            self.assertEqual("\n" in now["serve/server.py"].replace("\r\n", ""), nl == "\n")
            self.assertTrue(fixes.revert(cmd, "reuse"))
            self.assertEqual(self.now(), self.before)

    def test_with_the_other_fix_in_the_same_file(self):
        cmd = self.files(extra="    " + fixes.ORIGINAL)
        self.assertTrue(fixes.apply(cmd, "wrap_up") and fixes.apply(cmd, "reuse"))
        self.assertEqual([fixes.status(cmd, n) for n in ("wrap_up", "reuse")], ["applied"] * 2)
        self.assertEqual(fixes._read(fixes.target(cmd, "reuse") + ".strata-tray.orig"), self.before["serve/server.py"])
        self.assertTrue(fixes.revert(cmd, "wrap_up"))
        self.assertEqual(fixes.status(cmd, "reuse"), "applied")
        self.assertTrue(fixes.revert(cmd, "reuse"))
        self.assertEqual(self.now(), self.before)

    def test_cut_short_changed_or_upstream(self):
        cmd = self.files()
        first, hunks = fixes.patch.load(fixes.REUSE)[0]
        self.put(first, fixes.patch.change(self.before[first], hunks))      # the app was closed after the first file
        self.assertEqual(fixes.status(cmd, "reuse"), "missing")
        self.assertTrue(fixes.apply(cmd, "reuse"))
        self.assertEqual(fixes.status(cmd, "reuse"), "applied")
        cmd = self.files()
        self.put(first, "another = 1\n")                                    # its code changed: nothing is touched
        self.assertEqual(fixes.status(cmd, "reuse"), "unknown")
        self.assertFalse(fixes.apply(cmd, "reuse"))
        self.assertEqual(self.now()["serve/server.py"], self.before["serve/server.py"])
        cmd = self.files(extra='on = os.environ.get("STRATA_QWEN4_REUSE")')
        self.assertEqual(fixes.status(cmd, "reuse"), "not_needed")
        self.assertFalse(fixes.revert(cmd, "reuse"))
        self.assertEqual(fixes.status(os.path.join(tempfile.mkdtemp(dir=DATA), "bin", "strata.cmd"), "reuse"), "absent")

    def test_a_hunk_goes_to_the_nearest_place(self):
        hunks = [(5, ["a", "b"], ["a", "x", "b"])]
        self.assertEqual(fixes.patch.change("a\nb\n.\n.\na\nb\n", hunks), "a\nb\n.\n.\na\nx\nb\n")
        self.assertIsNone(fixes.patch.change("a\n.\nb\n", hunks))
