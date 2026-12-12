"""Optional local fix for Strata: the reasoning wrap-up of Qwen4-family models.

When a request hits the thinking budget (reasoning_budget_tokens), Strata closes the thinking with
"...answer.\\n</think>\\n\\n". The Qwen4 chat template writes past turns as "<think>R</think>C" with no line breaks,
so the next turn no longer matches what the engine has in memory and the whole conversation is read again. The fix
uses "...answer.</think>" for Qwen4, as proposed upstream (Niko1221/Strata pull request #8562, not merged when this
was written). Strata's own updates replace server.py: run it again after `strata update`, then restart the model.

Usage: python fixes.py status|apply|revert [path\\to\\strata.cmd]   (default: the one in the app's settings)
"""
import os, shutil, sys

import engine
import settings as S

ORIGINAL = 'text = (getattr(parser, "wrap_up", None) or REASONING_WRAP_UP.replace(THINK_END, self.think_end)) + opener + (force or "")'
PATCHED = [
    '# strata-tray fix (as Niko1221/Strata #8562): Qwen4 writes its history "<think>R</think>C" with no line breaks;',
    '# the generic wrap-up "\\n</think>\\n\\n" left tokens in the engine that the next turn does not repeat.',
    'text = (getattr(parser, "wrap_up", None)',
    '        or ("\\n\\nI have thought about this long enough; time to give my answer." + self.think_end if self.family == "qwen4"',
    '            else REASONING_WRAP_UP.replace(THINK_END, self.think_end))) + opener + (force or "")',
]
SIGNATURE = 'time to give my answer." + self.think_end if self.family == "qwen4"'   # this fix, or an earlier copy
UPSTREAM = ("qwen4_dialect.REASONING_WRAP_UP", "wrap_up_text")                    # Strata's own fix


def server_py(strata_cmd):
    return os.path.join(engine.strata_root(strata_cmd), "serve", "server.py")


def _read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def _write(path, text):
    tmp = path + ".strata-tray.tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    os.replace(tmp, path)


def status(strata_cmd):
    """"applied", "missing" (can be applied), "not_needed" (Strata has its own), "unknown" (the line changed:
    nothing is touched) or "absent" (no server.py there)."""
    p = server_py(strata_cmd)
    if not os.path.exists(p):
        return "absent"
    t = _read(p)
    if SIGNATURE in t:
        return "applied"
    if any(u in t for u in UPSTREAM):
        return "not_needed"
    lines = t.splitlines()
    return "missing" if sum(l.strip() == ORIGINAL for l in lines) == 1 else "unknown"


def apply(strata_cmd):
    if status(strata_cmd) != "missing":
        return False
    p = server_py(strata_cmd)
    t = _read(p)
    nl = "\r\n" if "\r\n" in t else "\n"
    lines = t.split(nl)
    i = next(n for n, l in enumerate(lines) if l.strip() == ORIGINAL)
    indent = lines[i][:len(lines[i]) - len(lines[i].lstrip())]
    shutil.copy2(p, p + ".strata-tray.orig")
    lines[i:i + 1] = [indent + l for l in PATCHED]
    _write(p, nl.join(lines))
    return True


def revert(strata_cmd):
    """Puts the original line back (this fix or an earlier copy of it, with the comment block above it that names
    #8562). Strata's own lines are never touched."""
    if status(strata_cmd) != "applied":
        return False
    p = server_py(strata_cmd)
    t = _read(p)
    nl = "\r\n" if "\r\n" in t else "\n"
    lines = t.split(nl)
    sig = next(n for n, l in enumerate(lines) if SIGNATURE in l)
    start = sig
    while start > 0 and not lines[start].lstrip().startswith("text = (getattr(parser"):
        start -= 1
    end = sig
    while end < len(lines) - 1 and not lines[end].rstrip().endswith('+ opener + (force or "")'):
        end += 1
    top = start
    while top > 0 and lines[top - 1].lstrip().startswith("#"):
        top -= 1
    start = next((n for n in range(top, start) if "8562" in lines[n]), start)
    indent = lines[start][:len(lines[start]) - len(lines[start].lstrip())]
    lines[start:end + 1] = [indent + ORIGINAL]
    _write(p, nl.join(lines))
    return True


def main():
    what = sys.argv[1] if len(sys.argv) > 1 else "status"
    cmd = sys.argv[2] if len(sys.argv) > 2 else S.load().get("strata_cmd", "")
    if what not in ("status", "apply", "revert") or not cmd:
        print(__doc__)
        return 2
    if what == "status":
        print(status(cmd))
        return 0
    done = apply(cmd) if what == "apply" else revert(cmd)
    print(("done: restart the model to use it" if done else "nothing done") + " (now: %s)" % status(cmd))
    return 0


if __name__ == "__main__":
    sys.exit(main())
