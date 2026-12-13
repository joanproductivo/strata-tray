"""Optional OpenAI-compatible proxy in front of the Strata server. Standard library only.

Why: Strata reuses what it already read only when the history it receives continues EXACTLY the conversation it has
in memory. Many clients send back the assistant's turns changed (without `reasoning_content`, with the tool-call
arguments re-serialized in another key order...), and then the whole conversation is read again on every turn.
The proxy remembers each answer as the engine generated it and, when that turn comes back in the history, puts it
back as it was before passing the request on. The client still sees what it was sent.

Also:
  * GET /v1/models lists the models of the app's menu by the name the person gave them; a request for another one
    loads it first (it waits for the requests in flight), with the context chosen in the app. Any other model name
    is served by the loaded model. The list says the context of each model, and /v1/models/<name> gives one.
  * After Stop in the tray no request starts the model: they get a 503 that says so, until Start.
  * In a streamed answer, a ": keep-alive" comment goes out whenever nothing else has for a few seconds (a long
    prompt, a long tool call held back by `fix_cjk`), so clients do not drop the connection.
  * When the client goes away, the connection to Strata is cut, so it does not generate for nobody.
  * Optional (`fix_cjk`): replaces Chinese/Japanese/Korean words that the model slips into text in another
    language, asking the same model for the right word. Off by default: that extra request makes Strata lose the
    conversation it has in memory.
Only /v1/chat/completions is processed (/v1/completions only for the model switch); every other GET, POST,
DELETE or OPTIONS request is passed through unchanged (streamed). Without the API key a POST or DELETE gets a 401
before its body is read.
The log (data\\proxy.log) has counters per request and, with the CJK fix on, the fragments it replaced.
"""
import hmac, http.client, http.server, json, os, socketserver, threading, time, urllib.parse

import cjk
import engine
import settings as S
from i18n import T
from memory import Memory, calls, fingerprint
from system import PROXY_INFO
from upstream import ClientGone, Reader, dumps, hung_up, unavailable

LOG = os.path.join(S.DATA, "proxy.log")
LOG_MAX = 1 << 20
MAX_BODY = 256 << 20            # requests carry pictures as base64: generous, but not unlimited
_lock = threading.Lock()


def log(text):
    with _lock:
        try:
            os.makedirs(S.DATA, exist_ok=True)
            if os.path.exists(LOG) and os.path.getsize(LOG) > LOG_MAX:
                os.replace(LOG, LOG + ".1")
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + text + "\n")
        except OSError:
            pass


class Switcher:
    """A request for another model waits for the requests in flight and switches; meanwhile new ones wait."""
    WAIT_IN_FLIGHT_S = 900

    def __init__(self):
        self.c = threading.Condition()
        self.active = 0
        self.switching = False

    def enter(self, model):
        """model: id of the model asked for, or None. Returns (ok, message)."""
        with self.c:
            while self.switching:
                self.c.wait()
            s = S.load()
            up = engine.port_open(s["listen"], s["port"])
            needed = bool(model) and (s.get("active") != model or not up)
            if (needed or not up) and engine.stopped_by_hand():
                return False, T("stopped_for_requests")
            if not needed:
                self.active += 1
                return True, ""
            self.switching = True
            limit = time.time() + self.WAIT_IN_FLIGHT_S
            while self.active > 0 and time.time() < limit:
                self.c.wait(5)
        t0, old = time.time(), s.get("active")
        try:
            ok, msg = engine.switch({"active": model})
        except Exception as e:
            ok, msg = False, repr(e)
        log("model switch %s -> %s: %s, %s (%.0f s)" % (old, model, ok, msg, time.time() - t0))
        if not ok and not engine.stopped_by_hand():
            try:
                S.write_text(engine.LOAD_FAILED, msg)       # the tray says it
            except OSError:
                pass
        with self.c:
            self.switching = False
            if ok:
                self.active += 1
            self.c.notify_all()
        return ok, msg

    def leave(self):
        with self.c:
            self.active -= 1
            self.c.notify_all()


class Proxy:
    def __init__(self, target=None, local=True):
        self.target = target                # (host, port) fixed for tests; None = the app's settings
        self.local = local                  # listens on this PC only: the one case where having no key is fine
        self.memory = Memory()
        self.switcher = Switcher()

    def connection(self):
        if self.target:
            host, port = self.target
        else:
            s = S.load()
            host, port = engine.reach(s["listen"]), s["port"]
        return http.client.HTTPConnection(host, int(port), timeout=3600)

    def ask(self, auth, model):
        """A function that asks the model one short question with no thinking (for the CJK fix)."""
        def ask(prompt, temperature):
            body = {"model": model, "temperature": temperature, "max_tokens": 300, "stream": False,
                    "messages": [{"role": "user", "content": prompt}],
                    "chat_template_kwargs": {"enable_thinking": False, "reasoning_effort": "off"}}
            head = {"Content-Type": "application/json"}
            head.update(auth)
            c = self.connection()
            c.request("POST", "/v1/chat/completions", dumps(body), head)
            return json.loads(c.getresponse().read().decode("utf-8"))["choices"][0]["message"].get("content") or ""
        return ask


def client_key(headers):
    auth = (headers.get("Authorization") or "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return (headers.get("x-api-key") or "").strip()


def key_ok(headers, local=True):
    """Whether the request carries the app's key. With no key set, everything passes if the proxy is `local` (only
    this PC reaches it); a key file that exists but cannot be read lets nobody in."""
    try:
        want = S.read_key(S.load(), strict=True)
    except (OSError, ValueError) as e:
        log("the API key cannot be read: %r" % e)
        return False
    if not want:
        return local
    return hmac.compare_digest(client_key(headers).encode("utf-8"), want.encode("utf-8"))


HOP = ("connection", "keep-alive", "proxy-connection", "proxy-authorization", "te", "trailer", "transfer-encoding",
       "upgrade")                   # headers of one connection: never passed on
DRAIN = 1 << 20                     # a refused body up to this size is read and dropped, so the client sees the 401
FIRST_BEAT_S, BEAT_S = 10, 5        # silence before a keep-alive: before Strata's first answer, and after it


def make_handler(px):
    class H(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"
        timeout = 300               # a client that sends nothing does not keep a thread forever
        started = False             # the answer's headers are out: an error can no longer be a 502

        def log_message(self, *a):
            pass

        def _headers_out(self):
            # Host goes on as the client sent it: Strata uses it against DNS rebinding.
            return {k: v for k, v in self.headers.items()
                    if k.lower() not in HOP + ("content-length", "accept-encoding")}

        def _auth(self):
            return {k: v for k, v in self.headers.items() if k.lower() in ("authorization", "x-api-key")}

        def _send_head(self, r, extra=()):
            self.send_response_only(r.status)           # Server and Date come from Strata
            for k, v in r.getheaders():
                if k.lower() not in HOP + ("content-length",):
                    self.send_header(k, v)
            for k, v in extra:
                self.send_header(k, v)
            self.end_headers()

        def end_headers(self):
            self.started = True
            try:
                super().end_headers()
            except OSError as e:
                raise ClientGone(repr(e))
            self.last = time.monotonic()

        def _out(self, data):
            try:
                self.wfile.write(data)
                self.wfile.flush()
            except OSError as e:
                raise ClientGone(repr(e))
            self.last = time.monotonic()

        def _check_client(self):
            if hung_up(self.connection):
                raise ClientGone("closed while waiting")

        def _pass(self, body=None):
            """Any other path: passed on, the answer streamed back as it arrives."""
            reader = Reader(px, self.command, self.path, body, self._headers_out(), "chunks")
            try:
                r = self._next(reader)
                n = r.getheader("Content-Length")       # passed on: a cut answer is then seen as cut
                self._send_head(r, [("Content-Length", n)] if n else [])
                while True:
                    chunk = self._next(reader)
                    if not chunk:
                        break
                    self._out(chunk)
            finally:
                reader.close()

        def _next(self, reader):
            """The next thing Strata sends, or its error raised; meanwhile it checks that the client is there."""
            kind, x = reader.next(self._check_client)
            if kind == "error":
                raise x
            return x

        def _json(self, code, d):
            data = dumps(d)
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self._out(data)

        def _safe(self, f):
            try:
                try:
                    f()
                except ClientGone:
                    raise
                except Exception as e:
                    upstream = isinstance(e, (http.client.HTTPException, OSError))
                    log("%s %s: %s: %r" % (self.command, self.path.split("?")[0],
                                           "Strata does not answer" if upstream else "proxy error", e))
                    if not self.started:
                        self._json(502 if upstream else 500, unavailable(e if upstream else "internal error"))
            except ClientGone as e:
                log("%s %s: the client left: %s" % (self.command, self.path.split("?")[0], e))

        def do_GET(self):
            head, sep, name = self.path.split("?")[0].rstrip("/").rpartition("/models")
            if sep and not name:
                return self._safe(self._models)
            if sep and name[0] == "/":
                return self._safe(lambda: self._one_model(urllib.parse.unquote(name[1:])))
            self._safe(self._pass)

        def _one_model(self, name):
            model = S.model_named(S.load(), name)
            return self._models(model) if model else self._pass()

        def do_DELETE(self):
            self._safe(self._delete)

        def do_OPTIONS(self):
            self._safe(self._pass)              # a browser's preflight: no key and no body

        def _delete(self):
            body = self._body()
            if body is not None:
                self._pass(body)

        def _refuse(self):
            """401. The body is never kept: a small one is read and dropped."""
            try:
                left = int(self.headers.get("Content-Length") or 0)
                while 0 < left <= DRAIN:
                    got = len(self.rfile.read(min(left, 65536)))
                    left = left - got if got else 0
            except (OSError, ValueError):
                pass
            self._json(401, {"error": {"message": "invalid API key", "type": "invalid_api_key"}})

        def _body(self):
            """The request body, or None after answering an error (wrong key, chunked, bad or too large)."""
            if not key_ok(self.headers, px.local):
                return self._refuse()
            if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
                self._json(411, {"error": {"message": "send a Content-Length", "type": "length_required"}})
                return None
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            if not 0 <= n <= MAX_BODY:
                self._json(413 if n > 0 else 400, {"error": {"message": "bad Content-Length", "type": "bad_request"}})
                return None
            try:
                body = self.rfile.read(n) if n else b""
            except OSError as e:
                raise ClientGone(repr(e))
            if len(body) < n:
                raise ClientGone("closed before sending the whole request")
            return body

        def do_POST(self):
            self._safe(self._post)

        def _models(self, only=None):
            """The models of the menu, or `only` that one."""
            if not key_ok(self.headers, px.local):
                return self._refuse()
            s = S.load()
            alive, data = engine.port_open(s["listen"], s["port"]), []
            for m in [only] if only else s.get("models") or []:
                data.append({"id": S.name_of(s, m), "object": "model", "created": 0, "owned_by": "strata-tray",
                             "loaded": alive and m == s.get("active")})
                ctx = S.resolve(s, m)[1]
                if ctx:             # the names Strata uses: clients that find none guess the size
                    data[-1].update(context_length=ctx, max_model_len=ctx)
            if only:
                return self._json(200, data[0])
            data.sort(key=lambda m: not m["loaded"])          # the loaded one first (some apps take the first)
            return self._json(200, {"object": "list", "data": data})

        def _post(self):
            body = self._body()
            if body is None:
                return
            self.t0, self.first = time.monotonic(), None
            path = self.path.split("?")[0].rstrip("/")
            if not path.endswith("/completions"):
                return self._pass(body)
            try:
                req = json.loads(body.decode("utf-8"))
            except ValueError:
                return self._pass(body)
            model, s = None, S.load()
            # The key was right (_body). With no key at all (a server for this PC only), a web page could still post
            # here: requests that come from a browser page (Origin) do not switch.
            if isinstance(req, dict) and (S.read_key(s) or not self.headers.get("Origin")):
                model = S.model_named(s, req.get("model"))
                if model:
                    # Strata answers 404 to a name of its catalog that is not the loaded model: send the real name
                    req["model"] = S.strata_name(s, model) or req["model"]
                    body = dumps(req)
            self.model = S.name_of(s, model or s.get("active") or "-")
            ok, msg = px.switcher.enter(model)
            if not ok:
                log("%s not served: %s" % (self.model, msg))
                return self._json(503, {"error": {"message": "%s: %s" % (self.model, msg), "type": "model_not_loaded"}})
            try:
                if not path.endswith("/chat/completions") or not isinstance(req, dict):
                    return self._pass(body)
                return self._chat(req, body)
            finally:
                px.switcher.leave()

        def _chat(self, req, body):
            msgs = req.get("messages") if isinstance(req.get("messages"), list) else []
            self.n_msgs, self.restored, self.prefix, self.fix = len(msgs), 0, None, False
            try:
                restored = px.memory.restore(msgs)
                self.prefix = fingerprint(msgs)
                self.fix = bool(S.load().get("fix_cjk")) and not cjk.has_cjk(cjk.text_of(
                    [m for m in msgs if isinstance(m, dict) and m.get("role") != "assistant"]))
                if restored:
                    body, self.restored = dumps(req), restored
            except Exception as e:          # a history of an unexpected shape: Strata gets it as it came
                log("history passed untouched: %r" % e)
            model = req.get("model") or "strata"
            if req.get("stream"):
                return self._stream(body, model)
            return self._whole(body, model)

        def _note(self, mode, usage, end=None):
            u, now = usage or {}, time.monotonic()
            cached = (u.get("prompt_tokens_details") or {}).get("cached_tokens")
            log("%s %s: %d messages, %d turns restored, prompt %s tokens, reused %s, answer %s tokens, %.1f s%s, end %s"
                % (mode, self.model, self.n_msgs, self.restored, u.get("prompt_tokens", "?"),
                   cached if cached is not None else "?", u.get("completion_tokens", "?"), now - self.t0,
                   " (first at %.1f s)" % (self.first - self.t0) if self.first else "", end or "?"))

        def _save(self, original, delivered):
            if self.prefix is not None:
                px.memory.save(original, self.prefix, delivered)

        def _whole(self, body, model):
            reader = Reader(px, "POST", self.path, body, self._headers_out(), "whole")
            try:
                r, data = self._next(reader), self._next(reader)
            finally:
                reader.close()
            n = 0
            if r.status == 200:
                try:
                    d = json.loads(data.decode("utf-8"))
                    for ch in d.get("choices") or []:
                        msg = ch.get("message") or {}
                        tcs = msg.get("tool_calls") or []
                        original = {"content": msg.get("content") or "",
                                    "reasoning": msg.get("reasoning_content") or msg.get("reasoning") or "",
                                    "tool_calls": [((tc.get("function") or {}).get("name") or "",
                                                    (tc.get("function") or {}).get("arguments") or "") for tc in tcs]}
                        texts = [msg.get("content")] + [(tc.get("function") or {}).get("arguments") for tc in tcs]
                        if self.fix:
                            new, n = cjk.fix_texts(texts, px.ask(self._auth(), model), log, "whole")
                            if n or new != texts:
                                msg["content"] = new[0]
                                for tc, a in zip(tcs, new[1:]):
                                    tc["function"]["arguments"] = a
                        self._save(original, {"content": msg.get("content") or "", "tool_calls": calls(tcs)})
                    self._note("whole", d.get("usage"), (d.get("choices") or [{}])[0].get("finish_reason"))
                    data = dumps(d)
                except Exception as e:
                    log("answer passed untouched: %r" % e)
            else:
                self._note("whole", None, "HTTP %d" % r.status)
            extra = [("X-Strata-Tray-CJK", "fixed %d" % n)] if n else []
            self._send_head(r, [("Content-Length", str(len(data)))] + extra)
            self._out(data)

        def _stream(self, body, model):
            reader = Reader(px, "POST", self.path, body, self._headers_out(), "lines")
            try:
                self._relay(reader, model)
            finally:
                reader.close()

        def _relay(self, reader, model):
            self.last = time.monotonic()

            def alive():
                """An SSE comment when the client has had nothing for a while: OpenAI clients ignore it."""
                self._check_client()
                if time.monotonic() - self.last < (BEAT_S if self.started else FIRST_BEAT_S):
                    return
                if not self.started:
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Cache-Control", "no-cache")
                    self.end_headers()
                self._out(b": keep-alive\n\n")

            def send(ev):
                self._out(b"data: " + dumps(ev) + b"\n\n")

            def finish(error):
                """Ends a stream that went wrong: the error as an event."""
                send(error)
                self._out(b"data: [DONE]\n\n")

            kind, r = reader.next(alive)
            if kind == "error":
                if not self.started:
                    raise r
                return finish(unavailable(r))
            if r.status != 200:
                self._note("stream", None, "HTTP %d" % r.status)
                kind, data = reader.next(alive)
                if kind == "error":
                    data = dumps(unavailable(data))
                if not self.started:
                    self._send_head(r)
                    return self._out(data)
                try:                # 200 was already said: the error goes as an event
                    return finish(json.loads(data.decode("utf-8")))
                except ValueError:
                    return finish(unavailable("Strata answered %d" % r.status))
            if not self.started:
                self._send_head(r)

            def add_call(tools, tc):
                t = tools.setdefault(tc.get("index", 0), {"arguments": ""})
                t.update({k: tc[k] for k in ("id", "type") if tc.get(k)})
                f = tc.get("function") or {}
                if f.get("name"):
                    t["name"] = f["name"]
                t["arguments"] += f.get("arguments") or ""

            sent = ""           # content already sent (context for the fix)
            held = ""           # content held back since the first CJK character
            template = None     # a real chunk, to build ours
            tools = {}          # index -> {"id", "type", "name", "arguments"}
            live = not self.fix # with nothing to correct, tool calls go out as they are written, like the text
            finals = []         # chunks with finish_reason or usage: they go last
            held_others = []    # chunks that arrive while holding back (in order)
            reasoning = ""
            usage = None
            complete = False    # a finish_reason or [DONE] came: the answer was not cut
            end = None          # why it ended: stop, tool_calls, length...
            while True:
                kind, line = reader.next(alive)
                alive()         # also while lines do arrive but are held back
                if kind == "error" or not line:
                    break
                txt_line = line.decode("utf-8", "replace").strip()
                if not txt_line.startswith("data:"):
                    continue    # Strata's own keep-alive comments: alive() sends ours
                data = txt_line[5:].strip()
                if data == "[DONE]":
                    complete = True
                    break
                try:
                    ev = json.loads(data)
                except ValueError:
                    self._out(line)
                    continue
                if ev.get("error"):
                    self._note("stream", usage, "error")
                    return finish(ev)
                chs = ev.get("choices") or []
                end = next((ch["finish_reason"] for ch in chs if ch.get("finish_reason")), end)
                complete = complete or bool(end)
                if not self.first and any(set(ch.get("delta") or {}) - {"role"} for ch in chs):
                    self.first = time.monotonic()
                if ev.get("usage"):
                    usage = ev["usage"]
                for ch in chs:
                    dd = ch.get("delta") or {}
                    reasoning += dd.get("reasoning_content") or dd.get("reasoning") or ""
                if not chs or chs[0].get("finish_reason") or ev.get("usage"):
                    for ch in chs:          # the last chunk can still carry text or tool calls: taken apart
                        d = ch.get("delta") or {}
                        if live:            # ... or left there: it goes out with the chunk
                            sent += d.get("content") or ""
                        elif d.get("content"):
                            held += d.pop("content")
                        for tc in (d.get("tool_calls") if live else d.pop("tool_calls", None)) or []:
                            add_call(tools, tc)
                    finals.append(ev)
                    continue
                d = chs[0].get("delta") or {}
                template = template or ev
                if d.get("tool_calls"):
                    for tc in d["tool_calls"]:
                        add_call(tools, tc)
                    if live:
                        sent += d.get("content") or ""
                        send(ev)
                        continue
                    rest = {k: v for k, v in d.items() if k != "tool_calls"}
                    if not rest.get("content"):
                        continue
                    d = rest
                txt = d.get("content")
                if txt:
                    if self.fix and (held or cjk.has_cjk(txt) or cjk.WIDE_RE.search(txt)):
                        held += txt
                        continue
                    sent += txt
                if held and not txt:
                    held_others.append(ev)
                else:
                    send(ev)
            if not complete:    # Strata died half-way: the client gets an error, so it does not run half a tool call
                self._note("stream", usage, "CUT")
                return finish(unavailable("Strata stopped in the middle of the answer"))
            # ---- end: fix what was held back and deliver it ----
            idx = sorted(tools)

            def pairs():
                return [(tools[i].get("name") or "", tools[i]["arguments"]) for i in idx]
            original = {"content": sent + held, "reasoning": reasoning, "tool_calls": pairs()}
            texts = [held] + [tools[i]["arguments"] for i in idx]
            if any(texts) and self.fix:
                new, _ = cjk.fix_texts([sent[-300:] + held] + texts[1:], px.ask(self._auth(), model), log, "stream")
                held = new[0][len(sent[-300:]):] if held else ""
                for i, a in zip(idx, new[1:]):
                    tools[i]["arguments"] = a
            self._save(original, {"content": sent + held, "tool_calls": pairs()})
            self._note("stream", usage, end)
            base = template or (finals[0] if finals else {"object": "chat.completion.chunk"})

            def chunk(delta):
                ev = {k: v for k, v in base.items() if k not in ("choices", "usage")}
                ev["choices"] = [{"index": 0, "delta": delta, "finish_reason": None}]
                return ev
            if held:
                send(chunk({"content": held}))
            for ev in held_others:
                send(ev)
            if idx and not live:
                send(chunk({"tool_calls": [
                    {"index": i, "id": tools[i].get("id"), "type": tools[i].get("type", "function"),
                     "function": {"name": tools[i].get("name"), "arguments": tools[i]["arguments"]}} for i in idx]}))
            for ev in finals:
                send(ev)
            self._out(b"data: [DONE]\n\n")
    return H


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = False


def main():
    import argparse
    ap = argparse.ArgumentParser(description="strata-tray proxy")
    ap.add_argument("--port", type=int, default=None, help="default: proxy_port of the settings")
    ap.add_argument("--listen", default=None, help="default: listen of the settings")
    ap.add_argument("--target", default=None, help="host:port of Strata (default: from the settings)")
    o = ap.parse_args()
    s = S.load()
    listen, port, build = o.listen or s["listen"], o.port or int(s["proxy_port"]), S.build()
    target = None
    if o.target:
        host, tport = o.target.rsplit(":", 1)
        target = (host, int(tport))
    if not S.read_key(s) and not S.is_local(listen):
        log("not listening on %s without an API key: open Setup in the tray and make one" % listen)
        return
    px = Proxy(target, S.is_local(listen))
    # After the login a VPN address can take a while to exist: retry. If the port is taken (another proxy), leave.
    while True:
        try:
            srv = Server((listen, port), make_handler(px))
            break
        except OSError as e:
            if getattr(e, "winerror", None) == 10048 or e.errno == 98:
                print("port %d is already in use (another proxy?): leaving" % port, flush=True)
                return
            log("cannot listen on %s:%d yet (%r); retrying in 15 s" % (listen, port, e))
            time.sleep(15)
    if not target:
        S.write_json(PROXY_INFO, {"pid": os.getpid(), "build": build})
    log("proxy %s on %s:%d -> %s" % (build, listen, port,
                                     "%s:%s" % target if target else "the settings' Strata server"))
    print("strata-tray proxy on %s:%d" % (listen, port), flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
