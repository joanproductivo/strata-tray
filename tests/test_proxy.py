import atexit, os, shutil, tempfile

DATA = tempfile.mkdtemp(prefix="strata-tray-test-")       # never the app's own data folder
atexit.register(shutil.rmtree, DATA, True)
os.environ.setdefault("STRATA_TRAY_DATA", DATA)
os.environ["STRATA_COMPONENTS_DIR"] = DATA                 # nor the Strata installed on this PC

import copy, http.server, json, socket, threading, time, unittest, unittest.mock

import cjk
import engine
import memory
import proxy
import settings as S
import upstream


def call(name, args):
    return {"id": "c1", "type": "function", "function": {"name": name, "arguments": args}}


class Restore(unittest.TestCase):
    def setUp(self):
        self.m = memory.Memory()
        self.history = [{"role": "system", "content": "sys"}, {"role": "user", "content": "read it"}]
        args = json.dumps({"path": "a.txt", "limit": 10})
        self.m.save({"content": "", "reasoning": "I will read", "tool_calls": [("read_file", args)]},
                    memory.fingerprint(self.history), {"content": "", "tool_calls": [("read_file", args)]})
        self.args = args

    def test_reordered_arguments_and_reasoning_come_back(self):
        sent = copy.deepcopy(self.history) + [
            {"role": "assistant", "content": None, "tool_calls": [call("read_file", '{"limit": 10, "path": "a.txt"}')]},
            {"role": "tool", "tool_call_id": "c1", "content": "data"}]
        self.assertEqual(self.m.restore(sent), 1)
        self.assertEqual(sent[2]["tool_calls"][0]["function"]["arguments"], self.args)
        self.assertEqual(sent[2]["reasoning_content"], "I will read")
        self.assertEqual(sent[2]["content"], "")

    def test_other_conversation_is_not_touched(self):
        sent = [{"role": "user", "content": "something else"},
                {"role": "assistant", "content": "", "tool_calls": [call("read_file", "{}")]}]
        self.assertEqual(self.m.restore(sent), 0)
        self.assertNotIn("reasoning_content", sent[1])

    def test_split_turn_is_joined(self):
        a1, a2 = '{"p": 1}', '{"p": 2}'
        self.m.save({"content": "", "reasoning": "two", "tool_calls": [("f", a1), ("f", a2)]},
                    memory.fingerprint(self.history), {"content": "", "tool_calls": [("f", a1), ("f", a2)]})
        sent = copy.deepcopy(self.history) + [
            {"role": "assistant", "content": [], "tool_calls": [call("f", a1)]},
            {"role": "tool", "tool_call_id": "c1", "content": "r1"},
            {"role": "assistant", "content": [], "tool_calls": [call("f", a2)]},
            {"role": "tool", "tool_call_id": "c1", "content": "r2"}]
        self.assertEqual(self.m.restore(sent), 1)
        self.assertEqual([m["role"] for m in sent], ["system", "user", "assistant", "tool", "tool"])
        self.assertEqual(len(sent[2]["tool_calls"]), 2)


class Keys(unittest.TestCase):
    def test_key_headers(self):
        s = S.load()
        S.write_key(s, "sk-right")
        self.assertTrue(proxy.key_ok({"Authorization": "Bearer sk-right"}))
        self.assertTrue(proxy.key_ok({"x-api-key": "sk-right"}))
        self.assertFalse(proxy.key_ok({"Authorization": "Bearer sk-wrong"}))
        self.assertFalse(proxy.key_ok({}))


class CJK(unittest.TestCase):
    def test_clean(self):
        self.assertEqual(cjk.clean("El técnico que检查el motor，cada mes", {"检查": "revisa"}),
                         "El técnico que revisa el motor, cada mes")
        self.assertFalse(cjk.has_cjk("ꀀꙀ"))          # Yi, private use, Cyrillic: not CJK
        self.assertTrue(cjk.has_cjk("豈") and cjk.has_cjk("한"))

    def test_translate(self):
        asked = []

        def ask(prompt, temperature):
            asked.append(temperature)
            return "Here: " + json.dumps({"检查": "revisa"}, ensure_ascii=False)
        new, n = cjk.fix_texts(["que检查el motor"], ask, lambda *a: None, "test")
        self.assertEqual((new, n), (["que revisa el motor"], 1))
        self.assertEqual(asked, [0.0])


    def test_arguments_stay_valid_json(self):
        def ask(prompt, temperature):
            return json.dumps({"\u68c0\u67e5": 'a "quoted" word'}, ensure_ascii=False)
        args = '{"a": "\u201chi\u201d, \u68c0\u67e5", "n": [1, "x\uff0cy"]}'
        new, _ = cjk.fix_texts(["", args], ask, lambda *a: None, "test")
        self.assertEqual(json.loads(new[1]), {"a": '\u201chi\u201d, a "quoted" word', "n": [1, "x\uff0cy"]})
        quotes = '{"a": "\u201chi\u201d"}'
        self.assertEqual(cjk.fix_texts(["", quotes], None, lambda *a: None, "test"), (["", quotes], 0))


# ---- the HTTP side, with real sockets: the proxy in front of a fake Strata ------------------------------------------
def event(delta=None, **more):
    choice = dict({"index": 0, "delta": delta or {}}, **more)
    return b"data: " + json.dumps({"choices": [choice]}).encode() + b"\n\n"


TOOL = event({"tool_calls": [{"index": 0, "id": "c", "function": {"name": "f", "arguments": '{"a": '}}]})
DONE = b"data: [DONE]\n\n"


class Http(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp(dir=DATA)
        for model, name in (("p1", "Real-1"), ("p2", "Real-2")):
            with open(os.path.join(d, model + "-128k.json"), "w", encoding="utf-8") as f:
                json.dump({"args": ["--max-ctx", "131072"], "model_name": name}, f)
        self.s = dict(S.DEFAULTS, launch_dir=d, models=["p1", "p2"], names={"p2": "Mine"}, active="p1", context=262144)
        S.save(self.s)
        S.write_key(self.s, "sk-k")
        self.sent, self.switched, self.cut = [], [], threading.Event()
        self.answer = [json.dumps({"choices": [{"message": {"role": "assistant", "content": "ok"}}],
                                   "usage": {"prompt_tokens": 3}}).encode()]
        self.status = 200
        test = self

        class Strata(http.server.BaseHTTPRequestHandler):
            """Like the real one: HTTP/1.0, Connection: close, and it stops when its client hangs up."""
            def log_message(self, *a):
                pass

            def do(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                test.sent.append((self.command, self.path, body, dict(self.headers)))
                self.send_response(test.status)
                self.send_header("Connection", "close")
                self.end_headers()
                for part in test.answer:
                    if isinstance(part, (int, float)):          # a silence
                        end = time.monotonic() + part
                        while time.monotonic() < end:
                            if upstream.hung_up(self.connection):
                                return test.cut.set()
                            time.sleep(0.02)
                    else:
                        self.wfile.write(part)
                        self.wfile.flush()
            do_GET = do_POST = do_DELETE = do_OPTIONS = do

        self.strata = self.serve(Strata)
        self.px = proxy.Proxy(("127.0.0.1", self.strata))
        self.px.switcher.enter = lambda pid: (self.switched.append(pid), (True, ""))[1]
        self.px.switcher.leave = lambda: None
        self.port = self.serve(proxy.make_handler(self.px))

    def serve(self, handler):
        srv = proxy.Server(("127.0.0.1", 0), handler)
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return srv.server_port

    def tearDown(self):
        S.write_key(self.s, "")

    def open(self, method, path, body=b"", **headers):
        h = {"Host": "127.0.0.1:8090", "Authorization": "Bearer sk-k", "Content-Length": str(len(body))}
        h.update(headers)
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=20)
        self.addCleanup(sock.close)
        sock.sendall(("%s %s HTTP/1.1\r\n" % (method, path) + "".join("%s: %s\r\n" % kv for kv in h.items() if kv[1])
                      + "\r\n").encode() + body)
        return sock

    def call(self, *args, **headers):
        sock, got = self.open(*args, **headers), b""
        while True:
            part = sock.recv(65536)
            if not part:
                break
            got += part
        head, _, rest = got.partition(b"\r\n\r\n")
        self.head = head.decode()
        return int(head.split(b" ")[1]), rest

    @staticmethod
    def chat_body(model="x", **more):
        return json.dumps(dict({"model": model, "messages": [{"role": "user", "content": "hi"}]}, **more)).encode()

    def chat(self, model="x", **headers):
        return self.call("POST", "/v1/chat/completions", self.chat_body(model), **headers)

    def stream(self):
        return self.call("POST", "/v1/chat/completions", self.chat_body(stream=True))

    def test_without_the_key_nothing_passes(self):
        for method, path in (("GET", "/v1/models"), ("POST", "/v1/chat/completions"), ("POST", "/v1/other"),
                             ("DELETE", "/v1/x")):
            for auth in ("", "Bearer sk-wrong"):
                self.assertEqual(self.call(method, path, self.chat_body("p2"), Authorization=auth)[0], 401)
        self.assertEqual((self.sent, self.switched), ([], []))
        code, body = self.call("GET", "/v1/models", **{"x-api-key": "sk-k", "Authorization": ""})
        self.assertEqual((code, [m["id"] for m in json.loads(body)["data"]]), (200, ["p1", "Mine"]))

    def test_models_say_their_context(self):
        for m in json.loads(self.call("GET", "/v1/models")[1])["data"]:
            self.assertEqual((m["context_length"], m["max_model_len"]), (131072, 131072))      # 256K is not set up
        for name in ("mine", "P2", "%4dine/"):
            code, body = self.call("GET", "/v1/models/" + name)
            self.assertEqual((code, json.loads(body)["id"], json.loads(body)["context_length"]), (200, "Mine", 131072))
        self.assertEqual(self.call("GET", "/v1/models/mine", Authorization="")[0], 401)
        self.assertEqual(self.sent, [])
        self.call("GET", "/v1/models/other")                        # Strata's own name, or unknown: Strata says
        self.assertEqual(self.sent[-1][1], "/v1/models/other")

    def test_after_stop_no_request_starts_the_model(self):
        self.addCleanup(engine.set_stopped, False)
        self.px.switcher = proxy.Switcher()
        up = [False]
        with unittest.mock.patch.object(engine, "port_open", lambda *a: up[0]), \
                unittest.mock.patch.object(engine, "switch", return_value=(True, "")) as switch:
            engine.set_stopped(True)
            for model in ("p1", "p2", "x"):
                code, body = self.chat(model)
                self.assertEqual((code, engine.T("stopped_for_requests") in json.loads(body)["error"]["message"]),
                                 (503, True))
            up[0] = True                                            # started outside the app: served, not replaced
            self.assertEqual([self.chat(m)[0] for m in ("p1", "x", "p2")], [200, 200, 503])
            switch.assert_not_called()
            engine.set_stopped(False)
            up[0] = False
            self.assertEqual(self.chat("p1")[0], 200)
            switch.assert_called_once_with({"active": "p1"})
            switch.return_value = (False, "why")
            self.assertEqual((self.chat("p1")[0], engine.load_failure()[1]), (503, "why"))
        self.assertEqual(self.px.switcher.active, 0)

    def test_the_log_says_how_it_went(self):
        self.answer = [event({"role": "assistant"}), 0.3, event({"content": "a"}), event(finish_reason="stop"), DONE]
        good = r"stream p1: 1 messages.* 0\.\d s \(first at 0\.[3-9] s\), end stop"
        for status, call, want in ((200, self.stream, good),
                                   (400, self.stream, "stream p1: .*, end HTTP 400"),
                                   (400, self.chat, "whole p1: .*, end HTTP 400")):
            self.status = status
            call()
            with open(proxy.LOG, encoding="utf-8") as f:
                self.assertRegex(f.readlines()[-1], want)

    def test_wrong_key_is_answered_before_the_body_comes(self):
        sock = self.open("POST", "/v1/chat/completions", Authorization="", **{"Content-Length": str(100 << 20)})
        self.assertIn(b" 401 ", sock.recv(100))

    def test_no_key_only_passes_on_this_pc(self):
        S.write_key(self.s, "")
        self.assertEqual(self.chat(Authorization="")[0], 200)
        self.px.local = False
        self.assertEqual(self.chat(Authorization="")[0], 401)

    def test_switch_sends_the_real_name(self):
        self.assertEqual(self.chat(" P2 ")[0], 200)
        self.assertEqual((self.switched[-1], json.loads(self.sent[-1][2])["model"]), ("p2", "Real-2"))
        self.assertEqual(self.sent[-1][3].get("Host"), "127.0.0.1:8090")        # for Strata's DNS-rebinding check
        self.assertEqual(self.head.lower().count("server:"), 1)

    def test_no_key_no_switch_from_web_pages(self):
        S.write_key(self.s, "")
        self.chat("p2", Origin="http://evil.example")
        self.assertEqual(self.switched[-1], None)
        self.chat("p2")
        self.assertEqual(self.switched[-1], "p2")

    def test_bad_bodies(self):
        for code, value in ((411, {"Transfer-Encoding": "chunked"}), (400, {"Content-Length": "-1"}),
                            (413, {"Content-Length": str(proxy.MAX_BODY + 1)})):
            self.assertEqual(self.call("POST", "/v1/chat/completions", **value)[0], code)
        self.assertEqual(self.switched, [])

    def test_strata_is_told_when_the_client_leaves(self):
        whole, stream = self.chat_body(), self.chat_body(stream=True)
        for path, body, answer in (("/v1/chat/completions", whole, [10]),
                                   ("/v1/chat/completions", stream, [10]),
                                   ("/v1/chat/completions", stream, [event({"content": "a"}), 10]),
                                   ("/v1/completions", whole, [10])):
            self.answer = answer
            self.cut.clear()
            sock, n = self.open("POST", path, body), len(self.sent)
            while len(self.sent) == n:
                time.sleep(0.02)
            time.sleep(0.2)
            sock.close()
            self.assertTrue(self.cut.wait(4), (path, answer))

    def fixing(self):
        S.save(dict(self.s, fix_cjk=True))

    @staticmethod
    def arguments(body):
        """What a client puts together from the pieces of the stream."""
        evs = [json.loads(x[6:]) for x in body.decode("utf-8").split("\n\n") if x.startswith("data: {")]
        return "".join(tc["function"].get("arguments") or "" for ev in evs for ch in ev.get("choices") or []
                       for tc in (ch.get("delta") or {}).get("tool_calls") or [])

    def test_a_cut_answer_is_an_error(self):
        for fix in (False, True):
            if fix:
                self.fixing()
            self.px.memory.d.clear()
            self.answer = [TOOL]
            _, body = self.stream()
            self.assertEqual(b"tool_calls" in body, not fix)
            self.assertIn(b"upstream_unavailable", body)
            self.assertNotIn(b'"finish_reason": "tool_calls"', body)
            self.assertEqual(len(self.px.memory.d), 0)
            self.answer = [TOOL, event({"tool_calls": [{"index": 0, "function": {"arguments": "1}"}}]}),
                           event(finish_reason="tool_calls"), DONE]
            _, body = self.stream()
            self.assertEqual(self.arguments(body), '{"a": 1}')
            self.assertNotIn(b"error", body)
            self.assertEqual([r["tool_calls"] for r in self.px.memory.d.values()], [[("f", '{"a": 1}')]])

    def test_a_tool_call_goes_out_as_it_is_written(self):
        self.answer = [TOOL, 3, event({"tool_calls": [{"index": 0, "function": {"arguments": "1}"}}]}),
                       event({"content": "end"}, finish_reason="tool_calls"), DONE]
        sock, got, t = self.open("POST", "/v1/chat/completions", self.chat_body(stream=True)), b"", time.monotonic()
        while b'{\\"a\\": ' not in got:
            got += sock.recv(65536)
        self.assertLess(time.monotonic() - t, 2)
        while True:
            part = sock.recv(65536)
            if not part:
                break
            got += part
        self.assertEqual(self.arguments(got.partition(b"\r\n\r\n")[2]), '{"a": 1}')
        self.assertEqual(got.count(b'"end"'), 1)
        self.assertEqual([r["content"] for r in self.px.memory.d.values()], ["end"])

    def test_errors_of_strata_pass(self):
        self.status, self.answer = 400, [b'{"error": {"message": "no"}}']
        self.assertEqual(self.stream(), (400, self.answer[0]))
        self.assertEqual(self.chat(), (400, self.answer[0]))
        self.status, self.answer = 200, [TOOL, b'data: {"error": {"message": "engine died"}}\n\n', DONE]
        _, body = self.stream()
        self.assertIn(b"engine died", body)
        self.assertNotIn(b"finish_reason\": \"", body)

    def test_keep_alive_while_a_tool_call_is_held_back(self):
        def more(text):
            return event({"tool_calls": [{"index": 0, "function": {"arguments": text}}]})
        self.fixing()
        self.answer = [TOOL] + [0.1, more("1")] * 8 + [more("}"), event(finish_reason="tool_calls"), DONE]
        with unittest.mock.patch.object(proxy, "BEAT_S", 0.3):
            _, body = self.stream()
        self.assertGreaterEqual(body.count(b": keep-alive"), 2)
        self.assertIn(b"11111111", body)

    def test_histories_of_odd_shapes_still_get_an_answer(self):
        for msg in ({"role": "assistant", "content": "half \ud83d"},
                    {"role": "assistant", "content": None,
                     "tool_calls": [{"function": {"name": "f", "arguments": {"a": 1}}}]},
                    {"role": "assistant", "content": 5, "tool_calls": "no"}, "text"):
            msgs = [{"role": "user", "content": "hi"}, msg]
            code, body = self.call("POST", "/v1/chat/completions",
                                   json.dumps({"model": "p1", "messages": msgs}).encode())
            self.assertEqual((code, json.loads(body)["choices"][0]["message"]["content"]), (200, "ok"), msg)
            self.assertEqual(json.loads(self.sent[-1][2])["messages"], msgs)

    def test_strata_down_is_a_502(self):
        gone = socket.socket()
        self.addCleanup(gone.close)
        gone.bind(("127.0.0.1", 0))             # nobody listens there
        self.px.target = gone.getsockname()
        self.assertEqual(self.call("GET", "/health")[0], 502)
        self.assertEqual(self.chat()[0], 502)
