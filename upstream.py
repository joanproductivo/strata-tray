"""The proxy's side towards Strata: a request read in another thread, and cut when the client goes away."""
import json, queue, select, socket, threading


class ClientGone(Exception):
    """The client closed the connection (or sent nothing for too long)."""


def hung_up(sock):
    """True if the client closed `sock`. Its request is already read, so readable with nothing to read = closed."""
    try:
        return bool(select.select([sock], [], [], 0)[0]) and sock.recv(1, socket.MSG_PEEK) == b""
    except (OSError, ValueError):
        return True


def dumps(d):
    """JSON in plain ASCII: half an emoji (a lone surrogate) cannot be written as UTF-8, but \\ud83d can."""
    return json.dumps(d).encode("ascii")


def unavailable(why):
    why = why if isinstance(why, str) else "Strata does not answer (%s)" % why.__class__.__name__
    return {"error": {"message": "strata-tray proxy: " + why, "type": "upstream_unavailable"}}


class Reader:
    """Sends a request to Strata and reads the answer in another thread, so the proxy can meanwhile look after the
    client. What arrives goes through a queue: ("response", r) and then, by mode:
      "lines"   ("data", line) each, b"" at the end (one ("data", body) if the status is not 200)
      "chunks"  ("data", bytes) as they come, b"" at the end
      "whole"   one ("data", body)
    or ("error", exception) at any point."""
    POLL_S = 0.5

    def __init__(self, proxy, method, path, body, headers, mode):
        self.q = queue.Queue()
        self.sock, self.closed = None, False
        threading.Thread(target=self._read, args=(proxy, method, path, body, headers, mode), daemon=True).start()

    def _read(self, proxy, method, path, body, headers, mode):
        c, r = proxy.connection(), None
        try:
            c.connect()
            self.sock = c.sock
            if self.closed:
                return
            c.request(method, path, body, headers)
            r = c.getresponse()
            self.q.put(("response", r))
            if mode == "whole" or (mode == "lines" and r.status != 200):
                return self.q.put(("data", r.read()))
            while True:
                data = r.readline() if mode == "lines" else r.read1(65536)
                self.q.put(("data", data))
                if not data:
                    return
        except Exception as e:
            self.q.put(("error", e))
        finally:
            if r:
                r.close()
            c.close()

    def next(self, idle):
        """The next item. While there is none, calls `idle` every POLL_S seconds."""
        while True:
            try:
                return self.q.get(timeout=self.POLL_S)
            except queue.Empty:
                idle()

    def close(self):
        """Tells Strata the client is gone, so it stops generating. shutdown(), not close(): after an answer with
        `Connection: close` http.client has let go of the socket and only the reading thread keeps it open."""
        self.closed = True
        if self.sock:
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass            # already closed
