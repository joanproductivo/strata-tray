"""Applies and takes out a unified diff (patches/*.patch) on files that may have moved a few lines. Only exact
matches count: if one hunk of a file does not fit, that file is not changed."""


def load(path):
    """[(file, [(line it starts at, old lines, new lines)])] of a diff, in its order."""
    with open(path, encoding="utf-8", newline="") as f:
        lines = f.read().replace("\r\n", "\n").split("\n")
    files, hunks, hunk = [], None, None
    for line in lines:
        if line.startswith("--- a/"):
            hunks, hunk = [], None
            files.append((line[6:], hunks))
        elif line.startswith("+++ b/") and hunk is None:
            continue
        elif line.startswith("@@ -") and hunks is not None:
            hunk = (int(line[4:].split(",")[0].split(" ")[0]), [], [])
            hunks.append(hunk)
        elif hunk is not None and line[:1] in (" ", "-", "+"):
            if line[0] != "+":
                hunk[1].append(line[1:])
            if line[0] != "-":
                hunk[2].append(line[1:])
    return files


def change(text, hunks, back=False):
    """`text` with the hunks applied (`back`: taken out), keeping its line endings. None if one does not fit."""
    nl = "\r\n" if "\r\n" in text else "\n"
    lines, at, shift = text.split(nl), 0, 0
    for start, old, new in hunks:
        if back:
            old, new = new, old
        near = start - 1 + shift
        fits = [i for i in range(at, len(lines) - len(old) + 1) if lines[i] == old[0] and lines[i:i + len(old)] == old]
        if not fits:
            return None
        i = min(fits, key=lambda x: abs(x - near))
        lines[i:i + len(old)] = new
        at, shift = i + len(new), i - (start - 1) + len(new) - len(old)
    return nl.join(lines)
