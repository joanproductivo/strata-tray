"""The proxy's memory of answers: each assistant turn as the engine generated it, to put it back when a client
returns it changed (see proxy.py)."""
import collections, hashlib, json, threading


def calls(tcs):
    """[(name, arguments)] of a tool_calls list, arguments stripped. Some clients send them as an object."""
    out = []
    for tc in tcs if isinstance(tcs, list) else []:
        f = tc.get("function") if isinstance(tc, dict) else None
        f = f if isinstance(f, dict) else {}
        a = f.get("arguments")
        if not isinstance(a, str):
            a = "" if a is None else json.dumps(a, ensure_ascii=False, sort_keys=True)
        out.append((str(f.get("name") or ""), a.strip()))
    return out


def empty(content):
    return content is None or content == "" or content == []


def turn_key(content, tcs):
    """Key of an assistant turn: its text and the NAMES of its tool calls (not the arguments: clients send them
    back rewritten; the key also carries the fingerprint of the whole conversation before it)."""
    if empty(content):
        content = ""
    t = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False, sort_keys=True)
    return hashlib.sha1(json.dumps([(t or "").strip(), [n for n, _ in calls(tcs)]],
                                   ensure_ascii=False).encode("utf-8", "surrogatepass")).hexdigest()


def step(m):
    """What identifies a message for the conversation fingerprint: role, text and calls (no reasoning, no ids:
    clients drop or change them)."""
    if not isinstance(m, dict):
        return json.dumps(["?", str(m)]).encode("utf-8")
    c = "" if empty(m.get("content")) else m.get("content")
    c = c.strip() if isinstance(c, str) else json.dumps(c, ensure_ascii=False, sort_keys=True)
    t = json.dumps([m.get("role"), c, calls(m.get("tool_calls"))], ensure_ascii=False)
    return t.encode("utf-8", "surrogatepass") + b"\x00"          # a client can send half an emoji


def fingerprint(messages):
    h = hashlib.sha1()
    for m in messages or []:
        h.update(step(m))
    return h.hexdigest()


class Memory:
    """The last answers as the engine generated them, found by how the client saw them and by how they came out."""
    MAX = 256

    def __init__(self):
        self.d = collections.OrderedDict()
        self.lock = threading.Lock()

    def save(self, original, prefix, delivered):
        """original / delivered: {"content", "reasoning", "tool_calls": [(name, args)]}"""
        if not (original.get("content") or original.get("tool_calls")):
            return
        rec = dict(original)
        with self.lock:
            for form in (delivered, original):
                k = prefix + turn_key(form.get("content"), [{"function": {"name": n, "arguments": a}}
                                                            for n, a in form.get("tool_calls") or []])
                self.d[k] = rec
                self.d.move_to_end(k)
            while len(self.d) > self.MAX:
                self.d.popitem(last=False)

    def _find(self, content, tcs, prefix=""):
        with self.lock:
            return self.d.get(prefix + turn_key(content, tcs))

    def _join(self, messages, i, prefix=""):
        """Some clients split one turn with several tool calls into several turns of one call each (assistant, tool,
        assistant, tool...). If joining them gives a turn the engine generated, it is put back as it was: one
        assistant turn with every call, then the results in order. Returns the record or None."""
        m = messages[i]
        tcs, j = list(m.get("tool_calls") or []), i + 1
        while j < len(messages):
            x = messages[j]
            if not isinstance(x, dict):
                return None
            if x.get("role") == "tool":
                j += 1
                continue
            if x.get("role") == "assistant" and x.get("tool_calls") and empty(x.get("content")):
                tcs += x["tool_calls"]
                rec = self._find(m.get("content"), tcs, prefix)
                if rec:
                    end = j + 1
                    while (end < len(messages) and isinstance(messages[end], dict)
                           and messages[end].get("role") == "tool"):
                        end += 1
                    results = [y for y in messages[i + 1:end] if y.get("role") == "tool"]
                    messages[i:end] = [dict(m, tool_calls=tcs)] + results
                    return rec
                j += 1
                continue
            return None
        return None

    def restore(self, messages):
        """Puts the assistant turns back as the engine generated them. Returns how many it changed."""
        n, i = 0, 0
        h = hashlib.sha1()
        while messages and i < len(messages):
            m = messages[i]
            i += 1
            if not isinstance(m, dict) or m.get("role") != "assistant":
                h.update(step(m))
                continue
            prefix = h.hexdigest()
            rec = self._find(m.get("content"), m.get("tool_calls"), prefix)
            joined = False
            if not rec and m.get("tool_calls"):
                rec = self._join(messages, i - 1, prefix)
                joined = bool(rec)
                m = messages[i - 1]
            if not rec:
                h.update(step(m))
                continue
            changed = joined
            content = m.get("content")
            if content != rec.get("content", "") and (isinstance(content, str) or empty(content)):
                m["content"] = rec.get("content", "")
                changed = True
            if rec.get("reasoning") and m.get("reasoning_content") != rec["reasoning"]:
                m["reasoning_content"] = rec["reasoning"]
                changed = True
            for tc, (name, args) in zip(m.get("tool_calls") or [], rec.get("tool_calls") or []):
                f = tc.get("function") or {}
                if f.get("name") == name and f.get("arguments") != args:
                    f["arguments"] = args
                    changed = True
            h.update(step(m))      # after restoring it: this is how the engine saw it
            n += changed
        return n
