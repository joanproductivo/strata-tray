"""Start, stop and check the Strata server of the active model. Standard library only.

The address, port and API key are passed when the server starts (`strata serve --host --port`, STRATA_API_KEY), so
the app never rewrites them in Strata's run config. The run config is only written for the fine-tuning settings the
person set explicitly in the app (everything else stays as Strata wrote it), and created for a context that the
model does not have yet (settings.derive_config)."""
import ctypes, glob, http.client, json, os, shutil, socket, subprocess, threading, time, urllib.error, urllib.request
from ctypes import wintypes

import fixes
import settings as S
from i18n import T

NO_WINDOW = 0x08000000
NEW_GROUP = 0x00000200
READY = os.path.join(S.DATA, "ready.json")
LAST_START = os.path.join(S.DATA, "last-start.log")
PIDFILE = os.path.join(S.DATA, "engine.pid")
START_TIMEOUT_S = 300
SYSTEM32 = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")
POWERSHELL = os.path.join(SYSTEM32, "WindowsPowerShell", "v1.0", "powershell.exe")
STOPPED = os.path.join(S.DATA, "stopped")
LOAD_FAILED = os.path.join(S.DATA, "load-failed.txt")
CRASH_LOGS = 5                   # outputs of servers that ended on their own that are kept
CANCEL = threading.Event()       # set by Stop: a start (or the wait for the address) gives up. The tray clears it


# ---- Stop and crashes -------------------------------------------------------------------------------------------
def set_stopped(on):
    """Stop was pressed: until the person presses Start (or opens the app again) no request starts the model. A
    file, so that the proxy sees it too."""
    if on:
        S.write_text(STOPPED, "")
    elif os.path.exists(STOPPED):
        os.remove(STOPPED)


def stopped_by_hand():
    return os.path.exists(STOPPED)


def cancelled():
    """Whether a start has to give up: also the ones of the proxy, which is another process."""
    return CANCEL.is_set() or stopped_by_hand()


def new_session():
    """When the tray opens: forgets a Stop, and a server that ended while nobody was looking (the PC was turned off
    with the model loaded)."""
    set_stopped(False)
    pid, born = _saved()
    if pid and created(pid) != born:
        os.remove(PIDFILE)


def check_crash():
    """If the server this app started is gone and nobody stopped it: keeps its output (the next start writes over
    last-start.log) and returns the path, data\\crash-<time>.log. Otherwise "". Call it with SwitchLock held: stop()
    takes PIDFILE away before it lets go."""
    pid, born = _saved()
    if not pid or born is None or created(pid) == born:
        return ""
    os.remove(PIDFILE)
    kept = os.path.join(S.DATA, time.strftime("crash-%Y%m%d-%H%M%S.log"))
    try:
        shutil.copyfile(LAST_START, kept)
        for old in crashes()[:-CRASH_LOGS]:
            os.remove(old)
    except OSError:
        pass                    # a full disk: it is a crash all the same
    return kept


def crashes():
    """The paths of the kept outputs, the oldest first."""
    return sorted(glob.glob(os.path.join(glob.escape(S.DATA), "crash-*.log")))


def load_failure():
    """(when, why) of the last load for a request that failed; the proxy writes it. (0, "") if there is none."""
    try:
        with open(LOAD_FAILED, encoding="utf-8") as f:
            return os.path.getmtime(LOAD_FAILED), f.read()
    except (OSError, ValueError):
        return 0, ""


# ---- the run config: what the app wants in it ---------------------------------------------------------------
def desired(s, cfg):
    """{key: value} the app wants in the run config `cfg`, from the settings that are not None.
    The one source for writing (apply_config) and checking (check_config)."""
    d = {}
    if s.get("reasoning_budget") is not None:
        d["reasoning_budget_tokens"] = int(s["reasoning_budget"])
    if s.get("idle_unload_s") is not None:
        d["idle_unload_s"] = int(s["idle_unload_s"])
    if s.get("loop_recovery") is not None:
        d["reasoning_loop_recovery"] = s["loop_recovery"]
    samp = {k: f(s[k]) for k, f in (("temperature", float), ("top_p", float), ("top_k", int)) if s.get(k) is not None}
    if samp:
        d["sampling"] = dict(cfg.get("sampling") or {}, **samp)       # merged: min_p, penalties... are kept
    if s.get("effort") is not None and str(cfg.get("arch") or "").startswith("qwen4"):
        switch = "off" if s["effort"] == "off" else "on"              # strata_control/qwen4_family.effort_keys
        d.update({"effort": s["effort"], "thinking": switch, "ui_thinking_written": switch})
    return d


def check_config(s, path):
    """[(key, value in the run config, value wanted, ok)] for what the app sets; None if the config is missing."""
    cfg = S.read_config(path)
    if not cfg:
        return None
    return [(k, cfg.get(k), v, cfg.get(k) == v) for k, v in desired(s, cfg).items()]


def apply_config(s, path):
    """Writes the wanted values. Returns (changed, message). Backs up the original once (.strata-tray.bak)."""
    bad = S.validate(s)
    if bad:
        return False, T("bad_values", keys=", ".join(bad))
    cfg = S.read_config(path)
    if not cfg:
        return False, T("no_config", path=path)
    changes = {k: v for k, v in desired(s, cfg).items() if cfg.get(k) != v}
    if not changes:
        return False, ""
    if not os.path.exists(path + ".strata-tray.bak"):
        shutil.copy2(path, path + ".strata-tray.bak")
    cfg.update(changes)
    S.write_json(path, cfg)
    return True, T("config_updated", keys=", ".join(sorted(changes)))


# ---- reaching the server --------------------------------------------------------------------------------------
def reach(host):
    """The address a client on this PC uses for a server listening on `host`."""
    return "127.0.0.1" if host in ("", "0.0.0.0") else "::1" if host == "::" else host


def port_open(host, port, wait=2):
    try:
        with socket.create_connection((reach(host), int(port)), timeout=wait):
            return True
    except OSError:
        return False


def base_url(s):
    return "http://%s:%s" % (reach(s["listen"]), s["port"])


def get_json(s, path, body=None, wait=5):
    """The JSON a request with the app's key gets from the Strata server. Raises if it does not answer it."""
    req = urllib.request.Request(base_url(s) + path, data=json.dumps(body).encode("utf-8") if body else None,
                                 headers={"Content-Type": "application/json",
                                          "Authorization": "Bearer " + S.read_key(s)})
    with urllib.request.urlopen(req, timeout=wait) as r:
        return json.loads(r.read().decode("utf-8"))


def probe(s, wait=5):
    """(what is on the model's port, Strata's /metrics or None). What: "closed", "strata", "other" (a program that
    does not answer like Strata) or "silent" (no answer in time: it can be Strata, busy)."""
    if not port_open(s["listen"], s["port"]):
        return "closed", None
    try:
        m = get_json(s, "/metrics", wait=wait)
        return ("strata", m) if isinstance(m, dict) and "live" in m else ("other", None)
    except urllib.error.HTTPError as e:
        return ("strata" if e.code == 401 else "other"), None       # 401: Strata, started with another key
    except (TimeoutError, urllib.error.URLError) as e:
        late = isinstance(e, TimeoutError) or isinstance(e.reason, TimeoutError)
        return ("silent" if late else "other"), None
    except (OSError, ValueError, http.client.HTTPException):
        return "other", None


def metrics(s, wait=5):
    return probe(s, wait)[1]


# ---- processes --------------------------------------------------------------------------------------------------
def run(args, wait=60, env=None, encoding=None):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=wait, creationflags=NO_WINDOW,
                           errors="replace", env=env, encoding=encoding)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except (OSError, subprocess.TimeoutExpired) as e:
        return -1, str(e)


def ps(script, wait=60):
    # PowerShell writes in the console's code page: paths with accents would come back changed
    return run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command",
                "[Console]::OutputEncoding = New-Object Text.UTF8Encoding $false; " + script], wait, encoding="utf-8")


def ps_quote(text):
    """A PowerShell single-quoted string. PowerShell also takes the typographic quotes as quotes."""
    text = str(text)
    for q in ("'", "\u2018", "\u2019", "\u201a", "\u201b"):
        text = text.replace(q, q + q)
    return "'" + text + "'"


def strata(strata_cmd, *args):
    """(command, environment) to run `strata <args>` with the Python strata.cmd itself would use (the order is
    in its header), without going through cmd.exe: no quoting problems with &, ^ or % in paths."""
    root = S.strata_root(strata_cmd)
    env = dict(os.environ, PYTHONUTF8="1")
    env.pop("STRATA_API_KEY", None)
    bundled = os.path.join(root, "python", "python.exe")
    venv = os.path.join(root, ".venv", "Scripts", "python.exe")
    if env.get("STRATA_PYTHON") and root == S.launcher_root(strata_cmd):
        py = [env["STRATA_PYTHON"]]             # always wins, like in strata.cmd: if it does not exist, it fails
    elif os.path.exists(bundled):
        py = [bundled]
        env["PYTHONNOUSERSITE"] = "1"
        env.pop("PYTHONHOME", None)
        env.pop("PYTHONPATH", None)
    elif os.path.exists(venv):
        py = [venv]
    else:
        py = [shutil.which("py"), "-3"] if shutil.which("py") else [shutil.which("python") or "python"]
    return py + [os.path.join(root, "strata.py")] + [str(a) for a in args], env


_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.OpenProcess.restype = wintypes.HANDLE
_k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
_k32.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
_k32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
_k32.CloseHandle.argtypes = (wintypes.HANDLE,)
_k32.LocalFree.argtypes = (ctypes.c_void_p,)
_shell32 = ctypes.WinDLL("shell32")
_shell32.CommandLineToArgvW.argtypes = (wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int))


def created(pid):
    """Creation time of the running process `pid` (an opaque number), or None if no such process runs.
    With the PID it identifies one process: Windows reuses PIDs, never the pair."""
    h = _k32.OpenProcess(0x1000, False, int(pid))         # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return None
    try:
        times = [wintypes.FILETIME() for _ in range(4)]
        code = wintypes.DWORD()
        if not _k32.GetProcessTimes(h, *[ctypes.byref(x) for x in times]) or \
                not _k32.GetExitCodeProcess(h, ctypes.byref(code)) or code.value != 259:     # STILL_ACTIVE
            return None
        return (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
    finally:
        _k32.CloseHandle(h)


def listeners(port):
    """[(pid, command line)] of the processes listening on `port` (IPv4 and IPv6). The command line is "" when
    Windows does not show it (another user's or a system process)."""
    code, out = ps("Get-NetTCPConnection -State Listen -LocalPort %d -ErrorAction SilentlyContinue | "
                   "Select-Object -ExpandProperty OwningProcess -Unique | ForEach-Object { "
                   "$c = (Get-CimInstance Win32_Process -Filter \"ProcessId=$_\").CommandLine; \"$_`t$c\" }"
                   % int(port), 30)
    found = []
    for line in out.splitlines():
        pid, _, cmd = line.partition("\t")
        if pid.strip().isdigit() and int(pid) not in (0, os.getpid()):
            found.append((int(pid), cmd.strip()))
    return found


def kill_tree(pid):
    run([os.path.join(SYSTEM32, "taskkill.exe"), "/PID", str(int(pid)), "/T", "/F"], 30)


def _saved():
    try:
        with open(PIDFILE, encoding="utf-8") as f:
            d = json.load(f)
        return int(d["pid"]), d["created"]
    except (OSError, ValueError, KeyError, TypeError):
        return None, None


def is_strata(cmd, strata_cmd):
    """True if the command line `cmd` is a Strata server: a program or script of the Strata installation among its
    first arguments, or `strata.py serve` of another one. The word "strata" in a path is not enough."""
    _shell32.CommandLineToArgvW.restype = ctypes.POINTER(wintypes.LPWSTR)
    n = ctypes.c_int()
    argv = _shell32.CommandLineToArgvW(cmd, ctypes.byref(n)) if cmd.strip() else None
    if not argv:
        return False
    args = [argv[i] for i in range(n.value)]
    _k32.LocalFree(argv)
    if any(os.path.basename(a).lower() == "strata.py" and b == "serve" for a, b in zip(args, args[1:])):
        return True
    if not strata_cmd or not os.path.exists(strata_cmd):
        return False
    root = S.strata_root(strata_cmd)            # \\current is a link to the version's folder: both count
    old = S.launcher_root(strata_cmd)           # (a server from before a Strata update runs from there)
    roots = {os.path.normcase(os.path.join(r, "")) for r in (root, os.path.realpath(root), old, os.path.realpath(old))}
    return any(os.path.normcase(os.path.normpath(a)).startswith(tuple(roots)) for a in args[:3] if os.path.isabs(a))


def program_name(cmd):
    """The program name of a command line, for messages."""
    first = cmd.split('"')[1] if cmd.startswith('"') else cmd.split(" ")[0]
    return os.path.basename(first) or "?"


def stop(s):
    """Stops the server this app started for the active model: the process tree it launched (also while the model
    is still loading and nothing listens yet), a `strata launch` of the same run config, and a Strata server that
    listens on the model's port. Another program on that port is left alone. Returns [(pid, command line)] of
    what still listens there (empty = the port is free)."""
    pid, born = _saved()
    mine = bool(pid) and born is not None and created(pid) == born
    if mine:
        kill_tree(pid)
    if s.get("strata_cmd") and s.get("active") and os.path.exists(s["strata_cmd"]):
        name = os.path.splitext(os.path.basename(S.resolve(s)[0]))[0]
        cmd, env = strata(s["strata_cmd"], "launch", "--stop", "--preset", name)
        run(cmd, 200, env)      # Strata gives itself up to 180 s
    killed = [p for p, cmd in listeners(s["port"]) if is_strata(cmd, s.get("strata_cmd"))]
    for p in killed:
        kill_tree(p)
    if mine or killed:
        t0 = time.time()
        while time.time() - t0 < 30:
            if not port_open(s["listen"], s["port"], 1) and not (mine and created(pid) == born):
                break
            time.sleep(1)
        time.sleep(2)          # the driver gives back the pinned memory a moment after the process ends
    try:
        os.remove(PIDFILE)
    except OSError:
        pass
    return listeners(s["port"]) if port_open(s["listen"], s["port"], 1) else []


class SwitchLock:
    """Windows named mutex shared by the tray and the proxy: one start, stop or model switch at a time.
    Recursive for the thread that holds it (a switch calls stop and start)."""
    NAME = "Local\\StrataTraySwitch"

    def __init__(self, wait_s=900):
        self.wait_ms = int(wait_s * 1000)

    def __enter__(self):
        k = ctypes.windll.kernel32
        k.CreateMutexW.restype = ctypes.c_void_p
        self.h = k.CreateMutexW(None, False, self.NAME)
        self.mine = k.WaitForSingleObject(ctypes.c_void_p(self.h), self.wait_ms) in (0, 0x80)   # OBJECT_0, ABANDONED
        return self.mine

    def __exit__(self, *exc):
        k = ctypes.windll.kernel32
        if self.mine:
            k.ReleaseMutex(ctypes.c_void_p(self.h))
        k.CloseHandle(ctypes.c_void_p(self.h))

    @classmethod
    def busy(cls):
        with cls(0) as mine:
            return not mine


def _log_says(log, since, text):
    try:
        with open(log, "rb") as f:
            f.seek(since)
            return text.encode() in f.read()
    except (OSError, TypeError):
        return False


def hint_from_log():
    """The most useful line of the last start's output."""
    try:
        with open(LAST_START, encoding="utf-8", errors="replace") as f:
            lines = [line.strip() for line in f if line.strip()]
    except OSError:
        return ""
    for line in reversed(lines):
        if any(x in line.lower() for x in ("error", "could not", "failed", "exception", "traceback", "denied")):
            return line[:200]
    return lines[-1][:200] if lines else ""


def start(s, say=lambda text: None):
    """Starts the active model with the chosen context. Returns (ok, message). The tray's Stop ends it
    (see cancelled)."""
    with SwitchLock() as mine:
        if not mine:
            return False, T("busy")
        check_crash()
        if not os.path.exists(s.get("strata_cmd") or ""):
            return False, T("no_strata")
        bad = S.validate(s)
        if bad:
            return False, T("bad_values", keys=", ".join(bad))
        try:
            key = S.read_key(s, strict=True)
        except (OSError, ValueError) as e:
            return False, T("key_unreadable", path=S.key_file(s), err=e)
        if key and not S.key_ok_for_strata(key):
            return False, T("bad_key")
        if not key and not S.is_local(s["listen"]):
            return False, T("no_key")
        try:
            S.derive_config(s)
            path, ctx = S.resolve(s)
            cfg = S.read_config(path)
            if not cfg or S.config_context(cfg) != ctx:         # missing, broken, or edited to another context
                return False, T("no_config", path=path)
            _, msg = apply_config(s, path)
        except OSError as e:
            return False, T("not_saved", err=e)
        if msg:
            say(msg)
        lost = "".join("\n" + T("fix_lost", name=T("fix_name_" + n),
                                state=T("fix_" + st) if st in ("unknown", "absent") else st)
                       for n, st in fixes.put_back(s) if st != "applied")
        engine_log = S.read_config(path).get("log")
        retries = int(s["retries"])
        for attempt in range(1, retries + 1):
            busy = stop(s)
            if busy:
                return False, T("port_busy", port=s["port"], who=", ".join(program_name(c) for _, c in busy))
            if cancelled():
                return False, T("cancelled")
            try:
                os.remove(READY)
            except OSError:
                pass
            os.makedirs(S.DATA, exist_ok=True)
            since = os.path.getsize(engine_log) if engine_log and os.path.exists(engine_log) else 0
            cmd, env = strata(s["strata_cmd"], "serve", "--config", path, "--host", s["listen"],
                              "--port", int(s["port"]), "--ready-file", READY)
            if key:
                env["STRATA_API_KEY"] = key
            if "reuse" in s["fixes"]:
                env[fixes.REUSE_ENV] = "1"
            try:
                with open(LAST_START, "w", encoding="utf-8", errors="replace") as out:
                    p = subprocess.Popen(cmd, creationflags=NO_WINDOW | NEW_GROUP, env=env,
                                         stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
            except OSError as e:
                return False, T("not_started", n=attempt, hint=str(e))
            S.write_json(PIDFILE, {"pid": p.pid, "created": created(p.pid)})
            say(T("attempt", n=attempt, of=retries))
            t0, pinned = time.time(), False
            while time.time() - t0 < START_TIMEOUT_S and not cancelled():
                if os.path.exists(READY) and os.path.getsize(READY) > 0:
                    return True, T("ready_in", s=time.time() - t0) + lost
                if p.poll() is not None:
                    break
                if _log_says(engine_log, since, "could not pin RAM"):
                    pinned = True          # the engine hangs when the driver cannot pin its RAM: retry now
                    break
                time.sleep(0.5)
            if cancelled():
                stop(s)
                return False, T("cancelled")
            say(T("attempt_failed", n=attempt) + (" (could not pin RAM)" if pinned else ""))
        stop(s)
        return False, T("not_started", n=retries, hint=hint_from_log()) + lost


def switch(choice, say=lambda text: None):
    """Serves another model or another context: `choice` is {"active": model} or {"context": tokens}. Stops the
    current one if it is different, saves the choice and starts."""
    with SwitchLock() as mine:
        if not mine:
            return False, T("busy")
        s = S.load()
        if dict(s, **choice) == s and port_open(s["listen"], s["port"]):
            return True, T("already_loaded")
        check_crash()
        stop(s)                                 # it can take minutes: the settings may have changed meanwhile
        new = dict(S.load(), **choice)
        S.save(new)
        return start(new, say)


def wait_ip(ip, limit=180):
    """Waits until `ip` is an address of this PC (a VPN such as Tailscale comes up after the login). False if it
    does not appear in `limit` seconds or Stop is pressed."""
    if reach(ip) in ("127.0.0.1", "::1"):
        return True
    end = time.time() + limit
    while True:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.bind((ip, 0))
            return True
        except OSError:
            left = end - time.time()
            if left <= 0 or CANCEL.wait(min(3, left)):
                return False


def keepalive(s, stop_event):
    """A one-token request every `keepalive_min` minutes, so an idle server is never left cold."""
    while not stop_event.wait(max(1, int(s.get("keepalive_min") or 0)) * 60):
        if int(s.get("keepalive_min") or 0) <= 0:
            return
        try:
            get_json(s, "/v1/chat/completions", {"model": "strata", "max_tokens": 1,
                                                  "messages": [{"role": "user", "content": "."}]}, wait=120)
        except Exception:
            pass                # stopped or busy: the next one will do


DESKTOP_GPU = {"explorer.exe", "dwm.exe", "textinputhost.exe", "shellexperiencehost.exe", "searchhost.exe",
               "startmenuexperiencehost.exe", "phoneexperiencehost.exe"}


def gpu_others():
    """Other programs with a context on an NVIDIA card (they leave less video memory for the model)."""
    code, out = run(["nvidia-smi", "--query-compute-apps=pid,process_name", "--format=csv,noheader"], 20)
    names = set()
    if code == 0:
        for line in out.splitlines():
            name = os.path.basename(line.split(",")[-1].strip())
            if name and not name.lower().startswith("strata") and name.lower() not in DESKTOP_GPU:
                names.add(name)
    return sorted(names)
