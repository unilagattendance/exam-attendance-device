# attendance.py - attendance mode for a device with no screen or buttons.
#
# Students scan once to sign in and again to sign out (exams). Every result
# that used to appear on the device's screen is sent to the web app as an
# event (shown live on the session page); the LEDs and buzzer, if fitted,
# give the student an immediate signal. Invigilator controls come from the
# web app as commands: allow late sign-in, allow one early sign-out, end
# the session, stop, upload now.
#
# The rules and the power-cut-safe log are unchanged (session.py), so the
# device keeps working, and keeps every record, if the signal drops; the app
# catches up when it returns.

import sys
import time
import select

import config
import clock
import names
import session as S
import as608
from as608 import FingerprintError

EVENT_QUEUE_MAX = 60


def short(st):
    return names.short_name(st["surname"], st["other_names"])


class App:
    def __init__(self, board, sess, cloud=None):
        self.b = board
        self.s = sess
        self.cloud = cloud
        self.fp = board.fp
        self.next_scan = 0
        self.next_poll = 0
        self.next_sync = time.ticks_add(time.ticks_ms(), 5000)
        self.next_connect = 0
        self.events = []          # waiting to be sent to the app
        self.buf = ""
        self.stdin = select.poll()
        self.stdin.register(sys.stdin, select.POLLIN)
        self.online_session = False
        if cloud:
            from cloud import is_cloud_session
            self.online_session = is_cloud_session(sess.id)

    # ==================================================================
    # What the screen used to show -> events for the app
    # ==================================================================
    def counts(self):
        s = self.s
        return {"expected": len(s.students), "signed_in": s.signed_in_count(),
                "present": s.present_count(), "out": s.out_count(), "absent": len(s.absent())}

    def emit(self, kind, title, detail="", st=None):
        """Record one result. Printed for Thonny, queued for the web app."""
        matric = st["matric"] if st else None
        line = title + (" | " + short(st) + " " + matric if st else "") + (" | " + detail if detail else "")
        print(line)
        if not self.cloud:
            return
        self.events.append({"kind": kind, "title": title, "detail": detail, "matric": matric,
                            "session_id": self.s.id if self.online_session else "",
                            "device_time": clock.stamp(clock.now())})
        del self.events[:-EVENT_QUEUE_MAX]

    def show_result(self, r):
        b, s = self.b, self.s
        st, rec, k = r.student, r.record, r.kind
        if k == S.IN:
            self.emit("late_in" if r.late else "in",
                      ("LATE IN " if r.late else "SIGNED IN ") + clock.hm(rec[0]), "", st)
            b.signal_ok()
        elif k == S.OUT:
            early = " (early, allowed)" if rec[1] - rec[0] < s.min_signout else ""
            self.emit("out", "SIGNED OUT " + clock.hm(rec[1]),
                      "Duration " + clock.duration(rec[1] - rec[0]) + early, st)
            b.signal_ok()
        elif k == S.REPEAT:
            if rec[1] is None:
                self.emit("repeat", "ALREADY IN since " + clock.hm(rec[0]), "", st)
            else:
                self.emit("repeat", "ALREADY OUT at " + clock.hm(rec[1]), "", st)
        elif k == S.ALREADY_IN:
            self.emit("already_in", "ALREADY PRESENT", "Since " + clock.hm(rec[0]), st)
            b.signal_warn()
        elif k == S.ALREADY_OUT:
            self.emit("already_out", "ALREADY SIGNED OUT", "At " + clock.hm(rec[1]), st)
            b.signal_warn()
        elif k == S.EARLY_OUT:
            self.emit("early_out", "TOO EARLY TO SIGN OUT",
                      "Wait {} min (or allow early sign-out)".format(r.minutes), st)
            b.signal_warn()
        elif k == S.LATE:
            self.emit("late", "SIGN-IN CLOSED", "Cut-off was " + clock.hm(s.cutoff) + " - allow late sign-in to admit", st)
            b.signal_error()
        elif k == S.TOO_EARLY:
            self.emit("too_early", "NOT OPEN YET",
                      "Sign-in opens at {} (in {} min)".format(clock.hm(s.opens), r.minutes), st)
            b.signal_warn()
        elif k == S.CLOSED:
            self.emit("closed", "SESSION ENDED", "", st)
            b.signal_error()
        elif k == S.NOT_REGISTERED:
            self.emit("not_registered", "NOT REGISTERED", "Fingerprint known, but not on this session's list")
            b.signal_error()

    # ==================================================================
    # Scanning
    # ==================================================================
    def scan_once(self):
        """Returns True if a finger was handled."""
        if self.b.touch is not None and not self.b.finger_touching():
            return False
        try:
            found = self.fp.identify()
        except FingerprintError as e:
            if e.code == as608.NOT_FOUND:
                self.emit("not_recognised", "NOT RECOGNISED", "Try again, finger flat and centred")
                self.b.signal_error()
            else:
                self.emit("scan_failed", "SCAN FAILED", "Place the finger flat and still")
                self.b.signal_warn()
            self.fp.wait_for_removal(3000)
            return True
        if found is None:
            return False
        slot, score = found
        if score < config.MIN_MATCH_SCORE:
            self.emit("not_recognised", "NOT RECOGNISED", "Match too weak - try again")
            self.b.signal_error()
        else:
            self.show_result(self.s.scan(slot, score, clock.now()))
        self.fp.wait_for_removal(3000)
        return True

    # ==================================================================
    # Talking to the app
    # ==================================================================
    def state(self):
        s = self.s
        st = {"mode": "attendance", "session_id": s.id, "course": s.course, "type": s.type,
              "late_ok": s.late_ok, "early_next": s.early_out_next, "ended": s.ended,
              "pending_upload": self.cloud.pending(s.log_path) if self.cloud else 0,
              "clock": clock.stamp(clock.now())}
        st.update(self.counts())
        if self.cloud:
            st.update({"wifi": self.cloud.ssid, "networks": self.cloud.known_ssids()})
        return st

    def ensure_online(self, force=False):
        if self.cloud.connected():
            return True
        if not force and time.ticks_diff(time.ticks_ms(), self.next_connect) < 0:
            return False
        self.next_connect = time.ticks_add(time.ticks_ms(), 60000)   # retry once a minute
        return self.cloud.connect(timeout_s=8)

    def flush_events(self):
        if not (self.cloud and self.events and self.cloud.connected()):
            return
        batch = self.events[:20]
        try:
            self.cloud.report_events(batch)
            del self.events[:len(batch)]
        except Exception as e:
            print("Could not send scan results yet:", e)

    def sync(self, verbose=False):
        """Upload new log lines. Never raises: the device keeps working offline."""
        if not self.cloud:
            if verbose:
                print("No cloud link (wifi_config.py missing?)")
            return False
        if not self.online_session:
            if verbose:
                print("Local test session - not uploaded.")
            return False
        if not self.ensure_online(force=verbose):
            return False
        try:
            accepted, skipped = self.cloud.upload_log(self.s.id, self.s.log_path)
            if verbose or accepted or skipped:
                print("Uploaded: {} accepted, {} skipped".format(accepted, skipped))
            return True
        except Exception as e:
            print("Upload failed (will retry):", e)
            return False

    def handle_command(self, cmd):
        """Carry out one command from the app. Returns (ok, result, action)
        where action is None, 'stop' or ('switch', session_id)."""
        c = cmd.get("command")
        s = self.s
        if c == "allow_late":
            s.late_ok = True
            self.emit("info", "LATE SIGN-IN ALLOWED", "Students may sign in after the cut-off")
            return True, "late sign-in allowed", None
        if c == "block_late":
            s.late_ok = False
            self.emit("info", "LATE SIGN-IN BLOCKED")
            return True, "late sign-in blocked", None
        if c == "allow_early_out":
            s.early_out_next = True
            self.emit("info", "EARLY SIGN-OUT ALLOWED", "The next student who scans may sign out")
            return True, "next student may sign out early", None
        if c == "end_session":
            s.end_session(clock.now())
            self.emit("info", "SESSION ENDED", "Scans are no longer accepted")
            self.sync()
            return True, "session ended", None
        if c == "sync":
            ok = self.sync(verbose=True)
            return ok, "uploaded" if ok else "upload failed", None
        if c == "stop":
            self.emit("info", "STOPPED", "Device left attendance mode")
            return True, "stopped", "stop"
        if c == "start_session":
            if cmd.get("session_id") == s.id:
                return True, "already running this session", None
            return True, "switching session", ("switch", cmd.get("session_id"))
        return False, "unknown command", None

    def talk(self):
        """One round with the server: send results, upload, take commands.
        Returns an action from handle_command, or None."""
        if not self.cloud or not self.ensure_online():
            return None
        self.flush_events()
        if time.ticks_diff(time.ticks_ms(), self.next_sync) >= 0:
            self.next_sync = time.ticks_add(time.ticks_ms(), config.UPLOAD_EVERY_S * 1000)
            self.sync()
        try:
            reply = self.cloud.poll(self.state())
        except Exception as e:
            print("Could not reach the server:", e)
            return None
        action = None
        for cmd in reply.get("commands", []):
            ok, result, act = self.handle_command(cmd)
            try:
                # Send the new state with the result (not when leaving the session).
                self.cloud.ack(cmd["id"], ok, result, None if act else self.state())
            except Exception as e:
                print("Could not confirm command:", e)
            if act:
                action = act
                break           # stop / switch: leave the rest for the next mode
        self.flush_events()
        return action

    # ==================================================================
    # Main loop
    # ==================================================================
    def run(self):
        """Returns 'stop', ('switch', session_id) or 'quit' (typed in Thonny)."""
        print_help()
        self.emit("info", "READY", "{} {} - scanning".format(self.s.course, self.s.type))
        while True:
            if self.shell() == "quit":
                self.sync(verbose=True)
                return "quit"
            now = time.ticks_ms()
            if time.ticks_diff(now, self.next_scan) >= 0:
                self.next_scan = time.ticks_add(now, config.SCAN_POLL_MS)
                if self.scan_once():
                    self.flush_events()             # the app sees it within a second
                    self.next_sync = time.ticks_ms()  # and the attendance list right after
                    self.next_poll = 0
            if self.cloud and time.ticks_diff(time.ticks_ms(), self.next_poll) >= 0:
                self.next_poll = time.ticks_add(time.ticks_ms(), config.POLL_EVERY_S * 1000)
                action = self.talk()
                if action:
                    self.sync(verbose=True)
                    return action
            time.sleep_ms(10)

    # ==================================================================
    # Thonny Shell commands (for testing with a laptop; not needed in use)
    # ==================================================================
    def status_lines(self):
        s, c = self.s, self.counts()
        return ["Session {} {} at {}".format(s.course, s.type, clock.hm(s.start)),
                "Expected {expected}, signed in {signed_in}, out {out}, absent {absent}".format(**c),
                "Cut-off " + clock.hm(s.cutoff) + (" (late sign-in allowed)" if s.late_ok else "")]

    def shell(self):
        while self.stdin.poll(0):
            ch = sys.stdin.read(1)
            if ch in "\r\n":
                cmd, self.buf = self.buf.strip().lower(), ""
                if cmd and self.command(cmd) == "quit":
                    return "quit"
            else:
                self.buf += ch
        return None

    def command(self, cmd):
        s = self.s
        if cmd == "help":
            print_help()
        elif cmd == "status":
            for line in self.status_lines():
                print(" ", line)
        elif cmd in ("absent", "present"):
            rows = [(st, None) for st in s.absent()] if cmd == "absent" else \
                [(st, s.records[st["matric"]]) for st in s.students if st["matric"] in s.records]
            print("{} {}:".format(len(rows), "signed in (incl. signed out)" if cmd == "present" else cmd))
            for st, rec in rows:
                times = ("in " + clock.hm(rec[0]) + ("  out " + clock.hm(rec[1]) if rec[1] else "")) if rec else ""
                print("  {:14} {:24} {}".format(st["matric"], st["surname"].upper() + " " + st["other_names"], times))
        elif cmd == "late":
            self.handle_command({"command": "block_late" if s.late_ok else "allow_late"})
        elif cmd == "early":
            self.handle_command({"command": "allow_early_out"})
        elif cmd == "end":
            self.handle_command({"command": "end_session"})
        elif cmd == "sync":
            self.sync(verbose=True)
            self.flush_events()
        elif cmd == "log":
            try:
                with open(s.log_path) as f:
                    print(f.read())
            except OSError:
                print("(no log yet)")
        elif cmd in ("quit", "exit", "stop", "q", "back"):
            return "quit"
        else:
            print("Unknown command. Type: help")
        return None


def print_help():
    print("Controlled from the web app. Thonny commands for testing:")
    print("  status | present | absent | late | early | end | sync | log | quit")


def load_session():
    data = S.load_data()
    return S.Session(data, min_signout_min=config.MIN_SIGNOUT_MINUTES,
                     cutoff_min=config.SIGNIN_CUTOFF_MINUTES,
                     early_min=config.EARLY_SIGNIN_MINUTES,
                     repeat_s=config.REPEAT_SCAN_SECONDS)
