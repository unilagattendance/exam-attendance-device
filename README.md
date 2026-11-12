# Fingerprint Attendance Device — Steps 1 & 2

Hardware check + AS608 driver for a Raspberry Pi Pico WH.

```
firmware/            copy ALL of these onto the Pico
  config.py          pin numbers and settings (edit this, nothing else)
  as608.py           fingerprint sensor driver
  ssd1306.py         OLED driver
  board.py           sets up all hardware + LED/beep/OLED/button helpers
  hwtest.py          step 1: wiring check, part by part
  fp_demo.py         step 2: enroll / identify / export / import from the shell
tests/
  test_as608_sim.py  runs on your PC against a simulated sensor (no hardware)
```

## Wiring

| Part | Pin on part | Pico pin (physical) |
|---|---|---|
| AS608 | VCC (often red) | 3V3(OUT) (36) |
| | GND (often black) | GND (38) |
| | TX | GP5 (7) |
| | RX | GP4 (6) |
| | TOUCH / WAK (6-wire only) | GP6 (9) — optional |
| | 3.3VT / touch VCC (6-wire only) | 3V3(OUT) (36) |
| OLED | VCC / GND | 3V3(OUT) / GND |
| | SDA | GP8 (11) |
| | SCL | GP9 (12) |
| Green LED | anode via 330 Ω | GP14 (19); cathode → GND |
| Red LED | anode via 330 Ω | GP15 (20); cathode → GND |
| Buzzer | via NPN (base 1 kΩ → GP16 (21)) | buzzer + → 3V3/VBUS, − → collector, emitter → GND |
| 5-way switch | UP / DWN / LFT / RHT / MID | GP10 / GP11 / GP12 / GP13 / GP17; COM → GND |

**Check your sensor's wire colours against its seller's diagram.** AS608 cable
colours are not standard. TX of the sensor always goes to RX of the Pico.
Use 3.3 V, not 5 V, unless your module's datasheet clearly says 5 V.

## Setup (once)

1. Install **Thonny** (free, thonny.org).
2. Hold BOOTSEL on the Pico, plug in USB, release. In Thonny:
   *Tools → Options → Interpreter → MicroPython (Raspberry Pi Pico) →
   Install or update MicroPython*, and choose the **Pico W / WH** variant.
3. Open each file in `firmware/` and *File → Save as… → Raspberry Pi Pico*,
   keeping the same name. (Or select them all in Thonny's file panel and
   *Upload to /*.)

## Step 1: hardware test

Open `hwtest.py` in Thonny and press **Run (F5)**. Answer the y/n questions in
the Shell. Each part prints PASS/FAIL with a hint. Common fixes:

- *OLED: nothing at 0x3C* — swap SDA/SCL, or the test prints the address it
  did find; put that in `OLED_ADDR`.
- *Sensor: no reply* — TX/RX swapped (most common), wrong voltage, or the
  module was set to another baud rate (try `FP_BAUD = 9600` or `115200`).
- *Buzzer clicks but no tone* — set `BUZZER_PASSIVE = True`.
- *Buttons read pressed with nothing touched* — COM isn't on GND.

## Step 2: fingerprint demo

Run `fp_demo.py`. From the menu:

1. **Enroll** a finger — follow the OLED (place, remove, place again).
   Enrolling the same finger twice is rejected with `ALREADY ENROLLED`.
2. **Identify** — scan enrolled and unenrolled fingers; watch the score.
3. **Export** a slot → copy the base64 text, **Delete** that slot, then
   **Import** the text into another slot and **Identify** again. If it still
   matches, template transfer works — this is what the cloud sync will use.

## PC test (no hardware)

```bash
python3 tests/test_as608_sim.py
```

## Driver quick reference

```python
fp.begin()                          # check link + read capacity/packet size
slot, template = fp.enroll()        # two scans, duplicate check, returns 512 bytes
fp.identify()                       # (slot, score) | None (no finger) | raises NOT_FOUND
fp.load(slot); fp.get_template()    # sensor -> Pico
fp.load_template_to_slot(data, s)   # Pico -> sensor
fp.used_slots(), fp.first_free_slot(), fp.delete(s), fp.empty_library()
fp.set_security_level(1..5)         # higher = stricter matching
```
