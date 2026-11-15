# session.py - attendance rules for one exam or lecture session.
# No hardware here: give it (slot, score, time) and it decides what happens,
# so the rules can be tested on a PC. Every sign-in/out is appended to a log
# file straight away, and the log is replayed on start-up, so a power cut
# loses nothing.
#
# session.json format (later downloaded from the cloud):
# {
#   "session": {"id": "CSC401_20261116", "course": "CSC 401", "title": "...",
#               "type": "exam" | "lecture", "venue": "LT1",
#               "date": "2026-11-16", "start": "09:00", "duration_min": 180},
#   "students": [{"matric": "CSC/2019/045", "surname": "Adeyemi",
#                 "other_names": "Tolu Olamide", "slots": [0, 1]}]
# }

import json
import clock

SESSION_FILE = "session.json"

# Result kinds
IN = "in"                      # signed in
OUT = "out"                    # signed out
REPEAT = "repeat"              # same student again within a few seconds
ALREADY_IN = "already_in"      # lecture: already marked present
ALREADY_OUT = "already_out"    # exam: already signed out
EARLY_OUT = "early_out"        # exam: too soon to sign out
LATE = "late"                  # sign-in closed (cut-off passed)
TOO_EARLY = "too_early"        # sign-in not open yet
NOT_REGISTERED = "not_registered"  # finger known to sensor, not on this roster
CLOSED = "closed"              # session ended


def log_name(session_id):
    safe = "".join(c if c.isalpha() or c.isdigit() else "_" for c in session_id)
    return "att_" + safe + ".jsonl"


def load_data(path=SESSION_FILE):
    with open(path) as f:
        return json.loads(f.read())


def save_data(data, path=SESSION_FILE):
    with open(path, "w") as f:
        f.write(json.dumps(data))


class Result:
    def __init__(self, kind, student=None, record=None, minutes=0, late=False):
        self.kind = kind
        self.student = student
        self.record = record    # [time_in, time_out] or None
        self.minutes = minutes  # minutes to wait (EARLY_OUT / TOO_EARLY)
        self.late = late        # signed in after the cut-off (allowed by invigilator)


class Session:
    def __init__(self, data, log_path=None, min_signout_min=30, cutoff_min=30,
                 early_min=60, repeat_s=10):
        info = data["session"]
        self.info = info
        self.id = info["id"]
        self.course = info.get("course", "")
        self.type = info.get("type", "exam")
        self.venue = info.get("venue", "")
        self.start = clock.parse(info["date"], info["start"])
        self.end = self.start + int(info.get("duration_min", 180)) * 60
        self.opens = self.start - early_min * 60
        self.cutoff = self.start + cutoff_min * 60
        self.min_signout = min_signout_min * 60
        self.repeat_s = repeat_s

        self.students = data["students"]
        self.by_slot = {}
        for st in self.students:
            for slot in st.get("slots", []):
                self.by_slot[slot] = st

        self.records = {}          # matric -> [time_in, time_out]
        self.ended = False
        self.late_ok = False       # invigilator allows sign-in after cut-off
        self.early_out_next = False  # invigilator allows the next early sign-out
        self._last = (None, 0)     # (matric, time) of last successful in/out

        self.log_path = log_path or log_name(self.id)
        self._replay()

    # ---- persistence ---------------------------------------------------
    def _log(self, entry):
        entry["ts"] = clock.stamp(entry["t"])
        with open(self.log_path, "a") as f:
            if self._broken_tail:  # finish a line cut short by a power failure
                f.write("\n")
                self._broken_tail = False
            f.write(json.dumps(entry) + "\n")

    def _replay(self):
        self._broken_tail = False
        try:
            f = open(self.log_path)
        except OSError:
            return
        with f:
            while True:
                line = f.readline()
                if not line:
                    break
                self._broken_tail = not line.endswith("\n")
                try:
                    e = json.loads(line)
                except ValueError:
                    continue  # half-written line from a power cut
                ev = e.get("ev")
                if ev == "in":
                    self.records[e["matric"]] = [e["t"], None]
                elif ev == "out" and e["matric"] in self.records:
                    self.records[e["matric"]][1] = e["t"]
                elif ev == "end":
                    self.ended = True

    # ---- the rules -------------------------------------------------------
    def scan(self, slot, score, now):
        st = self.by_slot.get(slot)
        if st is None:
            return Result(NOT_REGISTERED)
        m = st["matric"]
        rec = self.records.get(m)

        last_m, last_t = self._last
        if rec and m == last_m and now - last_t < self.repeat_s:
            return Result(REPEAT, st, rec)
        if self.ended:
            return Result(CLOSED, st, rec)

        if rec is None:  # ---- signing in
            if now < self.opens:
                return Result(TOO_EARLY, st, minutes=(self.opens - now + 59) // 60)
            late = now > self.cutoff
            if late and not self.late_ok:
                return Result(LATE, st)
            rec = [now, None]
            self.records[m] = rec
            self._log({"ev": "in", "matric": m, "slot": slot, "score": score,
                       "t": now, "late": late})
            self._last = (m, now)
            return Result(IN, st, rec, late=late)

        if self.type != "exam":  # lectures: sign-in only
            return Result(ALREADY_IN, st, rec)
        if rec[1] is not None:
            return Result(ALREADY_OUT, st, rec)

        wait = self.min_signout - (now - rec[0])  # ---- signing out
        override = False
        if wait > 0:
            if not self.early_out_next:
                return Result(EARLY_OUT, st, rec, minutes=(wait + 59) // 60)
            override = True
            self.early_out_next = False
        rec[1] = now
        self._log({"ev": "out", "matric": m, "slot": slot, "score": score,
                   "t": now, "early": override})
        self._last = (m, now)
        return Result(OUT, st, rec)

    def end_session(self, now):
        if not self.ended:
            self.ended = True
            self._log({"ev": "end", "t": now})

    # ---- counts ------------------------------------------------------------
    def present_count(self):
        """Signed in and not yet signed out."""
        return sum(1 for r in self.records.values() if r[1] is None)

    def signed_in_count(self):
        return len(self.records)

    def out_count(self):
        return sum(1 for r in self.records.values() if r[1] is not None)

    def absent(self):
        return [st for st in self.students if st["matric"] not in self.records]

    def phase(self, now):
        if self.ended:
            return "ENDED"
        if now < self.opens:
            return "Opens " + clock.hm(self.opens)
        if now <= self.cutoff:
            return "Sign-in to " + clock.hm(self.cutoff)
        return "LATE ALLOWED" if self.late_ok else "Sign-in closed"
