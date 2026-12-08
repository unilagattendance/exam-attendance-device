# hwtest.py - step-by-step wiring check. Run it from Thonny and watch both
# the Shell and the device. Each part reports PASS / FAIL with a hint.

import time
import config
from board import Board

results = []


def report(name, ok, detail=""):
    results.append((name, ok, detail))
    print("[{}] {} {}".format("PASS" if ok else "FAIL", name, detail))


def ask(question):
    answer = input(question + " [y/n]: ").strip().lower()
    return answer.startswith("y")


print("\n=== Attendance device hardware test ===\n")
b = Board()

# ---- 1. I2C scan + OLED (skipped: the device has no screen) ----------------
found = b.i2c.scan() if getattr(config, "OLED_ENABLED", True) else None
if found is None:
    print("(no screen fitted - OLED test skipped)")
elif config.OLED_ADDR not in found:
    hint = "nothing at 0x{:02X}. Check SDA=GP{}, SCL=GP{}, VCC, GND".format(
        config.OLED_ADDR, config.I2C_SDA_PIN, config.I2C_SCL_PIN)
    if found:
        hint += " (or set OLED_ADDR = {} in config.py)".format(hex(found[0]))
    report("OLED", False, hint)
elif b.oled is None:
    report("OLED", False, b.errors.get("oled", ""))
else:
    b.oled.fill(0)
    b.oled.rect(0, 0, 128, 64, 1)
    b.oled.text("HARDWARE TEST", 12, 8)
    b.oled.text("ADEYEMI T.O.", 16, 28)
    b.oled.text("CSC/2019/045", 16, 40)
    b.oled.show()
    report("OLED", ask("Do you see a box with text on the OLED?"))

# ---- 2. LEDs --------------------------------------------------------------
for _ in range(3):
    b.green.value(1); time.sleep_ms(300); b.green.value(0); time.sleep_ms(200)
report("Green LED", ask("Did the GREEN LED blink 3 times?"))
for _ in range(3):
    b.red.value(1); time.sleep_ms(300); b.red.value(0); time.sleep_ms(200)
report("Red LED", ask("Did the RED LED blink 3 times?"))

# ---- 3. Buzzer ------------------------------------------------------------
b.beep(100, times=3)
ok = ask("Did you hear 3 beeps?")
if not ok and not config.BUZZER_PASSIVE:
    print("  Hint: if it clicked but did not beep, set BUZZER_PASSIVE = True")
report("Buzzer", ok)

# ---- 4. Buttons -----------------------------------------------------------
if b.buttons:
    stuck = b.held()
    if stuck:
        report("Buttons", False, "reads pressed with nothing touched: {}. "
               "Is COM wired to GND?".format(stuck))
    else:
        remaining = set(b.buttons)
        print("Press each button once:", sorted(remaining), "(20 s)  [left = BACK, center = OK]")
        b.show("BUTTON TEST", "Press each:", " ".join(sorted(remaining)))
        deadline = time.ticks_add(time.ticks_ms(), 20000)
        while remaining and time.ticks_diff(deadline, time.ticks_ms()) > 0:
            name = b.pressed()
            if name and name in remaining:
                remaining.discard(name)
                b.beep(30)
                b.show("BUTTON TEST", "Got: " + name,
                       "Left:", " ".join(sorted(remaining)) or "none")
            time.sleep_ms(10)
        report("Buttons", not remaining,
               "not detected: {}".format(sorted(remaining)) if remaining else "")
else:
    print("(no buttons configured, skipping)")

# ---- 5. Fingerprint sensor ------------------------------------------------
b.show("SENSOR TEST", "Connecting...")
params = b.start_sensor()
if params is None:
    report("Sensor link", False, "{}. Check: sensor TX->GP{}, RX->GP{}, 3.3V, GND, "
           "and the 3.3VT/touch power wire if your module has one".format(
               b.errors.get("sensor"), config.FP_RX_PIN, config.FP_TX_PIN))
else:
    report("Sensor link", True,
           "capacity={capacity} level={security_level} packet={packet_size}".format(**params))
    count = b.fp.template_count()
    print("  Templates stored on sensor:", count)

    b.show("SENSOR TEST", "Place a finger", "on the sensor...")
    print("Place any finger on the sensor (10 s)...")
    if b.fp.wait_for_finger(10000):
        code = b.fp.image_to_template(1)
        report("Sensor capture", code == 0, "" if code == 0 else
               "image captured but feature extraction failed; try again / clean the glass")
        b.signal_ok() if code == 0 else b.signal_error()
    else:
        report("Sensor capture", False, "no finger detected in 10 s")

    if b.touch is not None:
        print("Testing TOUCH pin: touch and release the sensor within 8 s...")
        seen_on = seen_off = False
        deadline = time.ticks_add(time.ticks_ms(), 8000)
        while time.ticks_diff(deadline, time.ticks_ms()) > 0 and not seen_off:
            t = b.finger_touching()
            seen_on = seen_on or t
            seen_off = seen_off or (seen_on and not t)
            time.sleep_ms(20)
        report("Touch pin", seen_on and seen_off,
               "" if seen_on else "never went active; check GP{} or flip "
               "FP_TOUCH_ACTIVE_HIGH (or set FP_TOUCH_PIN = None)".format(config.FP_TOUCH_PIN))

# ---- Summary --------------------------------------------------------------
passed = sum(1 for r in results if r[1])
print("\n=== {}/{} passed ===".format(passed, len(results)))
for name, ok, detail in results:
    if not ok:
        print("  FAIL:", name, detail)
b.show("TEST COMPLETE", "{}/{} passed".format(passed, len(results)),
       *["X " + r[0] for r in results if not r[1]])
b.signal_ok() if passed == len(results) else b.signal_warn()
