# Fingerprint Attendance Device

| Part | Folder | Where it runs |
|---|---|---|
| Device firmware (MicroPython) | `firmware/` | Raspberry Pi Pico WH |
| Database, security, device API | `supabase/` | Supabase project |
| Staff web app | `webapp/` | https://exam-attendance-device.vercel.app |


Exam and lecture attendance on a Raspberry Pi Pico WH with an AS608
fingerprint sensor, 1.3" OLED, LEDs, buzzer and four push buttons.

```
firmware/            copy ALL of these onto the Pico
  config.py          pin numbers and settings (edit this, nothing else)
  as608.py           fingerprint sensor driver
  ssd1306.py         OLED driver
  board.py           sets up all hardware + LED/beep/OLED/button helpers
  hwtest.py          step 1: wiring check, part by part
  fp_demo.py         step 2: enroll / identify / export / import from the shell
  enroll_local.py    step 3: set up a session and register students offline (Thonny)
  attendance.py      step 3: attendance mode (sign in / sign out)
  menu.py, main.py   step 4: start-up menu (enrollment, download, attendance, upload)
  cloud.py           step 4: Wi-Fi link to the Supabase database
  session.py         attendance rules + power-cut-safe log
  clock.py, names.py time helpers; "ADEYEMI T.O." name formatting
  wifi_config_example.py  copy to wifi_config.py: Wi-Fi networks + device token
tests/
  test_as608_sim.py  driver test against a simulated sensor (no hardware)
  test_session.py    attendance rules, clock and name tests
  test_cloud.py      cloud link + enrollment against a fake server and sensor
docs/
  circuit-diagram.svg/.png   wiring diagram (make_circuit_diagram.py draws it)
```

## Wiring

| Part | Pin on part | Pico pin (physical) |
|---|---|---|
| AS608 | VCC (often red) | 3V3(OUT) (36) |
| | GND (often black) | GND (38) |
| | TX | GP5 (7) |
| | RX | GP4 (6) |
| | TOUCH / WAK (6-wire only) | GP6 (9) — optional; then set `FP_TOUCH_PIN = 6` |
| | 3.3VT / touch VCC (6-wire only) | 3V3(OUT) (36) |
| OLED | VDD / GND | 3V3(OUT) (36) / GND (38) |
| | SDA | GP0 (1) |
| | SCK / SCL | GP1 (2) |
| Green LED | anode via 330 Ω | GP14 (19); cathode → GND |
| Red LED | anode via 330 Ω | GP15 (20); cathode → GND |
| Buzzer | via NPN (base 1 kΩ → GP16 (21)) | buzzer + → 3V3/VBUS, − → collector, emitter → GND |
| 4 push buttons | UP / DOWN / BACK / OK | GP10 (14) / GP11 (15) / GP12 (16) / GP13 (17); other leg of each → GND (18) |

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

## Step 3: attendance mode

Upload **all** files in `firmware/` again (several are new or changed).
**Note:** uploading `config.py` replaces your copy, so redo any edits you made
(baud rate, OLED address, buzzer type). Change `ADMIN_PIN` from `1234`.

**1. Register test students — run `enroll_local.py`:**

- `1` Session details: course, title, exam or lecture, venue, date, start time, duration.
- `2` Set start time to NOW: quickest way to test (sign-in opens immediately).
- `3` Add student: surname, other names, matric number, then enroll 1 or 2 fingers.
- `7` Remove unassigned fingerprints: clears leftovers from `fp_demo.py`.

Everything is saved in `session.json` on the Pico. (The phone app will
replace this step later and produce the same file.)

**2. Take attendance — run `attendance.py`:**

| Scan | Result | Signal |
|---|---|---|
| First scan | `SIGNED IN 08:57` + name, matric, count | green + 1 beep |
| Scan again ≥ 30 min later (exam) | `SIGNED OUT 11:02`, duration | green + 1 beep |
| Scan again within 30 min | `TOO EARLY TO SIGN OUT`, wait time | red + 2 beeps |
| Same student within 10 s | shows current status again | none |
| More than 30 min after start | `SIGN-IN CLOSED` | red + long beep |
| More than 60 min before start | `NOT OPEN YET` | red + 2 beeps |
| Enrolled, but not on this session's list | `NOT REGISTERED` | red + long beep |
| Unknown finger | `NOT RECOGNISED` | red + long beep |

Lecture sessions are sign-in only (`ALREADY PRESENT` on a second scan).
All times are in `config.py` (`MIN_SIGNOUT_MINUTES`, `SIGNIN_CUTOFF_MINUTES`,
`EARLY_SIGNIN_MINUTES`). For a quick test set `MIN_SIGNOUT_MINUTES = 1`.

**Invigilator controls** — type in the Thonny Shell while it runs:
`status`, `present`, `absent`, `late` (toggle late sign-in), `early` (let the
next student sign out early), `end`, `log`, `quit`.
Or press **OK** on the device, enter the PIN (UP/DOWN change a digit, OK =
next digit / enter, BACK = previous digit) for the same options on the OLED,
plus **Exit attendance** to return to the main menu without a laptop.

**The log:** every sign-in/out is written immediately to
`att_<session>.jsonl` on the Pico, so a power cut loses nothing; restart and
everyone's status is restored. This file is what will be uploaded to the cloud.

**The clock:** Thonny sets the Pico's clock when it connects (check *Tools →
Options → Interpreter*: "Synchronize device's real time clock" and "Use local
time" are ticked). On a power bank there is no Thonny, so copy
`wifi_config_example.py` to `wifi_config.py`, add your phone hotspot, and the
device gets the time from the internet at start-up.

**Start automatically on power-up:** `main.py` (step 4) starts the device
menu on power-up. Press Stop in Thonny to regain control.

## Step 4: connect the device to the cloud

**1. Register the device** in the web app: Admin → Devices → Register. Copy the
token it shows (shown once; keep it private).

**2. Create `wifi_config.py` on the Pico:** open `wifi_config_example.py`, fill
in your Wi-Fi (a phone hotspot works) and paste the token into `DEVICE_TOKEN`,
then *File → Save as… → Raspberry Pi Pico* as **`wifi_config.py`**. This file
never goes to GitHub.

**3. Upload all files in `firmware/`** (new: `cloud.py`, `menu.py`, `main.py`).
Re-apply any edits to `config.py` (pins, `ADMIN_PIN`).

**4. Run `main.py`** (or unplug and replug: it starts by itself). The device
connects, sets its clock from the server and shows the **main menu**. Choose
with the buttons (UP/DOWN, OK, BACK), or type the number in Thonny's Shell:

| Option | What it does |
|---|---|
| 1 Enrollment mode | Waits for "Capture fingerprint" from the web app; shows the student's name, takes two scans, sends the template |
| 2 Download session | Lists sessions from yesterday to 7 days ahead; loads the chosen one's students and fingerprints into the sensor |
| 3 Take attendance | Runs the loaded session; uploads sign-ins and sign-outs every 2 minutes (`UPLOAD_EVERY_S`) |
| 4 Upload now | Sends anything not yet uploaded |
| 5 Device info | Device name, Wi-Fi, clock, sensor count, loaded session |

**A full run:** register students in the web app (Enrollment mode on the
device) → schedule the exam in the web app → on the morning, Download session
→ Take attendance → watch the live view in the web app.

- No signal in the hall? Attendance keeps working; the screen shows *Offline*
  and uploads catch up later (or use Upload now).
- Uploading twice is safe: the server ignores lines it already has.
- The idle screen's fifth line shows the sync state: *3 to upload*, *Synced 10:42* or *Offline*.
- Shell command `sync` uploads immediately during attendance.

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
