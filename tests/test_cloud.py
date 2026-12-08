"""PC test for firmware/cloud.py, the device program (device_agent.py) and
phone-controlled attendance (attendance.py).

A fake server stands in for the Supabase device functions (same names,
parameters and answers), and the simulated AS608 from test_as608_sim stands
in for the sensor. Nothing is sent over the network.

Run:   python tests/test_cloud.py
"""
import base64
import json
import os
import sys
import tempfile
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "firmware"))
sys.path.insert(0, HERE)

# ---- MicroPython stand-ins --------------------------------------------------
time.sleep_ms = lambda ms: None
time.ticks_ms = lambda: int(time.monotonic() * 1000)
time.ticks_add = lambda a, b: a + b
time.ticks_diff = lambda a, b: a - b
TOKEN = "test-device-token"
sys.modules["wifi_config"] = types.SimpleNamespace(WIFI_NETWORKS=[("Hotspot", "pw")], DEVICE_TOKEN=TOKEN)

class WLAN:
    dns = "192.168.43.1"
    def __init__(self, mode): self.up = False
    def active(self, on): pass
    def connect(self, ssid, pw): self.up = True
    def isconnected(self): return self.up
    def disconnect(self): self.up = False
    def ifconfig(self, cfg=None):
        if cfg: WLAN.dns = cfg[3]; return None
        return ("192.168.43.20", "255.255.255.0", "192.168.43.1", WLAN.dns)
DNS = {"broken_servers": set(), "fail_first": 0}
def getaddrinfo(host, port):
    if DNS["fail_first"] > 0:
        DNS["fail_first"] -= 1; raise OSError(-2)
    if WLAN.dns in DNS["broken_servers"]:
        raise OSError(-2)
    return [(2, 1, 0, "", ("104.18.38.10", port))]
sys.modules["socket"] = types.SimpleNamespace(getaddrinfo=getaddrinfo)
sys.modules["network"] = types.SimpleNamespace(WLAN=WLAN, STA_IF=0)
RTC_SET = []
sys.modules["machine"] = types.SimpleNamespace(RTC=lambda: types.SimpleNamespace(datetime=RTC_SET.append))

# ---- fake server --------------------------------------------------------------
def tpl_for(n):
    return bytes((n * 13 + i) & 0xFF for i in range(512))

class Server:
    def __init__(self):
        self.calls = []
        self.students = [{"matric": "CSC/2019/045", "surname": "Adeyemi", "other_names": "Tolu Olamide", "fingers": [tpl_for(1), tpl_for(2)]},
                         {"matric": "CSC/2019/046", "surname": "Bello", "other_names": "Musa", "fingers": [tpl_for(3)]},
                         {"matric": "CSC/2019/047", "surname": "Okafor", "other_names": "Ada", "fingers": []}]
        self.session = {"id": "11111111-2222-3333-4444-555555555555", "course": "CSC 401", "title": "Data Structures",
                        "type": "exam", "venue": "LT1", "date": "2026-11-27", "start": "09:00", "duration_min": 180}
        self.attendance = {}
        self.jobs = [{"job_id": "job-1", "finger": "right_thumb", "matric": "CSC/2019/047", "surname": "Okafor", "other_names": "Ada"}]
        self.finished = {}
        self.fail_next = 0
        self.commands, self.acks, self.events, self.state = [], [], [], None
        self.ack_states = []
        self.wifi, self.wifi_rev = [], "none"

    def templates(self):
        rows = []
        for st in sorted(self.students, key=lambda s: s["matric"]):
            for i, t in enumerate(st["fingers"]):
                rows.append({"matric": st["matric"], "finger": "f%d" % i, "template": base64.b64encode(t).decode()})
        return rows

    def handle(self, fn, b):
        self.calls.append(fn)
        if b.get("p_token") != TOKEN:
            return 400, {"message": "invalid or inactive device token"}
        if self.fail_next:
            self.fail_next -= 1
            return 503, {"message": "temporarily unavailable"}
        if fn == "device_hello":
            return 200, {"device_id": "d1", "name": "Device 1 (LT1)", "server_time": "2026-11-27 08:41:07", "timezone": "Africa/Lagos"}
        if fn == "device_list_sessions":
            return 200, [dict(self.session, students=len(self.students))]
        if fn == "device_get_session":
            return 200, {"session": self.session,
                         "students": [{"matric": s["matric"], "surname": s["surname"], "other_names": s["other_names"], "fingers": len(s["fingers"])} for s in self.students],
                         "templates_total": len(self.templates())}
        if fn == "device_get_templates":
            o, l = b["p_offset"], min(b["p_limit"], 50)
            return 200, self.templates()[o:o + l]
        if fn == "device_upload_attendance":
            ok = sk = 0
            for e in b["p_events"]:
                key = (e.get("matric"), e.get("ev"))
                if e.get("ev") not in ("in", "out") or e.get("matric") not in [s["matric"] for s in self.students]:
                    sk += 1; continue
                self.attendance[key] = e["ts"]; ok += 1
            return 200, {"accepted": ok, "skipped": sk}
        if fn == "device_poll":
            if b.get("p_state") is not None:
                self.state = b["p_state"]
            cmds, self.commands = self.commands, []
            return 200, {"commands": cmds, "enroll_pending": bool(self.jobs), "wifi_rev": self.wifi_rev, "server_time": "2026-11-27 09:20:00"}
        if fn == "device_get_wifi":
            return 200, {"rev": self.wifi_rev, "networks": self.wifi}
        if fn == "device_ack_command":
            self.acks.append((b["p_command_id"], b["p_ok"], b.get("p_result")))
            self.ack_states.append(b.get("p_state"))
            if b.get("p_state") is not None:
                self.state = b["p_state"]
            return 200, None
        if fn == "device_report_events":
            self.events.extend(b["p_events"]); return 200, len(b["p_events"])
        if fn == "device_next_enroll_job":
            return 200, (self.jobs.pop(0) if self.jobs else None)
        if fn == "device_finish_enroll_job":
            if b.get("p_error"):
                self.finished[b["p_job_id"]] = ("failed", b["p_error"]); return 200, "failed"
            data = base64.b64decode(b["p_template"])
            self.finished[b["p_job_id"]] = ("done", data); return 200, "done"
        return 404, {"message": "no such function"}

SERVER = Server()

POST_FAILS = {"n": 0}
class Resp:
    def __init__(self, status, body): self.status_code, self.text = status, ("" if body is None else json.dumps(body))
    def close(self): pass

def post(url, headers=None, data=None):
    if POST_FAILS["n"]:
        POST_FAILS["n"] -= 1; raise OSError(-2)
    assert headers["apikey"].startswith("sb_publishable_"), "publishable key header missing"
    fn = url.rsplit("/", 1)[1]
    return Resp(*SERVER.handle(fn, json.loads(data)))
sys.modules["requests"] = types.SimpleNamespace(post=post)

class FakeKeepAlive:            # keepalive.py's client, routed to the fake server
    instances = []
    def __init__(self, host):
        assert host.endswith(".supabase.co"), host
        self.closed = 0; FakeKeepAlive.instances.append(self)
    def post(self, path, body, headers):
        assert path.startswith("/rest/v1/rpc/"), path
        r = post("https://x" + path, headers=headers, data=body)
        return r.status_code, r.text
    def close(self): self.closed += 1
sys.modules["keepalive"] = types.SimpleNamespace(KeepAlive=FakeKeepAlive)
FAKE_KA_BROKEN = {"on": False}
_orig_ka_post = FakeKeepAlive.post
def _ka_post(self, path, body, headers):
    if FAKE_KA_BROKEN["on"]:
        raise OSError(11)          # e.g. TLS not supported this way on an older MicroPython
    return _orig_ka_post(self, path, body, headers)
FakeKeepAlive.post = _ka_post

# ---- the code under test ------------------------------------------------------------
import test_as608_sim as sim
from as608 import AS608
import cloud as C
import session as S

failed = 0
def check(name, cond):
    global failed
    print(("PASS " if cond else "FAIL ") + name)
    if not cond: failed += 1

os.chdir(tempfile.mkdtemp())
c = C.Cloud(log=lambda *a: None)
check("connect", c.connect() and c.connected())
check("sync_clock sets the RTC from server time", c.sync_clock() == "2026-11-27 08:41:07" and RTC_SET[-1][:3] == (2026, 11, 27) and RTC_SET[-1][4:7] == (8, 41, 7))
check("device name learnt", c.device_name == "Device 1 (LT1)")
check("list_sessions", c.list_sessions()[0]["course"] == "CSC 401")

# Download onto a simulated sensor that already holds an old template
sensor = sim.FakeSensor(); fp = AS608(sensor, timeout_ms=200); fp.begin()
fp.load_template_to_slot(tpl_for(99), 7)
C.TEMPLATE_PAGE = 2   # force several pages
steps = []
n_students, n_tpl = c.download_session(fp, SERVER.session["id"], progress=lambda a, b: steps.append((a, b)))
data = S.load_data()
by = {s["matric"]: s["slots"] for s in data["students"]}
check("download counts", (n_students, n_tpl) == (3, 3))
check("old sensor contents cleared (no full erase)", 7 not in sensor.library)
check("templates stored in order", sensor.library == {0: tpl_for(1), 1: tpl_for(2), 2: tpl_for(3)})
check("slot map in session.json", by == {"CSC/2019/045": [0, 1], "CSC/2019/046": [2], "CSC/2019/047": []})
check("paged download with progress", steps == [(2, 3), (3, 3)])
check("session.json keeps the session info", data["session"]["id"] == SERVER.session["id"] and data["session"]["start"] == "09:00")

# The downloaded session runs through the attendance rules
sess = S.Session(data, min_signout_min=30, cutoff_min=30, early_min=60, repeat_s=10)
import clock
t0 = clock.parse("2026-11-27", "08:55")
check("downloaded slot signs in", sess.scan(1, 120, t0).kind == S.IN)
check("student without fingerprint is not on the sensor", "CSC/2019/047" not in [st["matric"] for st in sess.by_slot.values()])

# Upload: sends only new lines, survives a failure, resumes
check("pending before upload", c.pending(sess.log_path) == 1)
check("upload first line", c.upload_log(sess.id, sess.log_path) == (1, 0) and c.pending(sess.log_path) == 0)
sess.scan(2, 110, t0 + 60)   # Bello in
sess.scan(0, 120, t0 + 40 * 60)   # Adeyemi out (40 min later)
with open(sess.log_path, "a") as f:
    f.write('{"ev": "in", "matric": "CSC/20')   # half-written line from a power cut
check("pending counts new lines", c.pending(sess.log_path) == 3)
SERVER.fail_next = 1
try:
    c.upload_log(sess.id, sess.log_path); check("server error raises CloudError", False)
except C.CloudError as e:
    check("server error raises CloudError", "503" in str(e))
check("nothing marked sent after a failure", c.pending(sess.log_path) == 3)
calls_before = SERVER.calls.count("device_upload_attendance")
check("retry uploads the rest", c.upload_log(sess.id, sess.log_path) == (2, 0) and c.pending(sess.log_path) == 0)
check("server has in + out", ("CSC/2019/045", "out") in SERVER.attendance and ("CSC/2019/046", "in") in SERVER.attendance)
check("nothing left -> no request", c.upload_log(sess.id, sess.log_path) == (0, 0) and SERVER.calls.count("device_upload_attendance") == calls_before + 1)
C.UPLOAD_BATCH = 2
sess = S.Session(data, min_signout_min=30, cutoff_min=30, early_min=60, repeat_s=10)   # restart after the power cut
for i in range(5):
    sess._log({"ev": "in", "matric": "CSC/2019/046", "slot": 2, "score": 1, "t": t0 + 100 + i})
before = SERVER.calls.count("device_upload_attendance")
c.upload_log(sess.id, sess.log_path)
check("batches of UPLOAD_BATCH", SERVER.calls.count("device_upload_attendance") - before == 3)

# Wrong token
bad = C.Cloud(log=lambda *a: None); bad.token = "wrong"
try:
    bad.hello(); check("wrong token rejected", False)
except C.CloudError as e:
    check("wrong token rejected", "invalid or inactive device token" in str(e))

# ---- enrollment handler (device_agent.handle_job) with a fake board -------------------------------
sys.modules["board"] = types.SimpleNamespace(Board=object)
import device_agent
class FakeBoard:
    def __init__(self, fp): self.fp, self.screens, self.signals = fp, [], []
    def show(self, *lines, **kw): self.screens.append(lines)
    def signal_ok(self): self.signals.append("ok")
    def signal_error(self): self.signals.append("error")
    def signal_warn(self): self.signals.append("warn")
    def beep(self, *a, **k): pass
device_agent.time.sleep = lambda s: None
fb = FakeBoard(fp)
job = c.next_job()
sensor.script = [5, None, 5]           # place, remove, place again
check("enroll job succeeds", device_agent.handle_job(fb, c, job, timeout_ms=300) is True)
state, tpl = SERVER.finished["job-1"]
check("template reached the server intact", state == "done" and tpl == sim.template_for(5) and len(tpl) == 512)
steps = [e["title"] for e in SERVER.events if e.get("job_id") == "job-1"]
check("app told each capture step", steps[:3] == ["Place the right thumb on the sensor", "Lift the finger", "Place the same finger again"])
check("success signal", fb.signals[-1] == "ok")

sensor.script = [5]                    # Okafor's finger again: already on the sensor from job-1
job2 = {"job_id": "job-2", "finger": "left_thumb", "matric": "CSC/2019/048", "surname": "Usman", "other_names": "Fatima"}
check("duplicate finger reported as failure", device_agent.handle_job(fb, c, job2, timeout_ms=300) is False)
check("server told why", SERVER.finished["job-2"] == ("failed", "this finger is already registered on this device"))

sensor.finger = None; sensor.script = []
job3 = {"job_id": "job-3", "finger": "right_index", "matric": "CSC/2019/048", "surname": "Usman", "other_names": "Fatima"}
check("no finger -> failure", device_agent.handle_job(fb, c, job3, timeout_ms=200) is False and SERVER.finished["job-3"][1] == "no finger was placed in time")

SERVER.fail_next = 1                   # one flaky reply while sending the template
sensor.script = [8, None, 8]
job4 = {"job_id": "job-4", "finger": "right_thumb", "matric": "CSC/2019/049", "surname": "Eze", "other_names": "Chidi"}
check("template upload retried after a flaky reply", device_agent.handle_job(fb, c, job4, timeout_ms=300) is True and SERVER.finished["job-4"][0] == "done")

# ---- DNS problems right after joining Wi-Fi ---------------------------------------------------
d = C.Cloud(log=lambda *a: None)
DNS["fail_first"] = 3                      # lookups fail for the first 3 seconds
check("waits for DNS after joining", d.connect() is True and WLAN.dns == "192.168.43.1")
d.wlan.up = False
DNS["broken_servers"] = {"192.168.43.1"}   # hotspot's DNS never answers
check("falls back to public DNS", d.connect() is True and WLAN.dns == "8.8.8.8")
d.wlan.up = False; WLAN.dns = "192.168.43.1"
DNS["broken_servers"] = {"192.168.43.1", "8.8.8.8", "1.1.1.1"}   # no internet at all
check("no internet -> connect() is False", d.connect() is False)
DNS["broken_servers"] = set(); WLAN.dns = "192.168.43.1"
POST_FAILS["n"] = 2                        # two failed lookups, then it works
check("request retried after DNS errors", d.hello()["name"] == "Device 1 (LT1)")
POST_FAILS["n"] = 6                        # every try fails (fast and plain connection)
try:
    d.hello(); check("persistent DNS failure explained", False)
except C.CloudError as e:
    check("persistent DNS failure explained", "DNS lookup failed" in str(e))
POST_FAILS["n"] = 0

# ---- no full erase; leftovers removed in ranges -----------------------------------------------------
import cloud as _c
check("slot ranges", _c._ranges([9, 3, 4, 5, 12, 13]) == [(3, 3), (9, 1), (12, 2)])
s3 = sim.FakeSensor(); fp3 = AS608(s3, timeout_ms=100); fp3.begin()
for k in (0, 1, 2, 3, 4, 8, 9): s3.library[k] = tpl_for(50 + k)
seen = []
o3 = s3._command
def spy(p): seen.append(p[0]); o3(p)
s3._command = spy
c.download_session(fp3, SERVER.session["id"])
check("download never sends the slow 'empty library'", 0x0D not in seen)
check("only the session's fingerprints remain", sorted(s3.library) == [0, 1, 2] and s3.library[0] == tpl_for(1))

# ---- the sensor goes quiet during a download ------------------------------------------------------
s2 = sim.FakeSensor(); fp2 = AS608(s2, timeout_ms=100); fp2.begin()
orig = s2._command
drop = {"store": 1}
def flaky(p):
    if p[0] == 0x06 and drop["store"] > 0:   # swallow one "store template" reply
        drop["store"] -= 1
        return
    orig(p)
s2._command = flaky
check("download recovers when the sensor misses one reply",
      c.download_session(fp2, SERVER.session["id"])[1] == 3 and len(s2.library) == 3)
drop["store"] = 99                           # sensor never answers again
s2.library.clear()
try:
    c.download_session(fp2, SERVER.session["id"]); check("persistent sensor failure named", False)
except C.CloudError as e:
    check("persistent sensor failure named", "loading fingerprint 1 of 3" in str(e) and "store template" in str(e))

# ---- phone-controlled attendance --------------------------------------------------------------
import attendance
fb.touch = None
os.chdir(tempfile.mkdtemp())                     # a fresh log for this part
sess = S.Session(data, min_signout_min=30, cutoff_min=30, early_min=60, repeat_s=10)
app = attendance.App(fb, sess, c)
SERVER.events.clear()
sess.scan(1, 120, t0)                            # Adeyemi in at 08:55
app.show_result(sess.scan(1, 120, t0 + 75 * 60))   # Adeyemi out 75 min later
app.flush_events()
ev = SERVER.events[-1]
check("scan result sent to the app", ev["title"].startswith("SIGNED OUT") and ev["matric"] == "CSC/2019/045" and ev["session_id"] == sess.id)
check("event carries device time", ev["device_time"].startswith("2026"))

SERVER.commands = [{"id": "c1", "command": "allow_late"}, {"id": "c2", "command": "allow_early_out"}]
check("talk() applies app commands", app.talk() is None and sess.late_ok and sess.early_out_next)
check("commands acknowledged", [a[0] for a in SERVER.acks[-2:]] == ["c1", "c2"] and all(a[1] for a in SERVER.acks[-2:]))
check("command result carries the new state", SERVER.ack_states[-2] and SERVER.ack_states[-2].get("late_ok") is True and SERVER.ack_states[-1].get("early_next") is True)
app.talk()                                       # next check-in reports the new state
check("device state reported", SERVER.state["mode"] == "attendance" and SERVER.state["late_ok"] is True and SERVER.state["expected"] == 3)
check("app sees the late sign-in notice", any(e["title"] == "LATE SIGN-IN ALLOWED" for e in SERVER.events))
SERVER.commands = [{"id": "c3", "command": "end_session"}]
app.talk()
check("end_session from the app", sess.ended and SERVER.acks[-1][:2] == ("c3", True))
SERVER.commands = [{"id": "c4", "command": "start_session", "session_id": "99999999-8888-7777-6666-555555555555"}]
check("start another session -> switch", app.talk() == ("switch", "99999999-8888-7777-6666-555555555555"))
SERVER.commands = [{"id": "c5", "command": "stop"}]
check("stop from the app", app.talk() == "stop")

c.wlan.up = False
c.connect = lambda timeout_s=20: False          # hall without signal
n_before = len(SERVER.events)
app.next_connect = 0
app.show_result(sess.scan(0, 120, t0 + 200 * 60))
check("offline: results kept for later", app.talk() is None and len(app.events) >= 1 and len(SERVER.events) == n_before)
c.connect = lambda timeout_s=20: True; c.wlan.up = True
app.flush_events()
check("back online: queued results delivered", len(app.events) == 0 and len(SERVER.events) > n_before)

# ---- the device program: loading a session on command ----------------------------------------------
ok, msg = device_agent.start_session(fb, c, SERVER.session["id"])
check("start_session downloads and reports", ok and msg.startswith("3 students, 3 fingerprints") and device_agent.load_state()["mode"] == "attendance")
check("loading progress shown in the app", any(e["title"] == "LOADING SESSION" and "Fingerprints" in e["detail"] for e in SERVER.events))
device_agent.save_state("idle")
check("idle state reports sensor count", device_agent.idle_state(fb)["fingerprints_on_sensor"] >= 3)

# ---- Wi-Fi from the web app --------------------------------------------------------------------
SERVER.wifi = [{"ssid": "LT1 Hotspot", "password": "lt1-pass-123"}, {"ssid": "Dept Office", "password": "office-pass-9"}]
SERVER.wifi_rev = "rev-2"
c.poll({"mode": "idle"})
check("app's networks fetched when they change", c.wifi_rev == "rev-2" and C.load_wifi_store()["app"][0] == ["LT1 Hotspot", "lt1-pass-123"])
n_calls = SERVER.calls.count("device_get_wifi")
c.poll({"mode": "idle"})
check("not fetched again when unchanged", SERVER.calls.count("device_get_wifi") == n_calls)
check("known networks include app + wifi_config", c.known_ssids() == ["LT1 Hotspot", "Dept Office", "Hotspot"])
C.add_local_network("Venue B", "venue-b-pass")
check("network from the set-up page tried first", c.known_ssids()[0] == "Venue B")
c.wlan.up = False
del c.connect                                    # use the real connect again
check("connect uses the list and remembers the network", c.connect() and c.ssid == "Venue B" and C.load_wifi_store()["last_ok"] == "Venue B")
check("device state reports its Wi-Fi", device_agent.idle_state(fb, c)["wifi"] == "Venue B" and "LT1 Hotspot" in device_agent.idle_state(fb, c)["networks"])

# ---- the set-up page (no networking needed) ------------------------------------------------------
import setup_portal as P
check("form decoding", P.parse_form("ssid=My+Hotspot%21&password=p%40ss+word1") == {"ssid": "My Hotspot!", "password": "p@ss word1"})
st_, html, saved = P.handle("GET / HTTP/1.1\r\nHost: 192.168.4.1\r\n\r\n", ["LT1 Hotspot"], False)
check("set-up page shows the form and known networks", "Save and connect" in html and "LT1 Hotspot" in html and saved is None)
st_, html, saved = P.handle("POST /save HTTP/1.1\r\nContent-Length: 30\r\n\r\nssid=Hall+C&password=short", [], False)
check("short password refused", saved is None and "8 to 63" in html)
st_, html, saved = P.handle("POST /save HTTP/1.1\r\n\r\nssid=Hall+C&password=long-enough-1", [], True)
check("new device must give a token", saved is None and "token" in html)
st_, html, saved = P.handle("POST /save HTTP/1.1\r\n\r\nssid=Hall+C&password=long-enough-1&token=abc123", [], True)
check("valid form saved", saved == {"ssid": "Hall C", "password": "long-enough-1", "token": "abc123"} and "restart" in html)
check("page escapes network names", "&lt;b&gt;" in P.render_page(["<b>x"]))
C.save_token("tok-from-page")
check("token from the set-up page is used", C.load_token() == TOKEN)   # wifi_config's token still wins when set
sys.modules["wifi_config"].DEVICE_TOKEN = ""
check("token from the set-up page when wifi_config has none", C.load_token() == "tok-from-page")
sys.modules["wifi_config"].DEVICE_TOKEN = TOKEN

# ---- fallback when the kept-open connection does not work on this Pico
FAKE_KA_BROKEN["on"] = True
fb_cloud = C.Cloud(log=lambda *a: None)
fb_cloud.connect()
info = fb_cloud.hello()
check("one failure does not switch off the fast connection", info.get("name") and fb_cloud.ka is not None)
fb_cloud.hello(); fb_cloud.hello()
check("falls back to one connection per call after 3 in a row", fb_cloud.ka is None)
check("keeps working after the fallback", fb_cloud.hello().get("name") is not None)
FAKE_KA_BROKEN["on"] = False

print("\n{} failure(s)".format(failed))
sys.exit(1 if failed else 0)
