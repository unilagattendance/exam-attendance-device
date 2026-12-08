# PC test for firmware/keepalive.py against a real local HTTP(S) server:
# keep-alive reuse, chunked replies, Connection: close, the server dropping
# an idle connection, and TLS. Run: python3 tests/test_keepalive.py
import os, socket, ssl, subprocess, sys, tempfile, threading, json

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "firmware"))
import keepalive

fails = 0
def check(name, ok):
    global fails
    print(("PASS " if ok else "FAIL ") + name)
    if not ok:
        fails += 1

class Srv:
    """Tiny HTTP/1.1 server. mode per request (from the JSON body):
    len (Content-Length), chunked, close (Connection: close), drop (reply,
    then silently close the socket), empty (204)."""
    def __init__(self, tls_ctx=None):
        self.ls = socket.socket(); self.ls.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.ls.bind(("127.0.0.1", 0)); self.ls.listen(5)
        self.port = self.ls.getsockname()[1]; self.tls = tls_ctx
        self.connections = 0; self.requests = []
        threading.Thread(target=self.serve, daemon=True).start()
    def serve(self):
        while True:
            c, _ = self.ls.accept()
            if self.tls:
                try: c = self.tls.wrap_socket(c, server_side=True)
                except Exception: c.close(); continue
            self.connections += 1
            threading.Thread(target=self.conn, args=(c,), daemon=True).start()
    def conn(self, c):
        f = c.makefile("rwb")
        try:
            while True:
                line = f.readline()
                if not line: return
                path = line.split()[1].decode(); length = 0
                while True:
                    h = f.readline()
                    if h in (b"\r\n", b""): break
                    k, _, v = h.partition(b":")
                    if k.strip().lower() == b"content-length": length = int(v)
                body = json.loads(f.read(length) or b"{}")
                self.requests.append((path, body))
                mode = body.get("mode", "len")
                out = json.dumps({"echo": body, "path": path, "pad": "x" * 3000}).encode()
                if mode == "chunked":
                    head = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nTransfer-Encoding: chunked\r\n\r\n"
                    parts = [out[i:i + 700] for i in range(0, len(out), 700)]
                    data = b"".join(b"%x\r\n%s\r\n" % (len(p), p) for p in parts) + b"0\r\n\r\n"
                    f.write(head + data)
                elif mode == "empty":
                    f.write(b"HTTP/1.1 204 No Content\r\n\r\n")
                elif mode == "error":
                    e = b'{"message":"bad token"}'
                    f.write(b"HTTP/1.1 400 Bad Request\r\nContent-Length: %d\r\n\r\n%s" % (len(e), e))
                else:
                    extra = b"Connection: close\r\n" if mode == "close" else b""
                    f.write(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n%s\r\n%s" % (len(out), extra, out))
                f.flush()
                if mode in ("close", "drop"):
                    return
        except Exception:
            return
        finally:
            try: f.close(); c.close()
            except Exception: pass

def run(srv, tls):
    tag = "TLS" if tls else "plain"
    ka = keepalive.KeepAlive("localhost", srv.port, timeout_s=5, use_tls=tls)
    keepalive.socket.getaddrinfo = lambda h, p: [(2, 1, 0, "", ("127.0.0.1", p))]
    st, body = ka.post("/rest/v1/rpc/a", json.dumps({"n": 1}), {"apikey": "k"})
    check(tag + ": first call works", st == 200 and json.loads(body)["echo"]["n"] == 1)
    for i in range(2, 6):
        ka.post("/rest/v1/rpc/a", json.dumps({"n": i}))
    check(tag + ": 5 calls share 1 connection", srv.connections == 1 and ka.calls == 5)
    st, body = ka.post("/x", json.dumps({"mode": "chunked", "n": 6}))
    check(tag + ": chunked reply decoded", st == 200 and json.loads(body)["echo"]["n"] == 6 and len(json.loads(body)["pad"]) == 3000)
    st, body = ka.post("/x", json.dumps({"mode": "empty"}))
    check(tag + ": 204 with no body", st == 204 and body == "")
    st, body = ka.post("/x", json.dumps({"mode": "error"}))
    check(tag + ": error status and message returned", st == 400 and "bad token" in body)
    check(tag + ": still one connection", srv.connections == 1)
    ka.post("/x", json.dumps({"mode": "drop"}))     # server drops it silently afterwards
    import time; time.sleep(0.2)
    st, body = ka.post("/x", json.dumps({"n": 7}))
    check(tag + ": reconnects after the server dropped an idle connection", st == 200 and srv.connections == 2)
    n_before = len(srv.requests)
    ka.post("/x", json.dumps({"mode": "close"}))
    check(tag + ": Connection: close closes our side", ka.f is None)
    st, _ = ka.post("/x", json.dumps({"n": 8}))
    check(tag + ": next call opens a new connection", st == 200 and srv.connections == 3)
    check(tag + ": no request was sent twice", len(srv.requests) == n_before + 2)
    ka.close()

run(Srv(), False)
d = tempfile.mkdtemp()
subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", d + "/k.pem",
                "-out", d + "/c.pem", "-days", "1", "-subj", "/CN=localhost"], check=True, capture_output=True)
ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.load_cert_chain(d + "/c.pem", d + "/k.pem")
run(Srv(ctx), True)

# A server that is not there: a clear error, no hang.
ka = keepalive.KeepAlive("localhost", 1, timeout_s=2, use_tls=False)
try:
    ka.post("/x", "{}"); check("unreachable server raises", False)
except OSError:
    check("unreachable server raises OSError", True)

print("\n%d failure(s)" % fails)
sys.exit(1 if fails else 0)
