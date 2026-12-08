# cloud.py - the device's link to the Supabase database over Wi-Fi.
#
# Every call goes to a database function (see supabase/README.md) with the
# project's publishable key and this device's secret token, which lives in
# wifi_config.py (never on GitHub). The device works without the cloud; these
# calls are used before a session (download), after it (upload) and for
# enrollment requests from the web app.

import json
import time

import config
import clock

try:
    import ubinascii as binascii
except ImportError:
    import binascii

try:
    import requests
except ImportError:  # older MicroPython
    import urequests as requests

UPLOAD_BATCH = 20       # log lines per upload request
TEMPLATE_PAGE = 10      # templates per download request (keeps memory use small)


class CloudError(Exception):
    pass


def _ranges(nums):
    """[3, 4, 5, 9] -> [(3, 3), (9, 1)]: runs of consecutive slots."""
    out = []
    for n in sorted(nums):
        if out and n == out[-1][0] + out[-1][1]:
            out[-1] = (out[-1][0], out[-1][1] + 1)
        else:
            out.append((n, 1))
    return out


def is_cloud_session(session_id):
    """Sessions downloaded from the web app have a UUID id
    (8-4-4-4-12 hex digits). Local test sessions from enroll_local.py do not."""
    parts = str(session_id).split("-")
    if [len(x) for x in parts] != [8, 4, 4, 4, 12]:
        return False
    return all(c in "0123456789abcdefABCDEF" for c in "".join(parts))


WIFI_FILE = "wifi_networks.json"     # networks from the web app and the setup page
TOKEN_FILE = "device_token.json"     # token typed into the setup page


def load_wifi_store():
    try:
        with open(WIFI_FILE) as f:
            d = json.loads(f.read())
    except Exception:
        d = {}
    d.setdefault("app", [])      # [[ssid, password], ...] from the web app
    d.setdefault("local", [])    # from the device's setup page, newest first
    d.setdefault("rev", None)
    d.setdefault("last_ok", None)
    return d


def save_wifi_store(d):
    with open(WIFI_FILE, "w") as f:
        f.write(json.dumps(d))


def add_local_network(ssid, password):
    """Used by the setup page: remember a network typed in on the device."""
    d = load_wifi_store()
    d["local"] = [[ssid, password]] + [n for n in d["local"] if n[0] != ssid]
    d["local"] = d["local"][:5]
    d["last_ok"] = ssid
    save_wifi_store(d)


def save_token(token):
    with open(TOKEN_FILE, "w") as f:
        f.write(json.dumps({"token": token.strip()}))


def load_token():
    try:
        import wifi_config
        t = getattr(wifi_config, "DEVICE_TOKEN", "")
        if t and "paste" not in t:
            return t
    except ImportError:
        pass
    try:
        with open(TOKEN_FILE) as f:
            return json.loads(f.read()).get("token") or ""
    except Exception:
        return ""


def known_networks():
    """All networks the device may use, most promising first:
    the last one that worked, then the setup page's, the app's, wifi_config's."""
    d = load_wifi_store()
    nets = list(d["local"]) + list(d["app"])
    try:
        import wifi_config
        nets += [list(n) for n in getattr(wifi_config, "WIFI_NETWORKS", [])]
    except ImportError:
        pass
    seen, out = set(), []
    for ssid, pw in nets:
        if ssid and ssid not in seen and "MyPhoneHotspot" != ssid:
            seen.add(ssid)
            out.append((ssid, pw))
    if d["last_ok"]:
        out.sort(key=lambda n: 0 if n[0] == d["last_ok"] else 1)
    return out


class Cloud:
    def __init__(self, log=print):
        self.log = log
        self.token = load_token()
        if not self.token:
            raise CloudError("no device token - set it on the device's setup page or in wifi_config.py")
        self.networks = known_networks()
        self.ssid = None        # network currently in use
        self.wifi_rev = load_wifi_store()["rev"]
        self.url = config.SUPABASE_URL.rstrip("/") + "/rest/v1/rpc/"
        self.host = config.SUPABASE_URL.split("//", 1)[-1].split("/", 1)[0]
        self.headers = {"apikey": config.SUPABASE_KEY, "Content-Type": "application/json"}
        self.path = "/" + self.url.split("//", 1)[-1].split("/", 1)[1]
        try:
            from keepalive import KeepAlive
            self.ka = KeepAlive(self.host)      # one connection, reused for every call
            self.ka_fails = 0
        except ImportError:
            self.ka = None                      # keepalive.py not copied: one connection per call
        self.wlan = None
        self.device_name = None
        self.last_sync = None   # epoch of the last successful upload

    # ---- Wi-Fi ---------------------------------------------------------
    def connected(self):
        return bool(self.wlan and self.wlan.isconnected())

    def connect(self, timeout_s=20):
        """Join the first reachable network from wifi_config. Returns True/False."""
        if self.connected():
            return True
        self.close()                # the old connection died with the Wi-Fi
        import network
        self.wlan = network.WLAN(network.STA_IF)
        self.wlan.active(True)
        try:
            self.wlan.config(pm=0xa11140)   # Wi-Fi power saving off: keeps the link steady
        except Exception:
            pass
        self.networks = known_networks()
        if not self.networks:
            self.log("Wi-Fi: no networks known yet - use the setup page")
            return False
        for ssid, password in self.networks:
            self.log("Wi-Fi: connecting to", ssid)
            self.wlan.connect(ssid, password)
            for _ in range(timeout_s * 10):
                if self.wlan.isconnected():
                    self.log("Wi-Fi: connected, IP", self.wlan.ifconfig()[0])
                    if self._wait_for_internet():
                        self.ssid = ssid
                        d = load_wifi_store()
                        if d["last_ok"] != ssid:
                            d["last_ok"] = ssid
                            save_wifi_store(d)
                        return True
                    break
                time.sleep_ms(100)
            self.wlan.disconnect()
        self.log("Wi-Fi: no network reachable")
        return False

    def known_ssids(self):
        return [n[0] for n in known_networks()]

    def refresh_wifi(self):
        """Fetch the network list saved in the web app (when it changed)."""
        data = self.rpc("device_get_wifi") or {}
        d = load_wifi_store()
        d["app"] = [[n["ssid"], n["password"]] for n in data.get("networks", [])]
        d["rev"] = data.get("rev")
        save_wifi_store(d)
        self.wifi_rev = d["rev"]
        self.networks = known_networks()
        self.log("Wi-Fi networks from the app:", ", ".join(n[0] for n in d["app"]) or "(none)")
        return d["app"]

    def _dns_ok(self):
        import socket
        try:
            socket.getaddrinfo(self.host, 443)
            return True
        except Exception:
            return False

    def _wait_for_internet(self):
        """Right after joining, name lookups (DNS) can fail for a few seconds,
        and some hotspots give a DNS server that does not answer. Wait, then
        fall back to public DNS servers. Returns True when the server's name
        can be looked up."""
        for _ in range(8):
            if self._dns_ok():
                return True
            time.sleep_ms(1000)
        ip, mask, gw, dns = self.wlan.ifconfig()
        for public in ("8.8.8.8", "1.1.1.1"):
            self.log("Wi-Fi: DNS server %s not answering, trying %s" % (dns, public))
            self.wlan.ifconfig((ip, mask, gw, public))
            for _ in range(4):
                if self._dns_ok():
                    return True
                time.sleep_ms(1000)
        self.log("Wi-Fi: connected, but the internet cannot be reached.")
        self.log("       Check the hotspot has mobile data / internet access.")
        return False

    # ---- calls -----------------------------------------------------------
    def close(self):
        """Drop the open server connection (e.g. before Wi-Fi changes)."""
        if self.ka:
            self.ka.close()

    def _post(self, fn, data):
        if self.ka:
            try:
                out = self.ka.post(self.path + fn, data, self.headers)
                self.ka_fails = 0
                return out
            except Exception as e:
                ka_error = e
            # Try the old way (a new connection for this call). If it works
            # where the kept-open connection keeps failing (e.g. an older
            # MicroPython), switch to the old way for good.
            r = requests.post(self.url + fn, headers=self.headers, data=data)
            self.ka_fails += 1
            if self.ka_fails >= 3:
                self.log("Fast connection not working (%s); using one connection per call." % ka_error)
                self.ka.close()
                self.ka = None
        else:
            r = requests.post(self.url + fn, headers=self.headers, data=data)
        try:
            return r.status_code, r.text
        finally:
            r.close()

    def rpc(self, fn, **params):
        body = {"p_token": self.token}
        for k, v in params.items():
            body["p_" + k] = v
        data = json.dumps(body)
        for attempt in range(3):
            try:
                status, text = self._post(fn, data)
                break
            except Exception as e:
                code = e.args[0] if getattr(e, "args", None) else None
                if code == -2:
                    err = "cannot find the server (DNS lookup failed) - does the hotspot have internet?"
                else:
                    err = "network error: %s" % e
                if attempt == 2:
                    raise CloudError(err)
                time.sleep_ms(1000)
        if status >= 300:
            try:
                msg = json.loads(text).get("message", text)
            except Exception:
                msg = text
            raise CloudError("%s failed (%d): %s" % (fn, status, msg))
        return json.loads(text) if text else None

    def hello(self):
        """Confirms the token; returns {'name', 'server_time', ...}."""
        info = self.rpc("device_hello")
        self.device_name = info.get("name")
        return info

    def sync_clock(self):
        """Set the Pico's clock from the server (local time of the department)."""
        info = self.hello()
        st = info["server_time"]                      # 'YYYY-MM-DD HH:MM:SS'
        e = clock.parse(st[:10], st[11:16]) + int(st[17:19])
        clock.set_rtc(e)
        return st

    def list_sessions(self):
        return self.rpc("device_list_sessions") or []

    # ---- session download ---------------------------------------------------
    def download_session(self, fp, session_id, progress=None, path="session.json"):
        """Load a session's students and fingerprints onto the device.
        Empties the sensor library, stores each template in a slot, and writes
        session.json in the format attendance.py uses. Returns (students, templates)."""
        data = self.rpc("device_get_session", session_id=session_id)
        total = int(data.get("templates_total") or 0)
        if fp.capacity and total > fp.capacity:
            raise CloudError("session has %d templates; sensor holds %d" % (total, fp.capacity))
        # No full erase (it can keep the sensor busy for many seconds): each new
        # fingerprint overwrites its slot, and leftover slots are deleted after.

        slots = {}
        slot = 0
        offset = 0
        while offset < total:
            page = self.rpc("device_get_templates", session_id=session_id,
                            offset=offset, limit=TEMPLATE_PAGE) or []
            if not page:
                break
            for t in page:
                tpl = binascii.a2b_base64(t["template"])
                if len(tpl) != 512:
                    self.log("skipping a bad template for", t.get("matric"))
                    continue
                code = self._sensor_step(fp, "loading fingerprint %d of %d" % (slot + 1, total),
                                         lambda: fp.load_template_to_slot(tpl, slot))
                if code != 0:
                    raise CloudError("sensor refused fingerprint %d (code %d)" % (slot + 1, code))
                slots.setdefault(t["matric"], []).append(slot)
                slot += 1
            offset += len(page)
            if progress:
                progress(offset, total)

        leftovers = [u for u in self._sensor_step(fp, "checking the sensor's slots", fp.used_slots) if u >= slot]
        for start, count in _ranges(leftovers):
            code = self._sensor_step(fp, "clearing old fingerprints", lambda: fp.delete(start, count))
            if code != 0:
                raise CloudError("could not clear old fingerprints (code %d)" % code)

        students = []
        for st in data["students"]:
            students.append({"matric": st["matric"], "surname": st["surname"],
                             "other_names": st["other_names"],
                             "slots": slots.get(st["matric"], [])})
        with open(path, "w") as f:
            f.write(json.dumps({"session": data["session"], "students": students}))
        return len(students), slot

    def _sensor_step(self, fp, what, step):
        """Run one sensor step; if the sensor stops answering, resync and try
        once more. Raises CloudError naming the step if it still fails."""
        from as608 import FingerprintError
        for attempt in (1, 2):
            try:
                return step()
            except FingerprintError as e:
                self.log("Sensor problem while %s: %s" % (what, e))
                if attempt == 2 or not fp.resync():
                    raise CloudError("sensor stopped answering while %s (%s) - check the sensor wires" % (what, e))
                self.log("  sensor answering again, retrying")

    # ---- attendance upload ---------------------------------------------------
    @staticmethod
    def _sent_path(log_path):
        return log_path + ".sent"

    def pending(self, log_path):
        """Number of log lines not yet uploaded."""
        try:
            with open(log_path) as f:
                total = len([l for l in f.read().split("\n") if l.strip()])
        except OSError:
            return 0
        return max(0, total - self._sent_count(log_path))

    def _sent_count(self, log_path):
        try:
            with open(self._sent_path(log_path)) as f:
                return int(f.read().strip() or 0)
        except (OSError, ValueError):
            return 0

    def upload_log(self, session_id, log_path):
        """Send log lines not yet uploaded, in batches. Safe to repeat: the
        server ignores lines it already has. Returns (accepted, skipped)."""
        try:
            with open(log_path) as f:
                lines = [l for l in f.read().split("\n") if l.strip()]
        except OSError:
            return 0, 0
        done = self._sent_count(log_path)
        accepted = skipped = 0
        while done < len(lines):
            batch = []
            for line in lines[done:done + UPLOAD_BATCH]:
                try:
                    batch.append(json.loads(line))
                except ValueError:
                    pass  # a line cut short by a power failure
            n = len(lines[done:done + UPLOAD_BATCH])
            if batch:
                res = self.rpc("device_upload_attendance", session_id=session_id, events=batch)
                accepted += res.get("accepted", 0)
                skipped += res.get("skipped", 0)
            done += n
            with open(self._sent_path(log_path), "w") as f:
                f.write(str(done))
        self.last_sync = clock.now()
        return accepted, skipped

    # ---- control from the web app ---------------------------------------------
    def poll(self, state=None):
        """Report what the device is doing; returns {'commands': [...],
        'enroll_pending': bool, 'server_time': '...'}."""
        reply = self.rpc("device_poll", state=state) or {}
        rev = reply.get("wifi_rev")
        if rev and rev != self.wifi_rev:
            try:
                self.refresh_wifi()
            except Exception as e:
                self.log("Could not fetch the Wi-Fi list:", e)
        return reply

    def ack(self, command_id, ok, result=None, state=None):
        """Report a command's result; with state, the app's controls update at once."""
        if state is None:
            return self.rpc("device_ack_command", command_id=command_id, ok=bool(ok), result=result)
        return self.rpc("device_ack_command", command_id=command_id, ok=bool(ok), result=result, state=state)

    def report_events(self, events):
        """Send what the device's screen used to show (scan results, steps)."""
        if events:
            return self.rpc("device_report_events", events=events)
        return 0

    # ---- enrollment requests from the web app ---------------------------------
    def next_job(self):
        return self.rpc("device_next_enroll_job")

    def finish_job(self, job_id, template=None, error=None):
        params = {"job_id": job_id}
        if template is not None:
            params["template"] = binascii.b2a_base64(template).decode().strip()
        if error is not None:
            params["error"] = error
        for attempt in range(3):   # the template matters: retry on a flaky link
            try:
                return self.rpc("device_finish_enroll_job", **params)
            except CloudError as e:
                if attempt == 2:
                    raise
                self.log("retrying finish_job:", e)
                time.sleep(2)
