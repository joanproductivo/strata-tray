"""Optional fix for Chinese/Japanese/Korean words that a model slips into text in another language:
the same model is asked for the right word in that sentence, and the fragments are replaced."""
import json, re

CJK = re.compile("[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff]"
                 "[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff\u3000-\u303f\uff01-\uff5e]*")
WIDE = {"\uff0c": ",", "\u3002": ".", "\uff1a": ":", "\uff1b": ";", "\uff01": "!", "\uff1f": "?",
        "\uff08": "(", "\uff09": ")", "\u3001": ",", "\u3000": " "}
WIDE_RE = re.compile("(" + "|".join(map(re.escape, WIDE)) + r")(?=(.?))", re.S)
TAIL_RE = re.compile("[\u3000-\u303f\uff01-\uff5e]+$")
FIX_PROMPT = ("Some Chinese, Japanese or Korean words were put by mistake into these texts in place of words of the "
              "text's own language. Fill in this JSON template replacing each ? with the word or words of the text's "
              "language that fit that sentence, so that the sentence stays grammatical as it is: a verb conjugated "
              "for the person and tense the sentence needs, a noun or adjective with its gender and number. Return "
              "ONLY the filled template, with the same keys.\n\nTemplate: %s\n\nTexts:\n%s")


def wide_to_normal(m):
    c = WIDE[m.group(1)]
    return c + " " if c in ",.:;!?)" and m.group(2).isalnum() else c


def has_cjk(text):
    return bool(text) and bool(CJK.search(text))


def text_of(obj):
    if isinstance(obj, str):
        return obj
    if isinstance(obj, dict):
        return " ".join(text_of(v) for v in obj.values())
    if isinstance(obj, list):
        return " ".join(text_of(v) for v in obj)
    return ""


def translate(texts, ask, log):
    """{fragment: replacement} for the CJK fragments of `texts`. ask(prompt, temperature) -> the model's reply."""
    frags, contexts = [], []
    for t in texts:
        for m in CJK.finditer(t or ""):
            f = TAIL_RE.sub("", m.group(0))
            if f not in frags:
                frags.append(f)
                contexts.append(t[max(0, m.start() - 160): m.end() + 160])
    if not frags:
        return {}
    template = json.dumps({f: "?" for f in frags}, ensure_ascii=False)
    prompt = FIX_PROMPT % (template, "\n---\n".join(contexts))
    for temp in (0.0, 0.3):
        try:
            txt = ask(prompt, temp)
            res = json.loads(txt[txt.find("{"): txt.rfind("}") + 1])
            lists = [v for v in res.values() if isinstance(v, list)]
            if len(res) == 1 and lists and len(lists[0]) == len(frags):
                res = dict(zip(frags, lists[0]))           # answered with a list, in order
            fix = {k: v.strip() for k, v in res.items()
                   if isinstance(v, str) and k in frags and v.strip() and v.strip() != "?" and not has_cjk(v)}
            if all(f in fix for f in frags):
                return fix
        except Exception as e:
            log("CJK fix failed (temperature %s): %r" % (temp, e))
    return {}


def clean(t, fix):
    if not t:
        return t
    for f in sorted(fix, key=len, reverse=True):
        v = fix[f]       # CJK has no spaces: keep the words around it apart
        t = re.sub(r"(?<=(\w))?" + re.escape(f) + r"(?=(\w))?",
                   lambda m, v=v: ((" " if m.group(1) else "") + v + (" " if m.group(2) else "")), t)
    return WIDE_RE.sub(wide_to_normal, t)


def clean_args(args, fix):
    """Tool-call arguments: only the strings inside the JSON that do have CJK are changed, so it stays valid JSON."""
    def walk(x):
        if isinstance(x, str):
            return clean(x, fix) if has_cjk(x) else x
        if isinstance(x, list):
            return [walk(y) for y in x]
        return {k: walk(v) for k, v in x.items()} if isinstance(x, dict) else x
    try:
        old = json.loads(args)
    except (TypeError, ValueError):
        return args
    new = walk(old)
    return args if new == old else json.dumps(new, ensure_ascii=False)


def fix_texts(texts, ask, log, where):
    """texts = [answer text, arguments of each tool call...]. Returns (the same, fixed; how many fragments)."""
    if not (any(has_cjk(t) for t in texts) or (texts[0] and WIDE_RE.search(texts[0]))):
        return texts, 0
    fix = translate(texts, ask, log) if any(has_cjk(t) for t in texts) else {}
    new = [clean(texts[0], fix)] + [clean_args(t, fix) for t in texts[1:]]
    left = sum(len(CJK.findall(t or "")) for t in new)
    log("CJK %s: %s%s" % (where, json.dumps(fix, ensure_ascii=False), "  %d LEFT" % left if left else ""))
    return new, len(fix)
