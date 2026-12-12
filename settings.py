"""Settings, API key and the models Strata has run configs for. Standard library only."""
import glob, ipaddress, json, math, os, re, secrets, threading, time, zlib

VERSION = "1.1.1"
HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("STRATA_TRAY_DATA") or os.path.join(HERE, "data")
SETTINGS = os.path.join(DATA, "settings.json")

DEFAULTS = {
    "strata_cmd": "",            # ...\bin\strata.cmd of Strata Terminal
    "launch_dir": os.path.join(os.environ.get("LOCALAPPDATA", ""), "Strata", "launch"),
    "models": [],                # ids of the models shown in the Model menu (see list_models)
    "names": {},                 # {model id: the name the person gave it}; clients ask for the model by it
    "active": "",                # the model served...
    "context": None,             # ...and its context, in tokens: two separate choices
    "fixes": [],                 # local fixes of Strata (fixes.py) to put back if an update removes them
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
    for key, kind in (("models", list), ("fixes", list), ("names", dict)):      # a hand edit must not break the menu
        v = s[key]
        if not isinstance(v, kind) or not all(isinstance(x, str) for x in (v.values() if kind is dict else v)):
            s[key] = kind()
    if not _number(s["context"], integer=True) or s["context"] <= 0:
        s["context"] = None
    return s


def save(s):
    write_json(SETTINGS, s)


def build():
    """A fingerprint of the app's code on disk: it changes with any update, also one that keeps VERSION."""
    crc = 0
    for p in sorted(glob.glob(os.path.join(glob.escape(HERE), "*.py"))):
        with open(p, "rb") as f:
            crc = zlib.crc32(f.read(), crc)
    return "%s-%08x" % (VERSION, crc)


def needs_setup(s):
    return not (s.get("strata_cmd") and os.path.exists(s["strata_cmd"]) and s.get("models"))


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
    check("context", lambda v: v > 0, integer=True)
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


# ---- Strata's folder -------------------------------------------------------------------------------------------
def launcher_root(strata_cmd):
    """The folder strata.cmd starts from (the one with strata.py), as strata.cmd finds it."""
    here = os.path.dirname(os.path.abspath(strata_cmd))
    return here if os.path.exists(os.path.join(here, "strata.py")) else os.path.dirname(here)


def _version_key(text):
    """"0.1.79" -> (0, 1, 79, 0, 1); a pre-release ("0.2.2-rc1") sorts below its release. None if it is not a version."""
    m = re.fullmatch(r"(\d+(?:\.\d+){1,3})(-[0-9A-Za-z.]+)?", text.strip())
    return m and tuple(([int(n) for n in m[1].split(".")] + [0, 0])[:4]) + (0 if m[2] else 1,)


def strata_root(strata_cmd):
    """The folder of the Strata that really runs. `strata update` leaves the launcher's folder as it is: it puts the
    new version in components\\control\\<version>, names it in active.json, and from then on the old one hands every
    command over to it (strata_cli/handover.py; the same conditions here)."""
    root, env = launcher_root(strata_cmd), os.environ
    if env.get("STRATA_HANDOVER") or env.get("STRATA_NO_HANDOVER") or os.path.exists(os.path.join(root, ".git")):
        return root
    control = os.path.join(env.get("STRATA_COMPONENTS_DIR") or
                           os.path.join(env.get("LOCALAPPDATA", ""), "Strata", "components"), "control")
    try:
        name = read_config(os.path.join(control, "active.json")).get("folder")
        if not isinstance(name, str) or not re.fullmatch(r"[\w.+-]+", name) or name in (".", ".."):
            return root
        new = os.path.join(control, name)
        have, want = (_version_key(_read(os.path.join(r, "VERSION"))) for r in (root, new))
    except (OSError, ValueError, AttributeError):
        return root
    whole = all(os.path.exists(os.path.join(new, *f)) for f in (("python", "python.exe"), ("strata.py",), ("strata_control",)))
    return new if have and want and want > have and whole else root


def strata_version(strata_cmd):
    try:
        return _read(os.path.join(strata_root(strata_cmd), "VERSION")).strip()
    except (OSError, ValueError):
        return "?"


# ---- models and contexts = Strata run configs ------------------------------------------------------------------
# `strata launch` writes one run config per model and context (compact-128k.json, compact-256k.json). The app shows
# them as two separate choices: the model ("compact") and the context (128K).
CONTEXT_FLAGS = ("--max-ctx", "--max-context", "--context", "--ctx")       # each engine spells it its own way
STANDARD_CONTEXTS = (65536, 131072, 262144)


def read_config(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            c = json.load(f)
        return c if isinstance(c, dict) else {}
    except (OSError, ValueError):
        return {}


def context_label(tokens):
    """131072 -> "128K", as Strata names them."""
    if not tokens:
        return "?"
    if tokens % 1048576 == 0:
        return "%dM" % (tokens // 1048576)
    return "%gK" % (tokens / (1024 if tokens % 1024 == 0 else 1000))


def config_context(cfg):
    """The context of a run config in tokens, or None if its arguments do not say it."""
    args = [str(a) for a in cfg.get("args") or []]
    return next((int(b) for a, b in zip(args, args[1:]) if a in CONTEXT_FLAGS and b.isdigit() and int(b)), None)


def ram_budget(cfg):
    """The --ram-budget-mib of a run config (the person's `user_args` win), or None."""
    args = [str(a) for key in ("user_args", "args") for a in cfg.get(key) or []]
    return next((b for a, b in zip(args, args[1:]) if a == "--ram-budget-mib"), None)


def list_models(launch_dir):
    """{model id: {context in tokens: run config path}} of every config `strata launch` wrote (the ones with "args"
    and "model_name"). The id is the file name without its context ("-128k"); a file name that does not end in its
    own context is an id as it is. `*.choices.json` (the launch screens' answers) have no "args" and are left out."""
    out = {}
    for p in sorted(glob.glob(os.path.join(glob.escape(launch_dir or ""), "*.json"))):
        if p.endswith(".choices.json"):
            continue
        c = read_config(p)
        if not (c.get("args") and c.get("model_name")):
            continue
        ctx = config_context(c)
        model = re.sub("-%s$" % re.escape(context_label(ctx)), "", os.path.basename(p)[:-5], flags=re.I)
        out.setdefault(model, {}).setdefault(ctx, p)
    return out


def can_derive(found):
    """Whether another context can be made from a model's run configs `found` ({context: path}). Only for the Qwen4
    family: its engine shares out the video memory at every start. Other families carry amounts that `strata launch`
    worked out for that context. (Even for Qwen4, with little memory `strata launch` may choose another K/V format
    for a bigger context; the copy keeps the one it had.)"""
    return any(ctx and str(read_config(p).get("arch") or "").startswith("qwen4") for ctx, p in found.items())


def resolve(s, model=None):
    """(run config path, context in tokens or None) that serves `model` (default: the active one) with the chosen
    context. If that context is not set up, the path is the one `derive_config` writes; where it cannot be made,
    the nearest context the model has."""
    model = model or s.get("active") or ""
    found, want = list_models(s.get("launch_dir")).get(model) or {}, s.get("context")
    if want in found:
        return found[want], want
    if want and can_derive(found):
        return os.path.join(s["launch_dir"], "%s-%s.json" % (model, context_label(want).lower())), want
    if not found:
        return os.path.join(s.get("launch_dir") or "", model + ".json"), None
    near = min(found, key=lambda c: abs((c or 0) - (want or 131072)))
    return found[near], near


def derive_config(s):
    """Writes the run config of the active model for the chosen context, from the nearest one it has: the same with
    another context and its own engine log. Returns its path, or "" if there was nothing to write."""
    path, ctx = resolve(s)
    if os.path.exists(path):
        return ""
    found = {c: p for c, p in (list_models(s.get("launch_dir")).get(s.get("active")) or {}).items() if c}
    if not found:
        return ""
    cfg = read_config(found[min(found, key=lambda c: abs(c - ctx))])
    for key in ("args", "user_args", "args_written", "args_derived"):       # Strata compares them: all alike
        args = cfg.get(key)
        if isinstance(args, list):
            cfg[key] = [str(ctx) if i and args[i - 1] in CONTEXT_FLAGS else a for i, a in enumerate(args)]
    cfg["log"] = path[:-5] + ".engine.log"
    write_json(path, cfg)
    return path


def contexts(s):
    """[(tokens, whether it is set up)] to choose from for the active model."""
    found = list_models(s.get("launch_dir")).get(s.get("active")) or {}
    more = STANDARD_CONTEXTS if can_derive(found) else ()
    return [(c, c in found) for c in sorted(set(c for c in found if c) | set(more))]


def name_of(s, model):
    return (s.get("names") or {}).get(model) or model


def strata_name(s, model):
    """The name Strata knows the model by ("model_name"), the same in all its contexts; "" if it has no config."""
    found = list_models(s.get("launch_dir")).get(model) or {}
    return next((read_config(p).get("model_name") for p in found.values()), "")


def model_named(s, name):
    """The id of the menu model that a client calls `name` (its name or its id, in any case), or None."""
    name = str(name or "").strip().lower()
    for form in (lambda m: name_of(s, m), lambda m: m):
        for m in s.get("models") or []:
            if name and form(m).lower() == name:
                return m
    return None


def bad_names(models, names):
    """The names that two models would share (or that are another model's id)."""
    seen, bad = {}, set()
    for m in models:
        for n in {m.lower(), (names.get(m) or m).lower()}:
            if seen.setdefault(n, m) != m:
                bad.add(n)
    return sorted(bad)
