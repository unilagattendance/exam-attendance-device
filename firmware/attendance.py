# attendance.py - exam / lecture attendance mode.
#
# Students scan once to sign in and again to sign out (exams). The OLED
# shows name + initials, matric number and time; LEDs and buzzer signal the
# result. Invigilator controls: press CENTER on the 5-way switch (PIN
# protected), or type commands in the Thonny Shell (type "help").
#
# Needs session.json on the Pico - create it with enroll_local.py.
# Normally started from the device menu (menu.py), which also passes the
# cloud link so attendance uploads by itself. Running this file directly
# works offline.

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


def short(st):
    return names.short_name(st["surname"], st["other_names"])


class App:
    def __init__(self, board, sess, cloud=None):
        self.b = board
        self.s = sess
        self.cloud = cloud
        self.next_sync = time.ticks_add(time.ticks_ms(), 15000)
        self.next_connect = 0
        self.sync_line = "Offline" if cloud else ""
        self.fp = board.fp
        self.idle_cache = None
        self.result_until = 0
        self.next_scan = 0
        self.buf = ""
        self.poll = select.poll()
        self.poll.register(sys.stdin, select.POLLIN)

    # ==================================================================
    # Screens
    # ==================================================================
    def count_line(self):
        s = self.s
        if s.type == "exam":
            return "In {} Out {}/{}".format(s.present_count(), s.out_count(), len(s.students))
        return "Present {}/{}".format(s.signed_in_count(), len(s.students))

    def draw_idle(self):
        s, now = self.s, clock.now()
        head = "{:<10}{:>6}".format(s.course[:10], clock.hm(now))
        lines = (head, "{} {}".format(s.type.upper(), s.venue)[:16], self.count_line(),
                 s.phase(now)[:16], self.sync_line[:16], "", "  PLACE FINGER")
        if lines != self.idle_cache:  # only redraw (and print) when something changed
            self.idle_cache = lines
            self.b.show(*lines, invert_first=True, echo=False)

    def show(self, *lines):
        self.idle_cache = None
        self.b.show(*lines, invert_first=True)

    def show_result(self, r):
        b, s = self.b, self.s
        st, rec = r.student, r.record
        k = r.kind
        if k == S.IN:
            self.show(("LATE IN    " if r.late else "SIGNED IN  ") + clock.hm(rec[0]),
                      short(st), st["matric"], "", self.count_line())
            b.signal_ok()
        elif k == S.OUT:
            self.show("SIGNED OUT " + clock.hm(rec[1]), short(st), st["matric"], "",
                      "Duration " + clock.duration(rec[1] - rec[0]), self.count_line())
            b.signal_ok()
        elif k == S.REPEAT:
            if rec[1] is None:
                self.show("ALREADY IN " + clock.hm(rec[0]), short(st), st["matric"])
            else:
                self.show("ALREADY OUT", "at " + clock.hm(rec[1]), short(st), st["matric"])
        elif k == S.ALREADY_IN:
            self.show("ALREADY PRESENT", short(st), st["matric"], "", "Since " + clock.hm(rec[0]))
            b.signal_warn()
        elif k == S.ALREADY_OUT:
            self.show("ALREADY OUT", "at " + clock.hm(rec[1]), short(st), st["matric"])
            b.signal_warn()
        elif k == S.EARLY_OUT:
            self.show("TOO EARLY", "TO SIGN OUT", short(st), st["matric"], "",
                      "Wait {} min".format(r.minutes))
            b.signal_warn()
        elif k == S.LATE:
            self.show("SIGN-IN CLOSED", short(st), st["matric"], "", "See invigilator")
            b.signal_error()
        elif k == S.TOO_EARLY:
            self.show("NOT OPEN YET", short(st), "", "Opens " + clock.hm(s.opens),
                      "in {} min".format(r.minutes))
            b.signal_warn()
        elif k == S.CLOSED:
            self.show("SESSION ENDED", short(st), st["matric"])
            b.signal_error()
        elif k == S.NOT_REGISTERED:
            self.show("NOT REGISTERED", "for this " + s.type, "", "See invigilator")
            b.signal_error()

    # ==================================================================
    # Scanning
    # ==================================================================
    def scan_once(self):
        """Returns True if a finger was handled (a result is on screen)."""
        if self.b.touch is not None and not self.b.finger_touching():
            return False
        try:
            found = self.fp.identify()
        except FingerprintError as e:
            if e.code == as608.NOT_FOUND:
                self.show("NOT RECOGNISED", "", "Try again or", "see invigilator")
                self.b.signal_error()
            else:
                self.show("SCAN FAILED", "", "Place finger", "flat and still")
                self.b.signal_warn()
            self.fp.wait_for_removal(3000)
            return True
        if found is None:
            return False
        slot, score = found
        if score < config.MIN_MATCH_SCORE:
            self.show("NOT RECOGNISED", "", "Try again or", "see invigilator")
            self.b.signal_error()
        else:
            self.show_result(self.s.scan(slot, score, clock.now()))
            self.update_sync_line()
        self.fp.wait_for_removal(3000)
        return True

    def leave(self):
        """Back to the main menu; send anything not yet uploaded first."""
        self.b.show("LEAVING", "ATTENDANCE", "", "Uploading...", echo=False)
        self.sync(verbose=True)
        print("Left attendance mode. The log is kept; choose 'Take attendance' to resume.")
        return "quit"

    # ---- cloud sync ----------------------------------------------------
    def update_sync_line(self):
        if not self.cloud:
            return
        waiting = self.cloud.pending(self.s.log_path)
        if waiting:
            self.sync_line = "{} to upload".format(waiting)
        elif self.cloud.last_sync:
            self.sync_line = "Synced " + clock.hm(self.cloud.last_sync)
        else:
            self.sync_line = "Up to date"

    def sync(self, verbose=False):
        """Upload new log lines. Never raises: the device keeps working offline."""
        if not self.cloud:
            if verbose:
                print("No cloud link (wifi_config.py missing?)")
            return
        from cloud import is_cloud_session
        if not is_cloud_session(self.s.id):
            self.sync_line = "Local session"
            if verbose:
                print("This is a local test session (made with enroll_local.py), so it")
                print("cannot be uploaded. Use 'Download session' in the menu for real sessions.")
            return
        if not self.cloud.connected():
            if time.ticks_diff(time.ticks_ms(), self.next_connect) < 0 and not verbose:
                return
            self.next_connect = time.ticks_add(time.ticks_ms(), 300000)  # retry every 5 min
            if not self.cloud.connect(timeout_s=8):
                self.sync_line = "Offline"
                return
        try:
            accepted, skipped = self.cloud.upload_log(self.s.id, self.s.log_path)
            if verbose or accepted or skipped:
                print("Uploaded: {} accepted, {} skipped".format(accepted, skipped))
        except Exception as e:
            print("Upload failed (will retry):", e)
            self.sync_line = "Upload failed"
            return
        self.update_sync_line()

    def run(self):
        print_help()
        while True:
            if self.shell() == "quit":
                return self.leave()
            if self.b.pressed() == "center":
                if self.menu() == "quit":
                    return self.leave()
                self.idle_cache = None
            now = time.ticks_ms()
            if time.ticks_diff(now, self.next_scan) >= 0:
                self.next_scan = time.ticks_add(now, config.SCAN_POLL_MS)
                if self.scan_once():
                    self.result_until = time.ticks_add(time.ticks_ms(), config.RESULT_SCREEN_MS)
            if self.result_until and time.ticks_diff(time.ticks_ms(), self.result_until) >= 0:
                self.result_until = 0
            if not self.result_until:
                if self.cloud and time.ticks_diff(time.ticks_ms(), self.next_sync) >= 0:
                    self.next_sync = time.ticks_add(time.ticks_ms(), config.UPLOAD_EVERY_S * 1000)
                    self.sync()
                self.draw_idle()
            time.sleep_ms(10)

    # ==================================================================
    # Invigilator actions (shared by the button menu and the Shell)
    # ==================================================================
    def status_lines(self):
        s, now = self.s, clock.now()
        return ["STATUS " + clock.hm(now),
                "Expected {}".format(len(s.students)),
                "Signed in {}".format(s.signed_in_count()),
                "Signed out {}".format(s.out_count()) if s.type == "exam" else "",
                "Absent {}".format(len(s.absent())),
                "Start " + clock.hm(s.start),
                "Cut-off " + clock.hm(s.cutoff),
                "Late OK" if s.late_ok else ""]

    def toggle_late(self):
        self.s.late_ok = not self.s.late_ok
        return "Late sign-in " + ("ALLOWED" if self.s.late_ok else "BLOCKED")

    def allow_early_out(self):
        self.s.early_out_next = True
        return "Next scan may sign out early"

    def end(self):
        self.s.end_session(clock.now())
        self.sync(verbose=True)
        return "Session ended"

    # ==================================================================
    # Thonny Shell commands
    # ==================================================================
    def shell(self):
        while self.poll.poll(0):
            ch = sys.stdin.read(1)
            if ch in "\r\n":
                cmd, self.buf = self.buf.strip().lower(), ""
                if cmd:
                    if self.command(cmd) == "quit":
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
                if line:
                    print(" ", line)
        elif cmd in ("absent", "present"):
            if cmd == "absent":
                rows = [(st, None) for st in s.absent()]
            else:
                rows = [(st, s.records[st["matric"]]) for st in s.students if st["matric"] in s.records]
            print("{} {}:".format(len(rows), "signed in (incl. signed out)" if cmd == "present" else cmd))
            for st, rec in rows:
                times = ""
                if rec:
                    times = "in " + clock.hm(rec[0]) + ("  out " + clock.hm(rec[1]) if rec[1] else "")
                print("  {:14} {:24} {}".format(st["matric"], st["surname"].upper() + " " + st["other_names"], times))
        elif cmd == "late":
            print(self.toggle_late())
        elif cmd == "early":
            print(self.allow_early_out())
        elif cmd == "end":
            print(self.end())
        elif cmd == "sync":
            self.sync(verbose=True)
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
        self.idle_cache = None
        return None

    # ==================================================================
    # 5-way button menu
    # ==================================================================
    def wait_button(self, timeout_ms=30000):
        deadline = time.ticks_add(time.ticks_ms(), timeout_ms)
        while time.ticks_diff(deadline, time.ticks_ms()) > 0:
            name = self.b.pressed()
            if name:
                self.b.beep(15)
                return name
            time.sleep_ms(10)
        return None

    def enter_pin(self):
        """UP/DOWN change the digit, OK moves to the next digit (and enters
        the PIN on the last one), BACK goes to the previous digit or cancels."""
        digits = [0] * len(config.ADMIN_PIN)
        pos = 0
        last = len(digits) - 1
        while True:
            shown = " ".join(str(d) for d in digits)
            self.b.show("INVIGILATOR PIN", "", "  " + shown, "  " + "  " * pos + "^", "",
                        "UP/DOWN change", "OK = enter" if pos == last else "OK = next", echo=False)
            key = self.wait_button()
            if key is None:
                return False
            if key == "up":
                digits[pos] = (digits[pos] + 1) % 10
            elif key == "down":
                digits[pos] = (digits[pos] - 1) % 10
            elif key == "left":
                if pos == 0:
                    return False
                pos -= 1
            elif key in ("center", "right"):
                if pos < last:
                    pos += 1
                    continue
                if "".join(str(d) for d in digits) == config.ADMIN_PIN:
                    return True
                self.b.show("WRONG PIN")
                self.b.signal_error()
                return False

    def menu(self):
        if not self.enter_pin():
            return
        idx = 0
        while True:
            items = ["Status", "Late sign-in: " + ("ON" if self.s.late_ok else "OFF"),
                     "Early sign-out", "Absent list", "End session", "Exit attendance", "Back"]
            lines = ["MENU"] + [(">" if i == idx else " ") + it for i, it in enumerate(items)]
            self.b.show(*lines, invert_first=True, echo=False)
            key = self.wait_button()
            if key in (None, "left"):
                return
            if key == "up":
                idx = (idx - 1) % len(items)
            elif key == "down":
                idx = (idx + 1) % len(items)
            elif key in ("center", "right"):
                choice = items[idx]
                if choice == "Status":
                    self.b.show(*self.status_lines(), invert_first=True)
                    self.wait_button()
                elif choice.startswith("Late"):
                    self.b.show("LATE SIGN-IN", "", self.toggle_late()[13:])
                    time.sleep_ms(1200)
                elif choice == "Early sign-out":
                    self.allow_early_out()
                    self.b.show("EARLY SIGN-OUT", "", "Next student", "may sign out", "now")
                    time.sleep_ms(1500)
                    return
                elif choice == "Absent list":
                    self.absent_screen()
                elif choice == "Exit attendance":
                    self.b.show("EXIT TO MENU?", "", "Scans stop until", "you return.", "", "OK = yes", "BACK = no",
                                invert_first=True)
                    if self.wait_button() == "center":
                        return "quit"
                elif choice == "End session":
                    self.b.show("END SESSION?", "", "OK = yes", "BACK = no", invert_first=True)
                    if self.wait_button() == "center":
                        self.end()
                        self.b.show(*self.status_lines(), invert_first=True)
                        self.wait_button(10000)
                        return
                else:
                    return

    def absent_screen(self):
        rows = [short(st) for st in self.s.absent()] or ["(nobody absent)"]
        top = 0
        while True:
            self.b.show("ABSENT {}".format(len(self.s.absent())), *rows[top:top + 7],
                        invert_first=True, echo=False)
            key = self.wait_button()
            if key == "down" and top + 7 < len(rows):
                top += 1
            elif key == "up" and top > 0:
                top -= 1
            elif key in (None, "left", "center"):
                return


def print_help():
    print("Shell commands: status | present | absent | late (toggle late sign-in)")
    print("                early (allow next early sign-out) | end | sync | log | quit (or q)")


def ensure_clock(b, cloud=None):
    if clock.is_set():
        return True
    if cloud:
        try:
            b.show("SETTING CLOCK", "from server...")
            if cloud.connect():
                cloud.sync_clock()
                return True
        except Exception as e:
            print("Clock from server failed:", e)
    try:
        from wifi_config import WIFI_NETWORKS
    except ImportError:
        WIFI_NETWORKS = []
    if WIFI_NETWORKS:
        b.show("SETTING CLOCK", "via Wi-Fi...")
        if clock.sync_from_internet(WIFI_NETWORKS, config.UTC_OFFSET_HOURS):
            return True
    b.show("CLOCK NOT SET", "", "Connect to", "Thonny or add", "wifi_config.py")
    print("The clock is not set. Either connect the Pico to Thonny (it sets the")
    print("clock automatically), or create wifi_config.py with your hotspot so the")
    print("device can get the time from the internet.")
    b.signal_error()
    return False


def run(b=None, cloud=None):
    if b is None:
        b = Board()
        b.show("STARTING...")
        if b.start_sensor() is None:
            b.show("SENSOR ERROR", "", "Check wiring")
            print("Sensor error:", b.errors.get("sensor"))
            b.signal_error()
            return
    if not ensure_clock(b, cloud):
        return
    try:
        data = S.load_data()
    except OSError:
        b.show("NO SESSION", "", "Download one", "from the menu")
        print("No session.json on the Pico. Download a session from the menu (menu.py),")
        print("or create a test one with enroll_local.py.")
        b.signal_error()
        return
    s = S.Session(data, min_signout_min=config.MIN_SIGNOUT_MINUTES,
                  cutoff_min=config.SIGNIN_CUTOFF_MINUTES,
                  early_min=config.EARLY_SIGNIN_MINUTES,
                  repeat_s=config.REPEAT_SCAN_SECONDS)
    now = clock.now()
    print("Session {} ({} {}) at {} - {} students, {} already signed in".format(
        s.id, s.course, s.type, clock.stamp(s.start), len(s.students), s.signed_in_count()))
    print("Clock:", clock.stamp(now))
    if clock.date_str(now) != s.info["date"]:
        print("WARNING: today is {} but the session is on {}".format(clock.date_str(now), s.info["date"]))
        b.show("WARNING", "Session date is", s.info["date"], "Today is", clock.date_str(now))
        b.signal_warn()
        time.sleep(3)
    App(b, s, cloud).run()


if __name__ == "__main__":
    run()
