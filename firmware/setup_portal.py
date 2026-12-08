# setup_portal.py - lets anyone give the device a new Wi-Fi network from a
# phone, without a laptop or code.
#
# When the device cannot reach any network it knows (or has no token yet),
# it creates its own Wi-Fi network:
#     name: UNILAG-Attendance-Setup      password: config.SETUP_AP_PASSWORD
# Join it from a phone, open http://192.168.4.1 in the browser, type the
# hotspot/Wi-Fi name and password (and the device token for a new device),
# and press Save. The device restarts and connects.
#
# The page logic (render_page, parse_form, handle) has no hardware in it, so
# it is tested on a PC; run() does the networking on the Pico.

import time

import config

PORTAL_IP = "192.168.4.1"


def unquote_plus(s):
    s = s.replace("+", " ")
    out = bytearray()
    i = 0
    while i < len(s):
        c = s[i]
        if c == "%" and i + 2 < len(s):
            try:
                out.append(int(s[i + 1:i + 3], 16))
                i += 3
                continue
            except ValueError:
                pass
        out.extend(c.encode())
        i += 1
    return out.decode()


def parse_form(body):
    form = {}
    for pair in body.split("&"):
        if "=" in pair:
            k, v = pair.split("=", 1)
            form[unquote_plus(k)] = unquote_plus(v)
    return form


def esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def render_page(known, message="", ok=False, need_token=False):
    items = "".join("<li>%s</li>" % esc(n) for n in known) or "<li><i>none yet</i></li>"
    msg = ""
    if message:
        msg = '<p class="%s">%s</p>' % ("ok" if ok else "err", esc(message))
    token_field = (
        '<label>Device token %s</label><input name="token" autocomplete="off" placeholder="from Admin &rarr; Devices in the web app">'
        % ("(required)" if need_token else "(only for a new device)"))
    page = ("""<!DOCTYPE html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Attendance device set-up</title>
<style>body{font-family:sans-serif;max-width:28rem;margin:1rem auto;padding:0 1rem;color:#111}
h1{color:#1f4e79;font-size:1.3rem}label{display:block;font-weight:bold;margin:.8rem 0 .3rem}
input{width:100%;padding:.7rem;font-size:1rem;box-sizing:border-box;border:1px solid #bbb;border-radius:8px}
button{margin-top:1rem;width:100%;padding:.8rem;font-size:1rem;font-weight:bold;color:#fff;background:#1f4e79;border:0;border-radius:8px}
.ok{background:#e3f4e8;color:#1e7b3c;padding:.7rem;border-radius:8px}.err{background:#fbe9e7;color:#b3261e;padding:.7rem;border-radius:8px}
small{color:#555}</style></head><body>
<h1>UNILAG Attendance device &ndash; Wi-Fi set-up</h1>
{MSG}
<p>Enter the Wi-Fi or phone hotspot the device should use. It must be 2.4&nbsp;GHz and have internet access.</p>
<form method="post" action="/save">
<label>Wi-Fi / hotspot name</label><input name="ssid" required maxlength="32" autocapitalize="none" autocorrect="off">
<label>Password</label><input name="password" type="password" maxlength="63">
<small>Leave empty for an open network. Wi-Fi passwords are at least 8 characters.</small>
{TOKEN}
<button type="submit">Save and connect</button>
</form>
<p><small>Networks this device already knows:</small></p><ul>{ITEMS}</ul>
<p><small>Networks can also be added in the web app (Devices page) while the device is online.</small></p>
</body></html>""")
    return page.replace("{MSG}", msg).replace("{TOKEN}", token_field).replace("{ITEMS}", items)


def handle(request, known, need_token):
    """Handle one HTTP request (str). Returns (status, html, saved_dict_or_None)."""
    head, _, body = request.partition("\r\n\r\n")
    first = head.split("\r\n", 1)[0]
    parts = first.split(" ")
    method = parts[0] if parts else "GET"
    path = parts[1] if len(parts) > 1 else "/"
    if method == "POST" and path.startswith("/save"):
        f = parse_form(body)
        ssid = f.get("ssid", "").strip()
        password = f.get("password", "")
        token = f.get("token", "").strip()
        if not ssid:
            return "200 OK", render_page(known, "Please enter the network name.", need_token=need_token), None
        if len(ssid) > 32:
            return "200 OK", render_page(known, "That network name is too long.", need_token=need_token), None
        if password and not 8 <= len(password) <= 63:
            return "200 OK", render_page(known, "Wi-Fi passwords are 8 to 63 characters.", need_token=need_token), None
        if need_token and not token:
            return "200 OK", render_page(known, "This device has no token yet: paste it from the web app.", need_token=True), None
        done = ("Saved. The device will now restart and connect to '%s'. "
                "Reconnect your phone to your normal Wi-Fi; within a minute the device shows as ready in the web app."
                % ssid)
        return "200 OK", render_page(known, done, ok=True), {"ssid": ssid, "password": password, "token": token}
    return "200 OK", render_page(known, need_token=need_token), None


def run(board, reason="", timeout_s=600):
    """Open the setup network and serve the page until something is saved
    (then restart) or timeout_s passes (then return so Wi-Fi is retried)."""
    import network
    import socket
    import machine
    from cloud import add_local_network, save_token, known_networks, load_token

    need_token = not load_token()
    print("SETUP MODE (%s): join Wi-Fi '%s' (password '%s') and open http://%s"
          % (reason, config.SETUP_AP_SSID, config.SETUP_AP_PASSWORD, PORTAL_IP))
    sta = network.WLAN(network.STA_IF)
    sta.active(False)
    ap = network.WLAN(network.AP_IF)
    ap.config(essid=config.SETUP_AP_SSID, password=config.SETUP_AP_PASSWORD)
    ap.active(True)
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", 80))
    srv.listen(2)
    srv.settimeout(1)
    deadline = time.ticks_add(time.ticks_ms(), timeout_s * 1000)
    blink = False
    try:
        while time.ticks_diff(deadline, time.ticks_ms()) > 0:
            blink = not blink                    # red LED blinks while in setup mode
            board.red.value(1 if blink else 0)
            try:
                conn, _ = srv.accept()
            except OSError:
                continue
            try:
                conn.settimeout(5)
                req = conn.recv(2048).decode()
                if "Content-Length:" in req or "content-length:" in req:
                    head, _, body = req.partition("\r\n\r\n")
                    want = 0
                    for line in head.split("\r\n"):
                        if line.lower().startswith("content-length:"):
                            want = int(line.split(":", 1)[1].strip())
                    while len(body.encode()) < want:
                        more = conn.recv(1024)
                        if not more:
                            break
                        body += more.decode()
                    req = head + "\r\n\r\n" + body
                known = [n[0] for n in known_networks()]
                status, html, saved = handle(req, known, need_token)
                conn.send("HTTP/1.1 %s\r\nContent-Type: text/html; charset=utf-8\r\nConnection: close\r\n\r\n" % status)
                conn.send(html)
            except Exception as e:
                print("Setup page error:", e)
                saved = None
            finally:
                conn.close()
            if saved:
                add_local_network(saved["ssid"], saved["password"])
                if saved["token"]:
                    save_token(saved["token"])
                print("Saved network '%s'. Restarting..." % saved["ssid"])
                board.signal_ok()
                time.sleep(3)
                machine.reset()
    finally:
        board.red.value(0)
        srv.close()
        ap.active(False)
    print("Setup mode timed out; trying the known networks again.")
