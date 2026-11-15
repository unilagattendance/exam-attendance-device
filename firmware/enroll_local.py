# enroll_local.py - set up a test session and register students from the
# Thonny Shell. This stands in for the phone app until the cloud part is
# built; it writes the same session.json the cloud will later provide.

import os
import clock
import names
import session as S
import as608
from as608 import FingerprintError
from board import Board

b = Board()
if b.start_sensor() is None:
    raise SystemExit("Sensor error: " + b.errors["sensor"])
fp = b.fp

PROMPTS = {
    "place": ("ENROLL", "Place finger"),
    "remove": ("ENROLL", "Remove finger"),
    "again": ("ENROLL", "Place SAME", "finger again"),
    "processing": ("ENROLL", "Processing..."),
    "stored": ("ENROLL", "Saved!"),
}


def ask(prompt, default=None):
    text = input("{}{}: ".format(prompt, " [{}]".format(default) if default not in (None, "") else "")).strip()
    return text if text else (default if default is not None else "")


def new_data():
    today = clock.date_str(clock.now()) if clock.is_set() else "2026-01-01"
    return {"session": {"id": "", "course": "TEST 101", "title": "Test exam", "type": "exam",
                        "venue": "LAB", "date": today, "start": "09:00", "duration_min": 180},
            "students": []}


try:
    data = S.load_data()
    print("Loaded session.json")
except OSError:
    data = new_data()
    print("No session.json yet - starting a new one")


def save():
    info = data["session"]
    info["id"] = "".join(c for c in info["course"] if c.isalpha() or c.isdigit()) + "_" + info["date"].replace("-", "")
    S.save_data(data)


def owner_of(slot):
    for st in data["students"]:
        if slot in st.get("slots", []):
            return st
    return None


def find(matric):
    for st in data["students"]:
        if st["matric"] == matric:
            return st
    return None


# ---------------------------------------------------------------------------
def edit_session():
    info = data["session"]
    info["course"] = ask("Course code", info["course"]).upper()
    info["title"] = ask("Title", info["title"])
    t = ask("Type: exam or lecture", info["type"]).lower()
    info["type"] = "lecture" if t.startswith("l") else "exam"
    info["venue"] = ask("Venue", info["venue"]).upper()
    while True:
        date = ask("Date (YYYY-MM-DD)", info["date"])
        start = ask("Start time (HH:MM, 24-hour)", info["start"])
        try:
            clock.parse(date, start)
            break
        except ValueError as e:
            print("  ", e)
    info["date"], info["start"] = date, start
    info["duration_min"] = int(ask("Duration in minutes", str(info["duration_min"])))
    save()
    show_session()


def start_now():
    info = data["session"]
    now = clock.now()
    info["date"] = clock.date_str(now)
    info["start"] = clock.hm(now)
    save()
    print("Session now starts at", info["date"], info["start"], "(sign-in open now)")


def show_session():
    info = data["session"]
    print("  {course} - {title} ({type})  {venue}  {date} {start}, {duration_min} min".format(**info))
    print("  {} students registered".format(len(data["students"])))


def enroll_finger(taken):
    """Enroll one finger. `taken` = slots already used by this new student.
    Returns the slot, or None if it failed."""
    for attempt in range(2):
        try:
            slot, _ = fp.enroll(on_status=lambda e: b.show(*PROMPTS[e]))
            b.signal_ok()
            return slot
        except FingerprintError as e:
            if e.code == as608.ERR_DUPLICATE:
                if e.slot in taken:
                    print("  That is the same finger as before - use a DIFFERENT finger.")
                    b.signal_warn()
                    return None
                st = owner_of(e.slot)
                if st:
                    print("  This finger is already registered to {} ({}).".format(
                        names.short_name(st["surname"], st["other_names"]), st["matric"]))
                    b.show("ALREADY", "REGISTERED", st["matric"])
                    b.signal_error()
                    return None
                print("  Removing an old unassigned fingerprint from slot", e.slot, "and retrying...")
                fp.delete(e.slot)
                continue
            print("  Enroll failed:", e)
            b.show("ENROLL FAILED", "Try again")
            b.signal_error()
            return None
    return None


def add_student():
    surname = ask("Surname").strip()
    other = ask("Other names").strip()
    matric = ask("Matric number").strip().upper()
    if not (surname and other and matric):
        print("  Surname, other names and matric number are all required.")
        return
    if find(matric):
        print("  A student with that matric number already exists.")
        return
    count = 2 if ask("Fingers to enroll (1 or 2)", "2") != "1" else 1
    slots = []
    for i in range(count):
        print("Finger {} of {}{}:".format(i + 1, count, " (e.g. right thumb)" if i == 0 else " (e.g. left thumb)"))
        while True:
            slot = enroll_finger(slots)
            if slot is not None:
                slots.append(slot)
                break
            if ask("Try again? (y/n)", "y").lower() != "y":
                break
    if not slots:
        print("  No finger enrolled - student not added.")
        return
    data["students"].append({"matric": matric, "surname": surname,
                             "other_names": other, "slots": slots})
    save()
    name = names.short_name(surname, other)
    b.show("REGISTERED", name, matric, "Slots " + ",".join(str(s) for s in slots))
    print("  Added {} ({}) - shows on screen as '{}'".format(matric, surname, name))


def list_students():
    if not data["students"]:
        print("  (none)")
    for st in data["students"]:
        print("  {:14} {:18} {:16} slots {}".format(
            st["matric"], (st["surname"].upper() + " " + st["other_names"])[:18],
            names.short_name(st["surname"], st["other_names"]), st["slots"]))


def remove_student():
    st = find(ask("Matric number to remove").strip().upper())
    if not st:
        print("  Not found.")
        return
    for slot in st["slots"]:
        fp.delete(slot)
    data["students"].remove(st)
    save()
    print("  Removed", st["matric"])


def clear_log():
    save()
    path = S.log_name(data["session"]["id"])
    try:
        os.remove(path)
        print("  Deleted", path, "- everyone is signed out of this session's record.")
    except OSError:
        print("  No log for this session yet.")


def clean_sensor():
    used = set(fp.used_slots())
    mine = set(s for st in data["students"] for s in st["slots"])
    extra = sorted(used - mine)
    if not extra:
        print("  Sensor only holds registered students' fingerprints.")
        return
    print("  Slots not belonging to any student:", extra)
    if ask("Delete them? (y/n)", "n").lower() == "y":
        for slot in extra:
            fp.delete(slot)
        print("  Deleted.")


MENU = [
    ("1", "Session details", edit_session),
    ("2", "Set start time to NOW (for testing)", start_now),
    ("3", "Add student + enroll fingers", add_student),
    ("4", "List students", list_students),
    ("5", "Remove student", remove_student),
    ("6", "Clear this session's attendance log", clear_log),
    ("7", "Remove unassigned fingerprints from sensor", clean_sensor),
]

while True:
    b.show("ENROLLMENT", "", "Use Thonny shell", echo=False)
    print()
    show_session()
    for key, label, _ in MENU:
        print(" {}  {}".format(key, label))
    print(" 0  Quit")
    choice = input("> ").strip()
    if choice == "0":
        save()
        b.show("SAVED", "", "Now run", "attendance.py")
        print("Saved. Now run attendance.py")
        break
    for key, _, action in MENU:
        if key == choice:
            try:
                action()
            except FingerprintError as e:
                print("Sensor error:", e)
            except ValueError:
                print("Please enter a valid number.")
            break
