"""Windows bits: this PC's addresses, shortcuts (Start menu, desktop, login) and the proxy watchdog."""
import ipaddress, os, socket, subprocess, sys

import engine
import settings as S
from i18n import T

PROXY_PY = os.path.join(S.HERE, "proxy.py")
PROXY_INFO = os.path.join(S.DATA, "proxy.json")       # the running proxy: {"pid", "build"}
APP_PY = os.path.join(S.HERE, "app.py")
ICON = os.path.join(S.DATA, "icon.ico")
NAME = "Strata Tray"
DETACHED = 0x00000008


def local_ipv4():
    """[(address, kind)] of this PC, kind = "tailscale" (100.64.0.0/10), "lan" or "loopback"."""
    found = {"127.0.0.1"}
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.add(info[4][0])
    except OSError:
        pass
    out = []
    for ip in sorted(found, key=lambda x: tuple(int(p) for p in x.split("."))):
        a = ipaddress.ip_address(ip)
        kind = ("loopback" if a.is_loopback else
                "tailscale" if a in ipaddress.ip_network("100.64.0.0/10") else "lan")
        out.append((ip, kind))
    return out


def address_options():
    """[(label, address)] for the "Listen on" lists of Setup and Settings."""
    names = {"loopback": " (" + T("this_pc") + ")", "tailscale": " (Tailscale)", "lan": ""}
    return [(ip + names[kind], ip) for ip, kind in local_ipv4()] + [("0.0.0.0 (" + T("all_networks") + ")", "0.0.0.0")]


def client_url(s):
    """The address clients use: the proxy's when it is on; for 0.0.0.0, this PC's first network address."""
    host = s["listen"]
    if host in ("", "0.0.0.0"):
        lan = [ip for ip, kind in local_ipv4() if kind != "loopback"]
        host = lan[0] if lan else "127.0.0.1"
    return "http://%s:%s/v1" % (host, s["proxy_port"] if s.get("proxy") else s["port"])


def pythonw():
    exe = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return exe if os.path.exists(exe) else sys.executable


def shortcut(folder, on):
    """Creates or removes the "Strata Tray" shortcut in a special folder: Programs, Desktop or Startup."""
    q = engine.ps_quote
    if on:
        import icon
        icon.write_ico(ICON)
        script = ("$d = [Environment]::GetFolderPath(%s); $w = New-Object -ComObject WScript.Shell; "
                  "$s = $w.CreateShortcut((Join-Path $d %s)); $s.TargetPath = %s; $s.Arguments = %s; "
                  "$s.WorkingDirectory = %s; $s.IconLocation = %s; $s.Description = %s; $s.Save()"
                  % (q(folder), q(NAME + ".lnk"), q(pythonw()), q('"%s"' % APP_PY), q(S.HERE),
                     q(ICON + ",0"), q(NAME)))
    else:
        script = ("$p = Join-Path ([Environment]::GetFolderPath(%s)) %s; "
                  "if (Test-Path -LiteralPath $p) { Remove-Item -LiteralPath $p }" % (q(folder), q(NAME + ".lnk")))
    return engine.ps(script)[0] == 0


def has_shortcut(folder):
    _, out = engine.ps("Test-Path -LiteralPath (Join-Path ([Environment]::GetFolderPath(%s)) %s)"
                       % (engine.ps_quote(folder), engine.ps_quote(NAME + ".lnk")), 30)
    return out.strip().lower() == "true"


# ---- proxy watchdog --------------------------------------------------------------------------------------------
def proxy_processes():
    """[(pid, seconds alive)] of the python processes running this folder's proxy.py (test runs with --target
    are left out)."""
    script = ("Get-CimInstance Win32_Process -Filter \"name like 'python%%'\" | Where-Object { $_.CommandLine -and "
              "$_.CommandLine.Contains(%s) -and -not $_.CommandLine.Contains('--target') } | ForEach-Object { "
              "'{0} {1}' -f $_.ProcessId, [int]((Get-Date) - $_.CreationDate).TotalSeconds }"
              % engine.ps_quote(PROXY_PY))
    _, out = engine.ps(script, 30)
    return [tuple(int(x) for x in line.split()) for line in out.splitlines()
            if len(line.split()) == 2 and all(x.isdigit() for x in line.split())]


def close_proxies(pids=None):
    """Closes the app's proxy processes (/F without /T: after a model switch the Strata server is a child of the
    proxy and must survive)."""
    for pid in pids if pids is not None else [p for p, _age in proxy_processes()]:
        engine.run([os.path.join(engine.SYSTEM32, "taskkill.exe"), "/PID", str(pid), "/F"], 20)


def launch_proxy():
    subprocess.Popen([pythonw(), PROXY_PY], cwd=S.HERE, close_fds=True,
                     creationflags=engine.NO_WINDOW | DETACHED | engine.NEW_GROUP,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def proxy_is_old(build):
    """Whether the proxy that runs is of other code than `build`: the app was updated, and quitting the tray leaves
    the proxy working."""
    pids, info = [pid for pid, _age in proxy_processes()], S.read_config(PROXY_INFO)
    return bool(pids) and not (info.get("pid") in pids and info.get("build") == build)


def watch_proxy(s):
    """"off", "alive", "no_key" (it would refuse to start), "waiting" (one is starting or waiting for its address)
    or "relaunched".
    A proxy alive for over 2 minutes that does not listen although its address exists is taken as hung."""
    if not s.get("proxy"):
        return "off"
    if engine.port_open(s["listen"], s["proxy_port"]):
        return "alive"
    if not S.read_key(s) and not S.is_local(s["listen"]):
        return "no_key"
    procs = proxy_processes()
    ip_ready = engine.wait_ip(s["listen"], 0.1)
    hung = [pid for pid, age in procs if age > 120 and ip_ready]
    if procs and not hung:
        return "waiting"
    close_proxies(hung)
    launch_proxy()
    return "relaunched"
