"""Optional local fixes for Strata (all for Qwen4-family models). The first two change one line of one file of Strata:

wrap_up     When a request hits the thinking budget (reasoning_budget_tokens), Strata closes the thinking with
            "...answer.\\n</think>\\n\\n". The Qwen4 chat template writes past turns as "<think>R</think>C" with no
            line breaks, so the next turn no longer matches what the engine has in memory and the whole conversation
            is read again. The fix uses "...answer.</think>" for Qwen4, as proposed upstream (Niko1221/Strata pull
            request #8562, not merged when this was written).
ram_budget  The Qwen4 engine takes `--ram-budget-mib` (how much RAM it may pin for the model), but `strata serve`
            leaves it out because it is not in its list of flags. On a PC with little RAM the engine may then not
            start ("could not pin RAM"). The fix adds it to that list; it does nothing without the flag in the run
            config ("user_args").
reuse       The Qwen4 engine continues a conversation only if the new prompt starts with the very tokens it holds. The
            server gets the last answer back as text and splits it into tokens again: when the model wrote a word in
            other pieces, or the client reordered or dropped something, they differ and the whole conversation is read
            again. The fix is Strata's pull request #9262 (not merged when this was written), in patches/reuse.patch:
            the server puts the engine's own tokens back when the answer is the same. It is switched on by
            STRATA_QWEN4_REUSE=1, which engine.start sets while the fix is chosen.

Strata's own updates bring a new version without them. The app puts back the fixes that were applied with it (the "fixes"
setting) the next time it starts a model.

Usage: python fixes.py [status | apply NAME | revert NAME]       NAME: wrap_up, ram_budget or reuse
"""
import os, shutil, sys

import patch
import settings as S

NAMES = ("wrap_up", "ram_budget", "reuse")

# ---- wrap_up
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

# ---- ram_budget
ANCHOR = 'STRATA_SERVE_FLAGS["--ram-reserve-mib"] = 1'
ADDED = 'STRATA_SERVE_FLAGS["--ram-budget-mib"] = 1'
ADDED_WHY = "# strata-tray fix: without this line `strata serve` leaves out --ram-budget-mib"

# ---- reuse
REUSE = os.path.join(S.HERE, "patches", "reuse.patch")
REUSE_ENV = "STRATA_QWEN4_REUSE"                                   # its switch, also in Strata's own version
REUSE_MARK = "# strata-tray fix: Niko1221/Strata pull request #9262"


def target(strata_cmd, name):
    """The file of Strata that the fix changes (reuse: the main one of three)."""
    where = ("strata_control", "qwen4_family.py") if name == "ram_budget" else ("serve", "server.py")
    return os.path.join(S.strata_root(strata_cmd), *where)


def _read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def _write(path, text):
    tmp = path + ".strata-tray.tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    os.replace(tmp, path)


def _keep(path):
    """Keeps Strata's own file, as it was before the first fix."""
    if not os.path.exists(path + ".strata-tray.orig"):
        shutil.copy2(path, path + ".strata-tray.orig")


def _reuse_files(strata_cmd):
    """[(path, text, text without the fix, text with it)] of its files; the last two are None when they cannot be
    made: without it if the file does not have it, with it if it has it already, both if its code changed."""
    out = []
    for name, hunks in patch.load(REUSE):
        p = os.path.join(S.strata_root(strata_cmd), *name.split("/"))
        t = _read(p) if os.path.exists(p) else ""
        out.append((p, t, patch.change(t, hunks, back=True), patch.change(t, hunks)))
    return out


def status(strata_cmd, name):
    """"applied", "missing" (can be applied), "not_needed" (Strata has its own), "unknown" (the code changed:
    nothing is touched) or "absent" (the file is not there)."""
    p = target(strata_cmd, name)
    if not os.path.exists(p):
        return "absent"
    t = _read(p)
    if name == "reuse":
        if REUSE_ENV in t and REUSE_MARK not in t:
            return "not_needed"
        files = _reuse_files(strata_cmd)
        if any(old is None and new is None for _, _, old, new in files):
            return "unknown"
        return "applied" if all(old is not None for _, _, old, _ in files) else "missing"
    lines = [line.strip() for line in t.splitlines()]
    if name == "wrap_up":
        if SIGNATURE in t:
            return "applied"
        if any(u in t for u in UPSTREAM):
            return "not_needed"
        return "missing" if lines.count(ORIGINAL) == 1 else "unknown"
    if ADDED in lines:
        return "applied"
    if any('"--ram-budget-mib"' in line and not line.startswith("#") for line in lines):
        return "not_needed"
    return "missing" if lines.count(ANCHOR) == 1 else "unknown"


def apply(strata_cmd, name):
    if status(strata_cmd, name) != "missing":
        return False
    if name == "reuse":
        for p, _, _, new in _reuse_files(strata_cmd):
            if new is not None:                 # (None: a try that was cut short had already changed it)
                _keep(p)
                _write(p, new)
        return True
    p = target(strata_cmd, name)
    t = _read(p)
    nl = "\r\n" if "\r\n" in t else "\n"
    lines = t.split(nl)
    old = ORIGINAL if name == "wrap_up" else ANCHOR
    i = next(n for n, line in enumerate(lines) if line.strip() == old)
    indent = lines[i][:len(lines[i]) - len(lines[i].lstrip())]
    new = PATCHED if name == "wrap_up" else [ANCHOR, ADDED_WHY, ADDED]
    _keep(p)
    lines[i:i + 1] = [indent + line for line in new]
    _write(p, nl.join(lines))
    return True


def _wrap_up_block(lines):
    """(first, last, what goes there) of the wrap_up fix: this one or an earlier copy of it, with the comment block
    above it that names #8562."""
    sig = next(n for n, line in enumerate(lines) if SIGNATURE in line)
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
    return start, end, [lines[start][:len(lines[start]) - len(lines[start].lstrip())] + ORIGINAL]


def _ram_budget_block(lines):
    """The same for ram_budget: the added line and, if they come right after the anchor, the comments above it."""
    end = next(n for n, line in enumerate(lines) if line.strip() == ADDED)
    top = end
    while top > 0 and lines[top - 1].lstrip().startswith("#"):
        top -= 1
    return (top if top > 0 and lines[top - 1].strip() == ANCHOR else end), end, []


def revert(strata_cmd, name):
    """Takes the fix out and nothing else. Strata's own lines are never touched."""
    if status(strata_cmd, name) != "applied":
        return False
    if name == "reuse":
        for p, _, old, _ in reversed(_reuse_files(strata_cmd)):
            _write(p, old)
        return True
    p = target(strata_cmd, name)
    t = _read(p)
    nl = "\r\n" if "\r\n" in t else "\n"
    lines = t.split(nl)
    start, end, back = (_wrap_up_block if name == "wrap_up" else _ram_budget_block)(lines)
    lines[start:end + 1] = back
    _write(p, nl.join(lines))
    return True


def turn(name, on):
    """Applies or removes a fix in the app's Strata and remembers the choice. Returns whether the file changed."""
    s = S.load()
    done = (apply if on else revert)(s.get("strata_cmd") or "", name)
    keep = on and status(s.get("strata_cmd") or "", name) == "applied"
    s["fixes"] = [n for n in NAMES if (keep if n == name else n in s["fixes"])]
    S.save(s)
    return done


def put_back(s):
    """Applies again the chosen fixes that a Strata update took out. Returns [(name, what happened)] of the ones
    that changed or cannot be applied: "applied" (put back now), "unknown", "absent" or the error."""
    out = []
    for name in [n for n in NAMES if n in s["fixes"]]:
        try:
            st = status(s["strata_cmd"], name)
            if st == "missing":
                apply(s["strata_cmd"], name)
                st = status(s["strata_cmd"], name)
            elif st in ("applied", "not_needed"):
                continue
        except (OSError, ValueError) as e:
            st = str(e)
        out.append((name, st))
    return out


def main():
    what, names = (sys.argv[1:2] or ["status"])[0], sys.argv[2:]
    if what not in ("status", "apply", "revert") or (what != "status" and (len(names) != 1 or names[0] not in NAMES)):
        print(__doc__)
        return 2
    if what != "status":
        print("done: restart the model to use it" if turn(names[0], what == "apply") else "nothing done")
    for name in NAMES:
        print("%-11s %s" % (name, status(S.load().get("strata_cmd") or "", name)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
