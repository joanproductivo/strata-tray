import atexit, os, shutil, tempfile

DATA = tempfile.mkdtemp(prefix="strata-tray-test-")       # never the app's own data folder
atexit.register(shutil.rmtree, DATA, True)
os.environ.setdefault("STRATA_TRAY_DATA", DATA)

import glob, re, unittest

import i18n

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Texts(unittest.TestCase):
    def test_same_keys_and_fields(self):
        self.assertEqual(set(i18n.EN), set(i18n.ES))
        for k in i18n.EN:
            self.assertEqual(sorted(re.findall(r"{(\w+)", i18n.EN[k])), sorted(re.findall(r"{(\w+)", i18n.ES[k])), k)

    def test_every_key_used_exists(self):
        used = set()
        for p in glob.glob(os.path.join(HERE, "*.py")):
            with open(p, encoding="utf-8") as f:
                text = f.read()
            used |= set(re.findall(r'\bT\("(\w+)"\s*[,)]', text))
            used |= {"state_" + s for s in ("stopped", "loading", "serving", "idle", "failed", "switching")}
            used |= {"fix_" + s for s in ("applied", "missing", "not_needed", "unknown", "absent")}
        self.assertEqual(sorted(used - set(i18n.EN)), [])
        self.assertEqual(sorted(set(i18n.EN) - used), [])
