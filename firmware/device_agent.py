# device_agent.py - the device's main program. It has no screen and no
# buttons: everything is controlled from the web app.
#
#   Waiting (idle)   checks the server every POLL_EVERY_S seconds for
#                    - fingerprint capture requests (student pages in the app)
#                    - commands: "Start on device" for a session
#   Attendance       runs the session; scan results appear live in the app;
#                    takes the app's commands (late sign-in, early sign-out,
#                    end session, stop)
#
# The device remembers a running session in device_state.json, so after a
# power cut it goes straight back to taking attendance, even with no Wi-Fi.
# Wi-Fi networks come from the web app (Devices page) or, when no known
# network is reachable, from the device's own set-up page (setup_portal.py).
# The LEDs and buzzer (optional) show the student each result.

import json
import time

import config
import clock
import names
import session as S
import as608
import attendance
from as608 import FingerprintError
from board import Board
from cloud import Cloud, CloudError

STATE_FILE = "device_state.json"

FINGER_WORDS = {
    "right_thumb": "right thumb", "left_thumb": "left thumb",
    "right_index": "right index finger", "left_index": "left index finger",
    "right_middle": "right middle finger", "left_middle": "left middle finger",
    "right_ring": "right ring finger", "left_ring": "left ring finger",
    "right_little": "right little finger", "left_little": "left little finger",
}


def save_state(mode, session_id=None):
    with open(STATE_FILE, "w") as f:
        f.write(json.dumps({"mode": mode, "session_id": session_id}))


def load_state():
    try:
        with open(STATE_FILE) as f:
            return json.loads(f.read())
    except Exception:
        return {"mode": "idle"}


def report(cloud, kind, title, detail="", job_id=None, session_id=None, matric=None):
    """Send one event to the app straight away (prints it too)."""
    print(title + (" | " + detail if detail else ""))
    try:
        cloud.report_events([{"kind": kind, "title": title, "detail": detail, "job_id": job_id or "",
                              "session_id": session_id or "", "matric": matric,
                              "device_time": clock.stamp(clock.now())}])
    except Exception as e:
        print("  (could not send to the app: %s)" % e)


# ---------------------------------------------------------------- enrollment
def handle_job(b, cloud, job, timeout_ms=20000):
    """Capture one finger for a request from the app and send it back.
    Each step is reported, so the app shows what the student should do."""
    jid = job["job_id"]
    name = names.short_name(job["surname"], job["other_names"])
    finger = FINGER_WORDS.get(job["finger"], job["finger"].replace("_", " "))
    steps = {
        "place": ("Place the %s on the sensor" % finger, ""),
        "remove": ("Lift the finger", ""),
        "again": ("Place the same finger again", ""),
        "processing": ("Processing...", ""),
        "stored": ("Saving...", ""),
    }

    def on_status(step):
        title, detail = steps[step]
        report(cloud, "enroll_step", title, detail, job_id=jid, matric=job["matric"])
        if step in ("place", "again"):
            b.beep(40)

    print("Capture request: {} ({}) - {}".format(name, job["matric"], finger))
    try:
        slot, template = b.fp.enroll(on_status=on_status, timeout_ms=timeout_ms)
    except FingerprintError as e:
        reasons = {
            as608.ERR_DUPLICATE: "this finger is already registered on this device",
            as608.ERR_NO_FINGER_TIMEOUT: "no finger was placed in time",
            as608.ENROLL_MISMATCH: "the two scans did not match - use the same finger",
            as608.ERR_LIBRARY_FULL: "the sensor is full",
        }
        reason = reasons.get(e.code, str(e))
        b.signal_error()
        try:
            cloud.finish_job(jid, error=reason)
        except CloudError as ce:
            print("Could not report the failure:", ce)
        print("Capture failed:", reason)
        return False
    try:
        cloud.finish_job(jid, template=template)
    except CloudError as e:
        b.signal_error()
        print("Upload of the template failed:", e)
        return False
    b.signal_ok()
    print("Saved.")
    return True


# ---------------------------------------------------------------- sessions
def start_session(b, cloud, session_id):
    """Download a session onto the sensor. Returns (ok, message)."""
    report(cloud, "info", "LOADING SESSION", "Downloading students and fingerprints", session_id=session_id)

    def progress(n, total):
        report(cloud, "info", "LOADING SESSION", "Fingerprints {} of {}".format(n, total), session_id=session_id)

    try:
        students, templates = cloud.download_session(b.fp, session_id, progress)
    except Exception as e:
        report(cloud, "error", "COULD NOT LOAD SESSION", str(e)[:180], session_id=session_id)
        b.signal_error()
        return False, "download failed: %s" % e
    missing = 0
    try:
        missing = len([s for s in S.load_data()["students"] if not s["slots"]])
    except Exception:
        pass
    msg = "{} students, {} fingerprints".format(students, templates)
    if missing:
        msg += ", {} without a fingerprint".format(missing)
    save_state("attendance", session_id)
    b.signal_ok()
    return True, msg


def run_attendance(b, cloud):
    """Run the loaded session until the app stops it. Returns the next
    action: None (go idle) or ('switch', session_id)."""
    try:
        sess = attendance.load_session()
    except Exception as e:
        print("No session loaded:", e)
        save_state("idle")
        return None
    print("Taking attendance: {} {} ({} students)".format(sess.course, sess.type, len(sess.students)))
    app = attendance.App(b, sess, cloud)
    result = app.run()
    if result == "quit":       # typed in Thonny: keep the session for next start
        raise KeyboardInterrupt
    save_state("idle")
    if isinstance(result, tuple):
        return result
    return None


# ---------------------------------------------------------------- idle
def wifi_state(cloud):
    return {"wifi": cloud.ssid, "networks": cloud.known_ssids()}


def idle_state(b, cloud=None):
    st = {"mode": "idle", "clock": clock.stamp(clock.now()) if clock.is_set() else None}
    if cloud:
        st.update(wifi_state(cloud))
    try:
        st["fingerprints_on_sensor"] = b.fp.template_count()
    except Exception:
        pass
    try:
        info = S.load_data()["session"]
        st["loaded_session"] = info.get("id")
    except Exception:
        pass
    return st


def idle_loop(b, cloud):
    """Wait for the app. Returns ('switch', session_id) to start a session."""
    print("Waiting for the web app (capture requests and 'Start on device').")
    next_clock = 0
    failed = 0
    active_until = time.ticks_add(time.ticks_ms(), config.POLL_FAST_FOR_S * 1000)
    while True:
        if not cloud.connected() and not cloud.connect(timeout_s=10):
            failed += 1
            b.signal_warn()
            if failed >= config.SETUP_AFTER_FAILED_TRIES:
                import setup_portal
                setup_portal.run(b, "no known Wi-Fi network reachable")
                failed = 0
            else:
                time.sleep(10)
            continue
        failed = 0
        try:
            reply = cloud.poll(idle_state(b, cloud))
        except CloudError as e:
            print("Server check failed:", e)
            time.sleep(5)
            continue
        if time.ticks_diff(time.ticks_ms(), next_clock) >= 0 and reply.get("server_time"):
            next_clock = time.ticks_add(time.ticks_ms(), 600000)   # every 10 minutes
            st = reply["server_time"]
            try:
                clock.set_rtc(clock.parse(st[:10], st[11:16]) + int(st[17:19]))
            except Exception:
                pass
        if reply.get("commands") or reply.get("enroll_pending"):
            active_until = time.ticks_add(time.ticks_ms(), config.POLL_FAST_FOR_S * 1000)
        for cmd in reply.get("commands", []):
            c = cmd.get("command")
            if c == "start_session" and cmd.get("session_id"):
                ok, msg = start_session(b, cloud, cmd["session_id"])
                cloud.ack(cmd["id"], ok, msg)
                if ok:
                    report(cloud, "info", "SESSION LOADED", msg, session_id=cmd["session_id"])
                    return ("run", cmd["session_id"])
            elif c == "stop":
                cloud.ack(cmd["id"], True, "already idle")
            else:
                cloud.ack(cmd["id"], False, "no session is running - press 'Start on device' first")
        if reply.get("enroll_pending"):
            try:
                job = cloud.next_job()
            except CloudError as e:
                print("Could not fetch the capture request:", e)
                job = None
            if job:
                handle_job(b, cloud, job)
                continue
        # Check every second while staff are using it; less often when it
        # has been left waiting (saves mobile data on the hotspot).
        fast = time.ticks_diff(active_until, time.ticks_ms()) > 0
        time.sleep(config.POLL_EVERY_S if fast else config.POLL_IDLE_S)


# ---------------------------------------------------------------- start
def main():
    b = Board()
    print("UNILAG Attendance device starting...")
    while b.start_sensor() is None:
        print("Sensor error:", b.errors.get("sensor"), "- check the wiring; retrying in 10 s")
        b.signal_error()
        time.sleep(10)
    while True:
        try:
            cloud = Cloud()
            break
        except CloudError as e:           # no token yet: the set-up page asks for it
            print("Cannot start:", e)
            import setup_portal
            setup_portal.run(b, "device token not set")
    if cloud.connect():
        try:
            cloud.sync_clock()
            print("Linked as '{}'. Clock: {}".format(cloud.device_name, clock.stamp(clock.now())))
        except CloudError as e:
            print("Server check failed:", e)
    b.signal_ok()

    # After a power cut, go straight back to the session that was running.
    action = None
    if load_state().get("mode") == "attendance" and clock.is_set():
        print("Resuming the session that was running before the restart.")
        action = run_attendance(b, cloud)
    while True:
        if action is None:
            action = idle_loop(b, cloud)
        if action[0] == "switch":
            ok, msg = start_session(b, cloud, action[1])
            if not ok:
                action = None
                continue
        action = run_attendance(b, cloud)


if __name__ == "__main__":
    main()
