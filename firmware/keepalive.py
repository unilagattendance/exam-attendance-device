# keepalive.py - one HTTPS connection to the server, kept open and reused.
#
# The usual `requests` module opens a new secure (TLS) connection for every
# call. On a Pico W that costs 1-2 seconds and a large block of memory each
# time (the cause of "ENOMEM" errors). This client opens the connection once
# and sends every call over it (HTTP/1.1 keep-alive), so a call takes a
# fraction of a second. If the server closed the connection in the meantime,
# it reconnects and tries again.
#
# Works on MicroPython (Pico W) and on a PC (CPython), so it is tested on a PC.

import gc
import socket

try:
    import ssl
except ImportError:      # older MicroPython
    import ussl as ssl


class HTTPError(Exception):
    pass


def _wrap(sock, host):
    """TLS without certificate checks - the same as MicroPython's requests."""
    if hasattr(ssl, "SSLContext"):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        if hasattr(ctx, "check_hostname"):
            ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx.wrap_socket(sock, server_hostname=host)
    return ssl.wrap_socket(sock, server_hostname=host)


class KeepAlive:
    def __init__(self, host, port=443, timeout_s=15, use_tls=True):
        self.host = host
        self.port = port
        self.timeout_s = timeout_s
        self.use_tls = use_tls
        self.sock = None    # raw socket (closed with the connection)
        self.f = None       # what we read from / write to
        self.calls = 0      # calls sent on the current connection

    # ---- connection --------------------------------------------------------
    def close(self):
        for x in (self.f, self.sock):
            try:
                if x is not None:
                    x.close()
            except Exception:
                pass
        self.sock = self.f = None
        self.calls = 0

    def _open(self):
        self.close()
        gc.collect()
        addr = socket.getaddrinfo(self.host, self.port)[0][-1]
        s = socket.socket()
        try:
            s.settimeout(self.timeout_s)
            s.connect(addr)
            if self.use_tls:
                s = _wrap(s, self.host)
        except Exception:
            s.close()
            raise
        self.sock = s
        # MicroPython's sockets read/write directly; CPython needs a file.
        self.f = s if hasattr(s, "readline") else s.makefile("rwb")

    # ---- reading -----------------------------------------------------------
    def _readline(self):
        line = self.f.readline()
        if not line:
            raise OSError("connection closed by the server")
        return line

    def _read(self, n):
        out = b""
        while len(out) < n:
            chunk = self.f.read(n - len(out))
            if not chunk:
                raise OSError("connection closed by the server")
            out += chunk
        return out

    def _response(self):
        status_line = self._readline()
        parts = status_line.split(None, 2)
        if len(parts) < 2 or not parts[0].startswith(b"HTTP/"):
            raise HTTPError("bad reply from the server: %r" % status_line[:40])
        status = int(parts[1])
        length = None
        chunked = False
        close = parts[0] == b"HTTP/1.0"
        while True:
            line = self._readline()
            if line in (b"\r\n", b"\n"):
                break
            name, _, value = line.partition(b":")
            name = name.strip().lower()
            value = value.strip()
            if name == b"content-length":
                length = int(value)
            elif name == b"transfer-encoding" and b"chunked" in value.lower():
                chunked = True
            elif name == b"connection":
                close = value.lower() == b"close"
        if chunked:
            body = b""
            while True:
                size = int(self._readline().split(b";")[0].strip(), 16)
                if size == 0:
                    while self._readline() not in (b"\r\n", b"\n"):   # trailers
                        pass
                    break
                body += self._read(size)
                self._readline()            # CRLF after each chunk
        elif length is not None:
            body = self._read(length) if length else b""
        elif status in (204, 304) or 100 <= status < 200:
            body = b""
        else:                               # no length: body runs until close
            body = b""
            while True:
                chunk = self.f.read(512)
                if not chunk:
                    break
                body += chunk
            close = True
        return status, body, close

    # ---- calls -------------------------------------------------------------
    def post(self, path, body, headers=None):
        """POST and return (status, body_text). Raises OSError/HTTPError."""
        if isinstance(body, str):
            body = body.encode()
        head = "POST %s HTTP/1.1\r\nHost: %s\r\n" % (path, self.host)
        for k, v in (headers or {}).items():
            head += "%s: %s\r\n" % (k, v)
        head += ("Content-Length: %d\r\nAccept-Encoding: identity\r\n"
                 "Connection: keep-alive\r\n\r\n" % len(body))
        request = head.encode() + body
        for attempt in (1, 2):
            reused = self.f is not None
            if not reused:
                self._open()
            try:
                self.f.write(request)
                if hasattr(self.f, "flush"):
                    self.f.flush()
                status, data, close = self._response()
            except Exception:
                self.close()
                # A connection the server had already closed while we were
                # idle fails at once: open a new one and try again (once).
                if reused and attempt == 1:
                    continue
                raise
            self.calls += 1
            if close:
                self.close()
            return status, data.decode()
