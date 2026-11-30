"""PC test: the invigilator menu driven by the four buttons (UP, DOWN, OK, BACK).

Run:   python tests/test_buttons.py
"""
import os, sys, tempfile, time, types
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "firmware")); sys.path.insert(0, HERE)
time.sleep_ms = lambda ms: None
time.ticks_ms = lambda: int(time.monotonic() * 1000)
time.ticks_add = lambda a, b: a + b
time.ticks_diff = lambda a, b: a - b
sys.modules["board"] = types.SimpleNamespace(Board=object)
import config, clock, session as S, attendance

failed = 0
def check(name, cond):
    global failed
    print(("PASS " if cond else "FAIL ") + name); failed += not cond

class Board:
    """Plays back a list of button presses; records screens."""
    def __init__(self, presses): self.presses, self.screens, self.fp, self.touch = list(presses), [], None, None
    def pressed(self): return self.presses.pop(0) if self.presses else None
    def show(self, *l, **k): self.screens.append(l)
    def beep(self, *a, **k): pass
    def signal_ok(self): pass
    def signal_error(self): self.screens.append(("ERROR",))
    def signal_warn(self): pass

os.chdir(tempfile.mkdtemp())
data = {"session": {"id": "t1", "course": "GST 701", "type": "exam", "venue": "LT1", "date": "2026-11-30", "start": "09:00", "duration_min": 60},
        "students": [{"matric": "1", "surname": "A", "other_names": "B", "slots": [0]}]}
def app(presses):
    return attendance.App(Board(presses), S.Session(data))

pin = config.ADMIN_PIN
def pin_presses(p):
    out = []
    for i, ch in enumerate(p):
        out += ["up"] * int(ch) + ["center"]     # UP to the digit, OK = next / enter
    return out
EXIT_INDEX = 5   # Status, Late, Early, Absent, End, Exit attendance, Back

a = app(pin_presses(pin) + ["down"] * EXIT_INDEX + ["center", "center"])
check("PIN + Exit attendance + OK leaves", a.menu() == "quit")

a = app(pin_presses(pin) + ["down"] * EXIT_INDEX + ["center", "left"])
check("BACK at the confirmation stays in the menu (then times out)", a.menu() is None)

wrong = "".join(str((int(c) + 1) % 10) for c in pin)
a = app(pin_presses(wrong))
check("wrong PIN refused", a.menu() is None and any(s[0] == "WRONG PIN" for s in a.b.screens))

a = app(["left"])
check("BACK on the first digit cancels", a.enter_pin() is False)

a = app(["up", "center", "left", "up", "center"] + pin_presses(pin[1:]))
# digit 1: up then OK -> pos 1; BACK -> pos 0 (digit stays 1); up -> 2; OK -> pos 1 ...
check("BACK returns to the previous digit", a.enter_pin() == (pin == "2" + pin[1:]))

a = app(pin_presses(pin) + ["down"] * 4 + ["center", "center"])   # End session, OK
a.cloud = None
check("End session via buttons", a.menu() is None and a.s.ended)

# leave(): with no cloud it still returns cleanly
check("leave() returns quit", app([]).leave() == "quit")

print("\n{} failure(s)".format(failed)); sys.exit(1 if failed else 0)
