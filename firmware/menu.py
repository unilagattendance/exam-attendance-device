# menu.py - the device's start-up menu.
#
#   1 Enrollment mode     capture fingerprints requested from the web app
#   2 Download a session  load an exam/lecture's students onto the sensor
#   3 Take attendance     run the loaded session (uploads by itself)
#   4 Upload attendance   send the loaded session's log now
#   5 Device info
#
# Choose with the 5-way switch (up/down, centre = select, left = back) or by
# typing the number in Thonny's Shell. main.py starts this on power-up.

import sys
import time
import select

import config
import clock
import names
import session as S
import as608
from as608 import FingerprintError
from board import Board

try:
    from cloud import Cloud, CloudError
except ImportError:  # cloud.py not copied: run offline
    Cloud = None
    CloudError = Exception

FINGER_WORDS = {
    "right_thumb": "RIGHT THUMB", "left_thumb": "LEFT THUMB",
    "right_index": "RIGHT INDEX", "left_index": "LEFT INDEX",
    "right_middle": "RIGHT MIDDLE", "left_middle": "LEFT MIDDLE",
    "right_ring": "RIGHT RING", "left_ring": "LEFT RING",
    "right_little": "RIGHT LITTLE", "left_little": "LEFT LITTLE",
}


class Input:
    """Reads the 5-way switch and typed Shell lines without blocking."""

    def __init__(self, board):
        self.b = board
        self.buf = ""
        self.poll = select.poll()
        self.poll.register(sys.stdin, select.POLLIN)

    def get(self):
        """Returns ('key', name), ('line', text) or None."""
        key = self.b.pressed()
        if key:
            self.b.beep(15)
            return ("key", key)
        while self.poll.poll(0):
            ch = sys.stdin.read(1)
            if ch in "\r\n":
                line, self.buf = self.buf.strip(), ""
                if line:
                    return ("line", line)
            else:
                self.buf += ch
        return None

    def wait(self, timeout_ms=None):
        deadline = time.ticks_add(time.ticks_ms(), timeout_ms) if timeout_ms else None
        while deadline is None or time.ticks_diff(deadline, time.ticks_ms()) > 0:
            ev = self.get()
            if ev:
                return ev
            time.sleep_ms(20)
        return None


def choose(b, inp, title, options):
    """Pick from a list. Returns the index, or None for back/timeout."""
    idx = 0
    print("\n" + title)
    for i, o in enumerate(options):
        print("  {}  {}".format(i + 1, o))
    print("Type a number and press Enter (0 = back).")
    while True:
        top = max(0, idx - 5)
        lines = [title] + [(">" if i == idx else " ") + o[:15] for i, o in enumerate(options)][top:top + 6]
        b.show(*lines, invert_first=True, echo=False)
        ev = inp.wait(120000)
        if ev is None:
            return None
        kind, val = ev
        if kind == "line":
            if val.isdigit() and 1 <= int(val) <= len(options):
                print("> " + options[int(val) - 1])
                return int(val) - 1
            if val in ("0", "q", "back"):
                print("> back")
                return None
            print("Type a number from 1 to", len(options))
        elif val == "up":
            idx = (idx - 1) % len(options)
        elif val == "down":
            idx = (idx + 1) % len(options)
        elif val in ("center", "right"):
            print("> " + options[idx] + "  (switch: " + val + ")")
            return idx
        elif val == "left":
            print("> back  (switch: left)")
            return None


def need_cloud(b, cloud):
    if cloud is None:
        b.show("NO CLOUD LINK", "", "Add wifi_config", "with the token")
        print("No cloud link: copy wifi_config_example.py to wifi_config.py on the Pico,")
        print("add your Wi-Fi and the device token, then restart.")
        b.signal_error()
        time.sleep(2)
        return False
    if not cloud.connected():
        b.show("CONNECTING", "to Wi-Fi...")
        if not cloud.connect():
            b.show("NO WI-FI", "", "Check hotspot", "and password")
            b.signal_error()
            time.sleep(2)
            return False
    return True


# ---------------------------------------------------------------- enrollment
def handle_job(b, cloud, job, timeout_ms=20000):
    """Capture one finger for an enroll request and send it back.
    Returns True when the template reached the database."""
    name = names.short_name(job["surname"], job["other_names"])
    finger = FINGER_WORDS.get(job["finger"], job["finger"].upper())
    print("Request: {} ({}) - {}".format(name, job["matric"], finger))
    prompts = {
        "place": ("ENROLL", name, job["matric"], "", "Place " + finger[:10]),
        "remove": ("ENROLL", name, "", "Remove finger"),
        "again": ("ENROLL", name, "", "Place SAME", "finger again"),
        "processing": ("ENROLL", name, "", "Processing..."),
        "stored": ("ENROLL", name, "", "Saving..."),
    }
    try:
        slot, template = b.fp.enroll(on_status=lambda e: b.show(*prompts[e], invert_first=True),
                                     timeout_ms=timeout_ms)
    except FingerprintError as e:
        reasons = {
            as608.ERR_DUPLICATE: "this finger is already registered on this device",
            as608.ERR_NO_FINGER_TIMEOUT: "no finger was placed in time",
            as608.ENROLL_MISMATCH: "the two scans did not match - use the same finger",
            as608.ERR_LIBRARY_FULL: "the sensor is full",
        }
        reason = reasons.get(e.code, str(e))
        b.show("CAPTURE FAILED", name, "", reason[:16], reason[16:32], reason[32:48], invert_first=True)
        b.signal_error()
        try:
            cloud.finish_job(job["job_id"], error=reason)
        except CloudError as ce:
            print("Could not report the failure:", ce)
        time.sleep(2)
        return False
    try:
        cloud.finish_job(job["job_id"], template=template)
    except CloudError as e:
        b.show("NOT SAVED", name, "", "Upload failed", "Try again", invert_first=True)
        print("Upload of the template failed:", e)
        b.signal_error()
        time.sleep(2)
        return False
    b.show("SAVED", name, job["matric"], "", finger[:16], invert_first=True)
    b.signal_ok()
    time.sleep(1)
    return True


def enroll_mode(b, inp, cloud):
    if not need_cloud(b, cloud):
        return
    print("\nEnrollment mode: tap 'Capture fingerprint' in the web app.")
    print("Press LEFT on the switch or type q + Enter to leave.")
    next_poll = 0
    done = 0
    status = "Waiting for app"
    shown = None
    while True:
        ev = inp.get()
        if ev and (ev == ("key", "left") or (ev[0] == "line" and ev[1] in ("q", "quit", "back"))):
            return
        screen = ("ENROLL MODE", cloud.device_name or "", "", status, "", "Captured: {}".format(done), "LEFT = back")
        if screen != shown:  # redraw only on change
            shown = screen
            b.show(*screen, invert_first=True, echo=False)
        if time.ticks_diff(time.ticks_ms(), next_poll) >= 0:
            next_poll = time.ticks_add(time.ticks_ms(), config.ENROLL_POLL_S * 1000)
            try:
                if not cloud.connected() and not cloud.connect(timeout_s=8):
                    status = "No Wi-Fi"
                    continue
                job = cloud.next_job()
                status = "Waiting for app"
            except CloudError as e:
                print("Enroll check failed:", e)
                status = "No connection"
                continue
            if job:
                if handle_job(b, cloud, job):
                    done += 1
                next_poll = 0
                shown = None
        time.sleep_ms(30)


# ---------------------------------------------------------------- sessions
def download_session(b, inp, cloud):
    if not need_cloud(b, cloud):
        return
    b.show("SESSIONS", "", "Loading...")
    try:
        sessions = cloud.list_sessions()
    except CloudError as e:
        print("Could not list sessions:", e)
        b.show("ERROR", "", "Could not list", "sessions")
        b.signal_error()
        time.sleep(2)
        return
    if not sessions:
        b.show("NO SESSIONS", "", "Schedule one in", "the web app")
        print("No sessions from yesterday to 7 days ahead. Schedule one in the web app.")
        time.sleep(3)
        return
    labels = ["{} {} {}".format(s["date"][5:], s["start"], s["course"]) for s in sessions]
    i = choose(b, inp, "PICK SESSION", labels)
    if i is None:
        return
    sel = sessions[i]
    print("Downloading {} {} on {} {} ({} students)...".format(
        sel["course"], sel["type"], sel["date"], sel["start"], sel["students"]))

    def progress(n, total):
        b.show("DOWNLOADING", sel["course"], "", "Fingerprints", "{} / {}".format(n, total), echo=False)
        print("  fingerprints {} / {}".format(n, total))

    try:
        students, templates = cloud.download_session(b.fp, sel["id"], progress)
    except Exception as e:
        print("Download failed:", e)
        b.show("DOWNLOAD FAILED", "", str(e)[:16], str(e)[16:32])
        b.signal_error()
        time.sleep(3)
        return
    missing = 0
    try:
        data = S.load_data()
        missing = len([s for s in data["students"] if not s["slots"]])
    except Exception:
        pass
    print("Ready: {} students, {} fingerprints loaded.".format(students, templates))
    if missing:
        print("Note: {} students have no fingerprint yet and cannot sign in.".format(missing))
    b.show("SESSION READY", sel["course"], "{} students".format(students), "{} fingerprints".format(templates),
           "{} without".format(missing) if missing else "", "", "Choose Attendance")
    b.signal_ok()
    time.sleep(2)


def upload_now(b, cloud):
    if not need_cloud(b, cloud):
        return
    try:
        data = S.load_data()
    except OSError:
        b.show("NO SESSION", "", "Nothing to send")
        time.sleep(2)
        return
    sid = data["session"]["id"]
    log = S.log_name(sid)
    b.show("UPLOADING", data["session"].get("course", ""), "", "{} lines".format(cloud.pending(log)))
    try:
        accepted, skipped = cloud.upload_log(sid, log)
    except CloudError as e:
        print("Upload failed:", e)
        b.show("UPLOAD FAILED", "", "Try again later")
        b.signal_error()
        time.sleep(2)
        return
    print("Uploaded: {} accepted, {} skipped".format(accepted, skipped))
    b.show("UPLOADED", "", "{} accepted".format(accepted), "{} skipped".format(skipped))
    b.signal_ok()
    time.sleep(2)


def device_info(b, inp, cloud):
    lines = ["DEVICE INFO",
             (cloud.device_name if cloud and cloud.device_name else "not linked")[:16],
             "Wi-Fi: " + ("on" if cloud and cloud.connected() else "off"),
             clock.stamp(clock.now())[:16] if clock.is_set() else "Clock not set"]
    try:
        lines.append("Stored: {}".format(b.fp.template_count()))
    except Exception:
        lines.append("Sensor error")
    try:
        info = S.load_data()["session"]
        lines.append("{} {}".format(info.get("course", ""), info.get("date", "")[5:])[:16])
    except Exception:
        lines.append("No session")
    lines.append("any key = back")
    b.show(*lines, invert_first=True)
    inp.wait(60000)


# ---------------------------------------------------------------- start
def main():
    b = Board()
    b.show("UNILAG", "ATTENDANCE", "", "Starting...")
    if b.start_sensor() is None:
        b.show("SENSOR ERROR", "", "Check wiring")
        print("Sensor error:", b.errors.get("sensor"))
        b.signal_error()
        return
    cloud = None
    if Cloud:
        try:
            cloud = Cloud()
        except CloudError as e:
            print("Working offline:", e)
    if cloud:
        b.show("UNILAG", "ATTENDANCE", "", "Connecting...")
        if cloud.connect():
            try:
                cloud.sync_clock()
                print("Linked as '{}'. Clock: {}".format(cloud.device_name, clock.stamp(clock.now())))
            except CloudError as e:
                print("Server check failed:", e)
                b.show("SERVER ERROR", "", str(e)[:16], str(e)[16:32])
                b.signal_warn()
                time.sleep(3)
    inp = Input(b)
    options = ["Enrollment mode", "Download session", "Take attendance", "Upload now", "Device info"]
    while True:
        i = choose(b, inp, "MAIN MENU", options)
        if i == 0:
            enroll_mode(b, inp, cloud)
        elif i == 1:
            download_session(b, inp, cloud)
        elif i == 2:
            try:
                sid = S.load_data()["session"]["id"]
                from cloud import is_cloud_session
                if not is_cloud_session(sid):
                    print("Note: the loaded session is a LOCAL TEST session (enroll_local.py).")
                    print("      For a real session, choose 'Download session' first.")
                    b.show("LOCAL TEST", "SESSION LOADED", "", "Download a real", "session first?")
                    b.signal_warn()
                    time.sleep(3)
            except Exception:
                pass
            import attendance
            attendance.run(b, cloud)
        elif i == 3:
            upload_now(b, cloud)
        elif i == 4:
            device_info(b, inp, cloud)


if __name__ == "__main__":
    main()
