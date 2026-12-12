import atexit, os, shutil, tempfile

DATA = tempfile.mkdtemp(prefix="strata-tray-test-")       # never the app's own data folder
atexit.register(shutil.rmtree, DATA, True)
os.environ.setdefault("STRATA_TRAY_DATA", DATA)

import unittest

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
