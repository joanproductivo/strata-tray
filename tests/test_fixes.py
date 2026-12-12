import atexit, os, shutil, tempfile

DATA = tempfile.mkdtemp(prefix="strata-tray-test-")       # never the app's own data folder
atexit.register(shutil.rmtree, DATA, True)
os.environ.setdefault("STRATA_TRAY_DATA", DATA)

import unittest

import fixes

SERVER = ("class S:\r\n    def go(self):\r\n        if x:\r\n            if y:\r\n"
          "                " + fixes.ORIGINAL + "\r\n                return text\r\n")


def tree(text=SERVER):
    d = tempfile.mkdtemp(dir=DATA)
    os.makedirs(os.path.join(d, "bin"))
    os.makedirs(os.path.join(d, "serve"))
    with open(os.path.join(d, "strata.py"), "w"):
        pass
    with open(os.path.join(d, "serve", "server.py"), "w", encoding="utf-8", newline="") as f:
        f.write(text)
    return os.path.join(d, "bin", "strata.cmd")


class Fixes(unittest.TestCase):
    def test_apply_revert(self):
        cmd = tree()
        self.assertEqual(fixes.status(cmd), "missing")
        self.assertTrue(fixes.apply(cmd))
        self.assertEqual(fixes.status(cmd), "applied")
        self.assertFalse(fixes.apply(cmd))                       # idempotent
        t = fixes._read(fixes.server_py(cmd))
        self.assertNotIn("\n", t.replace("\r\n", ""))           # line endings kept
        self.assertTrue(os.path.exists(fixes.server_py(cmd) + ".strata-tray.orig"))
        compile(t.replace("\r\n", "\n"), "server.py", "exec")
        self.assertTrue(fixes.revert(cmd))
        self.assertEqual(fixes._read(fixes.server_py(cmd)), SERVER)

    def test_earlier_copy_is_recognised_and_reverted(self):
        old = SERVER.replace("                " + fixes.ORIGINAL, "\r\n".join(
            ["                # LOCAL PATCH (as Niko1221/Strata PR #8562): Qwen4 ...",
             "                # second comment line, without the number ..."] +
            ["                " + l for l in fixes.PATCHED[2:]]))
        cmd = tree(old)
        self.assertEqual(fixes.status(cmd), "applied")
        self.assertTrue(fixes.revert(cmd))
        self.assertEqual(fixes._read(fixes.server_py(cmd)), SERVER)

    def test_unknown_and_upstream(self):
        self.assertEqual(fixes.status(tree(SERVER.replace("opener", "opening"))), "unknown")
        self.assertEqual(fixes.status(tree(SERVER + "x = qwen4_dialect.REASONING_WRAP_UP\r\n")), "not_needed")
        self.assertEqual(fixes.status(os.path.join(tempfile.mkdtemp(dir=DATA), "bin", "strata.cmd")), "absent")
        self.assertFalse(fixes.apply(tree(SERVER.replace("opener", "opening"))))
