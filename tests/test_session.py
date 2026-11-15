"""PC tests for firmware/clock.py, names.py and session.py (attendance rules).

Run:   python tests/test_session.py
"""
import datetime
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "firmware"))
import clock  # noqa: E402
import names  # noqa: E402
import session as S  # noqa: E402

failed = 0


def check(name, cond):
    global failed
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        failed += 1


# ---- clock ----------------------------------------------------------------
base = datetime.datetime(1970, 1, 1)
ok = True
for days in range(0, 40000, 37):  # 1970 .. ~2079, includes leap years
    dt = base + datetime.timedelta(days=days, seconds=days * 7 % 86400)
    e = clock.epoch(dt.year, dt.month, dt.day, dt.hour, dt.minute, dt.second)
    ok &= e == int((dt - base).total_seconds())
    ok &= clock.parts(e) == (dt.year, dt.month, dt.day, dt.hour, dt.minute, dt.second)
check("clock epoch/parts match datetime over 110 years", ok)
check("clock.parse", clock.parse("2028-02-29", "09:05") == clock.epoch(2028, 2, 29, 9, 5))
try:
    clock.parse("16/11/2026", "9am")
    check("clock.parse rejects bad input", False)
except ValueError:
    check("clock.parse rejects bad input", True)
check("clock.duration", clock.duration(2 * 3600 + 5 * 60 + 59) == "2h05")

# ---- names ------------------------------------------------------------------
check("short name", names.short_name("Adeyemi", "Tolu Olamide") == "ADEYEMI T.O.")
check("hyphenated other names", names.short_name("Okafor", "Chi-Chi Ada") == "OKAFOR C.C.A.")
n = names.short_name("Oluwadamilarebabatunde", "Grace Ifeoluwa Temitope")
check("long name fits 16 chars ({})".format(n), len(n) <= 16 and n.endswith("G.I."))
n = names.short_name("Abdulrahman-Ibrahim", "Fatima Zainab Hauwa")
check("drops 3rd initial before cutting surname ({})".format(n), len(n) <= 16)
check("medium name keeps 3 initials", names.short_name("Bello", "Musa Ade Tunde") == "BELLO M.A.T.")

# ---- session rules ------------------------------------------------------------
tmp = tempfile.mkdtemp()
DATA = {
    "session": {"id": "CSC401_20261116", "course": "CSC 401", "type": "exam", "venue": "LT1",
                "date": "2026-11-16", "start": "09:00", "duration_min": 180},
    "students": [
        {"matric": "CSC/2019/045", "surname": "Adeyemi", "other_names": "Tolu Olamide", "slots": [0, 1]},
        {"matric": "CSC/2019/046", "surname": "Bello", "other_names": "Musa", "slots": [2]},
        {"matric": "CSC/2019/047", "surname": "Okafor", "other_names": "Ada", "slots": [3]},
    ],
}
log = os.path.join(tmp, "log.jsonl")
T = clock.parse("2026-11-16", "09:00")
MIN = 60


def new(path=log, data=DATA):
    return S.Session(data, path, min_signout_min=30, cutoff_min=30, early_min=60, repeat_s=10)


s = new()
check("too early (2h before)", s.scan(0, 100, T - 120 * MIN).kind == S.TOO_EARLY)
r = s.scan(0, 100, T - 50 * MIN)
check("sign-in opens 1h before", r.kind == S.IN and not r.late)
check("repeat scan within 10 s", s.scan(1, 100, T - 50 * MIN + 5).kind == S.REPEAT)
r = s.scan(0, 100, T - 50 * MIN + 60)
check("second finger, 1 min later -> too early to sign out (29 min)", r.kind == S.EARLY_OUT and r.minutes == 29)
check("not registered slot", s.scan(9, 100, T).kind == S.NOT_REGISTERED)
check("on time sign-in", s.scan(2, 100, T + 10 * MIN).kind == S.IN)
check("after cut-off -> LATE", s.scan(3, 100, T + 31 * MIN).kind == S.LATE)
s.late_ok = True
r = s.scan(3, 100, T + 32 * MIN)
check("late allowed by invigilator", r.kind == S.IN and r.late)
s.late_ok = False
r = s.scan(1, 100, T - 20 * MIN)
check("sign-out after exactly 30 min", r.kind == S.OUT and r.record[1] - r.record[0] == 30 * MIN)
check("already signed out", s.scan(0, 100, T + 60 * MIN).kind == S.ALREADY_OUT)
check("bello early-out blocked", s.scan(2, 100, T + 20 * MIN).kind == S.EARLY_OUT)
s.early_out_next = True
check("early sign-out override", s.scan(2, 100, T + 21 * MIN).kind == S.OUT)
check("override used up", not s.early_out_next)
check("counts", (s.signed_in_count(), s.present_count(), s.out_count()) == (3, 1, 2))
check("absent list empty", s.absent() == [])

# ---- power cut: replay the log ---------------------------------------------------
with open(log, "a") as f:
    f.write('{"ev": "in", "matric": "CSC/20')  # half-written line
s2 = new()
check("replay restores records after power cut", s2.records == s.records)
s2.end_session(T + 200 * MIN)
check("closed after end", s2.scan(3, 100, T + 201 * MIN).kind == S.CLOSED)
check("ended survives restart", new().ended)

# ---- lecture mode -----------------------------------------------------------
lec = dict(DATA, session=dict(DATA["session"], type="lecture", id="LEC"))
s3 = new(os.path.join(tmp, "lec.jsonl"), lec)
check("lecture sign-in", s3.scan(0, 100, T).kind == S.IN)
check("lecture second scan -> already present", s3.scan(1, 100, T + 5 * MIN).kind == S.ALREADY_IN)
check("lecture absent list", [st["matric"] for st in s3.absent()] == ["CSC/2019/046", "CSC/2019/047"])
check("log name is file-safe", S.log_name("CSC 401/2026-11-16") == "att_CSC_401_2026_11_16.jsonl")

print("\n{} failure(s)".format(failed))
sys.exit(1 if failed else 0)
