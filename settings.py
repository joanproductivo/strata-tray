"""Settings, API key and the list of Strata run configs (profiles). Standard library only."""
import glob, ipaddress, json, math, os, secrets, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("STRATA_TRAY_DATA") or os.path.join(HERE, "data")
SETTINGS = os.path.join(DATA, "settings.json")

DEFAULTS = {
    "strata_cmd": "",            # ...\bin\strata.cmd of Strata Terminal
    "launch_dir": os.path.join(os.environ.get("LOCALAPPDATA", ""), "Strata", "launch"),
    "profiles": [],              # ids (run config file names without .json) shown in the Model menu
    "active": "",
    "listen": "127.0.0.1",
    "port": 8080,
    "proxy": False,
    "proxy_port": 8090,
    "api_key_file": "",          # empty = data\api-key.txt
    # Fine tuning. None = leave whatever Strata has in the run config.
    "reasoning_budget": None,    # reasoning_budget_tokens; 0 = no limit
    "temperature": None,
    "top_p": None,
    "top_k": None,
    "idle_unload_s": None,       # 0 = never unload
    "loop_recovery": None,       # False | "stop" | "recover"
    "effort": None,              # off | low | high | xhigh (Qwen4-family models only)
    "autostart_engine": False,
    "retries": 3,
    "keepalive_min": 0,
    "fix_cjk": False,
    "language": None,            # None = the Windows language; "en" | "es"
}

EFFORTS = ("off", "low", "high", "xhigh")
LOOP_RECOVERY = (False, "stop", "recover")


def _insist(f):
    """Runs f(); the tray and the proxy share files, and Windows refuses to open or replace one that the other is
    using at that moment: tried again for half a second."""
    for left in range(25, -1, -1):
        try:
            return f()
        except PermissionError:
            if not left:
                raise
            time.sleep(0.02)


def write_text(path, text):
    """Writes a file atomically (a half-written file is never left behind)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.%d-%d.tmp" % (path, os.getpid(), threading.get_ident())
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        _insist(lambda: os.replace(tmp, path))
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def write_json(path, obj):
    write_text(path, json.dumps(obj, indent=2, ensure_ascii=False))


def _read(path):
    with open(path, encoding="utf-8-sig") as f:
        return f.read()


def load():
    """The settings. Only a missing (or broken) file gives the defaults: if it cannot be read it raises, so the
    defaults are never saved over the person's settings."""
    s = dict(DEFAULTS)
    try:
        saved = json.loads(_insist(lambda: _read(SETTINGS)))
        s.update(saved if isinstance(saved, dict) else {})
    except (FileNotFoundError, ValueError):
        pass
    return s


def save(s):
    write_json(SETTINGS, s)


def needs_setup(s):
    return not (s.get("strata_cmd") and os.path.exists(s["strata_cmd"]) and s.get("profiles"))


def is_local(host):
    """True only for an address that other computers cannot reach (0.0.0.0 and :: are every network)."""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _number(v, integer=False):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return False
    return v == int(v) if integer else True


def validate(s):
    """Sorted list of the settings that are not valid. The fine-tuning ranges are the ones `strata serve`
    accepts: outside them it refuses to start."""
    bad = []

    def check(key, ok, integer=False, optional=True):
        v = s.get(key)
        if v is None and optional:
            return
        if not _number(v, integer) or not ok(v):
            bad.append(key)

    check("reasoning_budget", lambda v: v >= 0, integer=True)
    check("idle_unload_s", lambda v: v >= 0, integer=True)
    check("temperature", lambda v: v >= 0)
    check("top_p", lambda v: 0 < v <= 1)
    check("top_k", lambda v: 1 <= v <= 64, integer=True)
    check("port", lambda v: 0 < v < 65536, integer=True, optional=False)
    check("proxy_port", lambda v: 0 < v < 65536 and v != s.get("port"), integer=True, optional=False)
    check("retries", lambda v: 1 <= v <= 20, integer=True, optional=False)
    check("keepalive_min", lambda v: v >= 0, integer=True, optional=False)
    lr = s.get("loop_recovery")
    if lr is not None and not (lr is False or lr in ("stop", "recover")):
        bad.append("loop_recovery")
    if s.get("effort") is not None and s["effort"] not in EFFORTS:
        bad.append("effort")
    try:
        ipaddress.IPv4Address(s.get("listen"))          # the proxy and the URLs are IPv4 only
    except ValueError:
        if s.get("listen") != "localhost":
            bad.append("listen")
    return sorted(set(bad))


# ---- API key -------------------------------------------------------------------------------------------------
def key_file(s):
    return s.get("api_key_file") or os.path.join(DATA, "api-key.txt")


def read_key(s, strict=False):
    """The app's key, "" if there is none. `strict`: a key file that exists but cannot be read raises (OSError or
    ValueError) instead of looking like "no key"."""
    try:
        return _insist(lambda: _read(key_file(s))).strip()
    except FileNotFoundError:
        if strict and s.get("api_key_file"):
            raise               # the person pointed to a file: its absence is not "no key"
        return ""
    except (OSError, ValueError):
        if strict:
            raise
        return ""


def write_key(s, key):
    """Saves the key in the app's data folder; an empty key removes it (the server then has no key). A file of the
    person's own (`api_key_file`) is never written or removed: with another key, `s` stops pointing to it (so call
    this before saving `s`)."""
    key = key.strip()
    if s.get("api_key_file"):
        if key and key == read_key(s):
            return
        s["api_key_file"] = ""
    path = key_file(s)
    if key:
        write_text(path, key + "\n")
    elif os.path.exists(path):
        os.remove(path)


def new_key():
    return "sk-" + secrets.token_urlsafe(32)


def key_ok_for_strata(key):
    """Strata reads "k1,k2" as two keys and "none" as no key: the app's key must be one plain key."""
    return "," not in key and key.lower() != "none"


def choose_key(mode, current, config_keys, listen):
    """The key Setup saves. mode: "keep" (the current one), "config" (the first key of the chosen run configs, so
    clients keep working) or "new". A server that listens beyond this PC always gets a key: a new one if there
    is none to keep."""
    key = current if mode == "keep" else next((k for k in config_keys if k), "") if mode == "config" else new_key()
    return key or ("" if is_local(listen) else new_key())


def config_key(path):
    """The first API key of a Strata run config ("" if none)."""
    k = read_config(path).get("api_key")
    if isinstance(k, (list, tuple)):
        k = k[0] if k else ""
    k = str(k or "").split(",")[0].strip()
    return "" if k.lower() == "none" else k


# ---- profiles = Strata run configs ---------------------------------------------------------------------------
def read_config(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            c = json.load(f)
        return c if isinstance(c, dict) else {}
    except (OSError, ValueError):
        return {}


def list_profiles(launch_dir):
    """{id: run config path} of every config `strata launch` wrote (the ones with "args" and "model_name").
    `*.choices.json` (the launch screens' answers) have no "args" and are left out."""
    out = {}
    for p in sorted(glob.glob(os.path.join(launch_dir or "", "*.json"))):
        if p.endswith(".choices.json"):
            continue
        c = read_config(p)
        if c.get("args") and c.get("model_name"):
            out[os.path.splitext(os.path.basename(p))[0]] = p
    return out


def config_path(s, pid=None):
    return os.path.join(s.get("launch_dir") or "", (pid or s.get("active") or "") + ".json")
