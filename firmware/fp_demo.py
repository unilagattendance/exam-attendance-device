# fp_demo.py - interactive fingerprint test from the Thonny shell.
# Enroll, identify, list, delete, and export/import templates. The
# export/import round trip is exactly what the cloud sync will do later.

import time
import ubinascii
from board import Board
import as608
from as608 import FingerprintError

b = Board()
if b.start_sensor() is None:
    b.show("SENSOR ERROR", b.errors["sensor"][:16])
    raise SystemExit("Sensor not responding: " + b.errors["sensor"])
fp = b.fp
print("Sensor ready. Capacity:", fp.capacity, " Stored:", fp.template_count())

PROMPTS = {
    "place": ("ENROLL", "Place finger"),
    "remove": ("ENROLL", "Remove finger"),
    "again": ("ENROLL", "Place SAME", "finger again"),
    "processing": ("ENROLL", "Processing..."),
    "stored": ("ENROLL", "Saved!"),
}


def enroll():
    raw = input("Slot number (blank = first free): ").strip()
    slot = int(raw) if raw else None
    try:
        slot, template = fp.enroll(slot, on_status=lambda e: b.show(*PROMPTS[e]))
        b.show("ENROLLED", "Slot {}".format(slot), "{} bytes".format(len(template)))
        b.signal_ok()
    except FingerprintError as e:
        if e.code == as608.ERR_DUPLICATE:
            b.show("ALREADY", "ENROLLED", "Slot {}".format(e.slot))
        else:
            b.show("ENROLL FAILED", str(e)[:16], str(e)[16:32])
        b.signal_error()


def identify():
    print("Scan fingers; press Ctrl+C to stop.")
    b.show("IDENTIFY", "Place finger")
    try:
        while True:
            try:
                result = fp.identify()
            except FingerprintError as e:
                if e.code == as608.NOT_FOUND:
                    b.show("NOT RECOGNISED", "Try again")
                    b.signal_error()
                else:
                    b.show("SCAN ERROR", str(e)[:16])
                    b.signal_warn()
                fp.wait_for_removal(5000)
                b.show("IDENTIFY", "Place finger")
                continue
            if result:
                slot, score = result
                b.show("MATCH", "Slot {}".format(slot), "Score {}".format(score))
                b.signal_ok()
                fp.wait_for_removal(5000)
                b.show("IDENTIFY", "Place finger")
            time.sleep_ms(50)
    except KeyboardInterrupt:
        b.leds_off()
        print()


def list_slots():
    slots = fp.used_slots()
    print("{} used: {}".format(len(slots), slots))


def delete():
    slot = int(input("Slot to delete: "))
    code = fp.delete(slot)
    print("Deleted" if code == 0 else as608.message(code))


def export():
    slot = int(input("Slot to export: "))
    code = fp.load(slot, 1)
    if code != 0:
        print(as608.message(code))
        return
    data = fp.get_template(1)
    text = ubinascii.b2a_base64(data).decode().strip()
    name = "tpl_{}.b64".format(slot)
    with open(name, "w") as f:
        f.write(text)
    print("Template ({} bytes) saved on the Pico as {}. Base64:".format(len(data), name))
    print(text)


def import_():
    text = input("Paste base64, or a file name like tpl_0.b64: ").strip()
    if text.endswith(".b64"):
        try:
            with open(text) as f:
                text = f.read().strip()
        except OSError:
            print("No file called", text)
            return
    try:
        data = ubinascii.a2b_base64(text)
    except Exception:
        print("That is not valid base64 (the paste was probably cut short or altered).")
        return
    if len(data) != 512:
        print("Template is {} bytes, expected 512: the paste was damaged. "
              "Try the file name instead.".format(len(data)))
        return
    slot = int(input("Store into slot: "))
    code = fp.load_template_to_slot(data, slot)
    print("Stored" if code == 0 else as608.message(code))


def wipe():
    if input("Type WIPE to erase ALL templates: ").strip() == "WIPE":
        code = fp.empty_library()
        print("Library emptied" if code == 0 else as608.message(code))


def info():
    for k, v in fp.read_parameters().items():
        print("  {:15} {}".format(k, v))
    print("  {:15} {}".format("stored", fp.template_count()))


MENU = [
    ("1", "Enroll a finger", enroll),
    ("2", "Identify (loop)", identify),
    ("3", "List used slots", list_slots),
    ("4", "Delete a slot", delete),
    ("5", "Export template (base64)", export),
    ("6", "Import template (base64)", import_),
    ("7", "Wipe library", wipe),
    ("8", "Sensor info", info),
]

while True:
    b.show("FINGERPRINT", "DEMO", "", "Use Thonny shell")
    print()
    for key, label, _ in MENU:
        print(" {}  {}".format(key, label))
    print(" 0  Quit")
    choice = input("> ").strip()
    if choice == "0":
        b.show("Bye")
        break
    for key, _, action in MENU:
        if key == choice:
            try:
                action()
            except FingerprintError as e:
                print("Error:", e)
            except ValueError:
                print("Please enter a number.")
            break
