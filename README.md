# UNILAG Attendance System

Fingerprint attendance for exams and lectures. The **device** is a Raspberry
Pi Pico WH with an AS608 fingerprint sensor and no screen or buttons; staff
control it and see every result in the **web app** on a phone or laptop.

| Part | Folder | Where it runs |
|---|---|---|
| Device firmware (MicroPython) | `firmware/` | Raspberry Pi Pico WH |
| Database, security, device API | `supabase/` | Supabase project |
| Staff web app | `webapp/` | https://exam-attendance-device.vercel.app |
| User guide, circuit diagram | `docs/` | — |

```
firmware/            copy ALL of these onto the Pico
  main.py            starts device_agent.py at power-up
  device_agent.py    waits for the web app; captures fingerprints; runs sessions
  attendance.py      attendance rules on the device; reports each scan to the app
  session.py         sign-in/out rules + power-cut-safe log
  cloud.py           Wi-Fi + calls to the database's device functions
  keepalive.py       keeps one secure connection to the server open (fast calls)
  setup_portal.py    the device's own Wi-Fi set-up page (when no network works)
  as608.py           fingerprint sensor driver
  board.py, config.py  hardware set-up (pins, LEDs, buzzer)
  clock.py, names.py time helpers; "ADEYEMI T.O." name formatting
  hwtest.py, fp_demo.py   bench tests (wiring check, sensor menu)
  enroll_local.py    offline bench testing only (not needed in use)
  ssd1306.py         OLED driver (unused: no screen fitted)
  wifi_config_example.py  optional: Wi-Fi networks + token in a file instead
tests/               PC tests, no hardware needed
docs/                user guide (PDF), circuit diagram
```

## Wiring

| Part | Pin on part | Pico pin (physical) |
|---|---|---|
| AS608 | VCC | 3V3(OUT) (36) |
| | GND | GND (38) |
| | TX | GP5 (7) |
| | RX | GP4 (6) |
| | TOUCH / WAK (6-wire only) | GP6 (9) — optional; then set `FP_TOUCH_PIN = 6` |
| | 3.3VT / touch VCC (6-wire only) | 3V3(OUT) (36) |
| Green LED (optional) | anode via 330 Ω | GP14 (19); cathode → GND |
| Red LED (optional) | anode via 330 Ω | GP15 (20); cathode → GND |
| Buzzer (optional) | via NPN (base 1 kΩ → GP16 (21)) | buzzer + → VBUS (40), − → collector, emitter → GND |

There is **no screen and no buttons**: results and controls are in the web
app. The LEDs and buzzer are optional but recommended, so the student gets
an immediate signal (green + one beep = accepted, red + long beep = refused,
red + two beeps = see the invigilator). See `docs/circuit-diagram.png`.

Use 3.3 V for the sensor; the Pico's pins are not 5 V tolerant. AS608 wire
colours are not standard — follow the labels on the sensor's board.

## Setting up a device (once)

1. Install **Thonny** (free, thonny.org). Hold BOOTSEL, plug the Pico in, and
   install MicroPython for the **Pico W / WH** (*Tools → Options → Interpreter*).
2. Upload every file in `firmware/` to the Pico (*View → Files*, select them,
   right-click → *Upload to /*). Delete any old `menu.py` from the Pico.
3. Run `hwtest.py` to check the LEDs, buzzer and sensor.
4. In the web app: **Admin → Devices → Register**. Copy the token (shown once).
5. Power the Pico (or run `main.py` in Thonny). With no token yet it opens
   its own Wi-Fi **UNILAG-Attendance-Setup** (password `unilag2026`, red
   light blinking). Join it from a phone, open **http://192.168.4.1**, enter
   the hotspot/Wi-Fi name and password and paste the token. The device
   restarts, connects and appears as **ready** on the web app's Home page.
   (Alternatively, put the token and networks in `wifi_config.py`, from
   `wifi_config_example.py`; that file never goes to GitHub.)

## Wi-Fi (no code needed)

- **Devices page** in the web app: add, change or remove the networks a device
  may use. An online device receives the change within seconds; passwords are
  write-only in the app (only the device, with its token, can read them).
- The device tries all known networks, last-working first (saved in
  `wifi_networks.json` on the Pico).
- If none works for about a minute, it opens the set-up Wi-Fi above for 10
  minutes, then tries the known networks again. Name/password are
  `SETUP_AP_SSID` / `SETUP_AP_PASSWORD` in `config.py`.
- The Home page shows each device: **ready**, **taking attendance** or
  **offline**, and which Wi-Fi it is on.

## Using it (all from the web app)

| Task | In the web app |
|---|---|
| Check the device / change its Wi-Fi | Home (status) · Devices (Wi-Fi) |
| Register a student | Students → + Add (details, photo, courses, consent) |
| Capture a fingerprint | Student page → Capture fingerprint; the steps appear on the phone |
| Schedule an exam/lecture | Sessions → + Schedule |
| Start taking attendance | Session page → **Start on device** |
| See each scan | Session page: large live result (photo, name, matric, time), recent scans, counts |
| Late arrival | **Allow late sign-in** (and Block again) |
| Someone must leave early | **Allow one early sign-out**, then they scan |
| Finish | **End session** (no more scans), then **Stop device** |
| Report | **Download CSV (Excel)** |

**Speed:** the device keeps one secure connection to the server open, so each
message takes a fraction of a second, and checks for commands every second
(every 3 s after 10 idle minutes, to save hotspot data). The web app is told
of each scan and command result the moment it happens (Supabase Realtime,
included in the free plan), so results appear on the phone in about a second.

If the Wi-Fi drops during an exam, the device keeps working and keeps every
record; the app catches up when the signal returns. After a power cut the
device goes straight back to the session it was running.

The full staff guide is `docs/UNILAG-Attendance-User-Guide.pdf`.

## PC tests (no hardware)

```bash
python3 tests/test_as608_sim.py
```

```bash
python3 tests/test_session.py
```

```bash
python3 tests/test_cloud.py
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
