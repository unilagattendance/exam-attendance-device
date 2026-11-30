# config.py - pin map and settings for the attendance device.
# Change the numbers here if you wire things differently; no other file
# should hard-code a pin number.

# ---- AS608 fingerprint sensor (UART) --------------------------------------
FP_UART_ID = 1
FP_TX_PIN = 4          # Pico GP4 (UART1 TX)  -> sensor RX
FP_RX_PIN = 5          # Pico GP5 (UART1 RX)  <- sensor TX
FP_BAUD = 57600        # AS608 factory default
FP_PASSWORD = 0x00000000
FP_ADDRESS = 0xFFFFFFFF
FP_TOUCH_PIN = None    # GPIO of the sensor TOUCH/WAK wire (e.g. 6), or None if not wired
FP_TOUCH_ACTIVE_HIGH = True

# ---- 0.96" SSD1306 OLED (I2C) ---------------------------------------------
I2C_ID = 0
I2C_SDA_PIN = 0        # GP0 (physical pin 1)
I2C_SCL_PIN = 1        # GP1 (physical pin 2)
I2C_FREQ = 100_000     # 100 kHz is reliable on breadboards; 400_000 is faster
OLED_ADDR = 0x3C       # some modules use 0x3D
OLED_WIDTH = 128
OLED_HEIGHT = 64

# ---- Signals --------------------------------------------------------------
LED_GREEN_PIN = 14     # through a 330 ohm resistor to the LED anode
LED_RED_PIN = 15
BUZZER_PIN = 16        # via NPN transistor (1k base resistor)
BUZZER_PASSIVE = False # True if your buzzer needs a tone (passive / no oscillator)
BUZZER_FREQ = 2700     # only used for passive buzzers

# ---- 5-way navigation switch (common -> GND, internal pull-ups) ----------
# Set a value to None for any direction you have not wired.
# Four tactile push buttons, each between its GPIO and GND (pins 14-18 in a row).
# Internal names: "center" = OK / select, "left" = BACK.
BUTTONS = {
    "up": 10,        # UP    - GP10, physical pin 14
    "down": 11,      # DOWN  - GP11, physical pin 15
    "left": 12,      # BACK  - GP12, physical pin 16
    "center": 13,    # OK    - GP13, physical pin 17
    "right": None,   # not used with 4 buttons (a 5-way switch would use it)
}

# ---- Attendance rules -----------------------------------------------------
MIN_SIGNOUT_MINUTES = 30     # students cannot sign out sooner than this
SIGNIN_CUTOFF_MINUTES = 30   # sign-in closes this long after the start time
EARLY_SIGNIN_MINUTES = 60    # sign-in opens this long before the start time
REPEAT_SCAN_SECONDS = 10     # a second scan this soon just re-shows the status
MIN_MATCH_SCORE = 0          # extra score threshold on top of the sensor's own
                             # (0 = trust the sensor's security level)
RESULT_SCREEN_MS = 3000      # how long a result stays on the OLED
SCAN_POLL_MS = 150           # how often to check for a finger
ADMIN_PIN = "1234"           # invigilator menu PIN (change this!)

# ---- Clock ----------------------------------------------------------------
UTC_OFFSET_HOURS = 1         # Nigeria (WAT); used when the time comes from the internet

# ---- Cloud (Supabase) -----------------------------------------------------
# The publishable key is public by design; the device's own secret token
# goes in wifi_config.py, which never leaves the Pico.
SUPABASE_URL = "https://bajdrtscfhdzherpbskn.supabase.co"
SUPABASE_KEY = "sb_publishable_vo4RvDFmhhmqxsUVCq4PUg_6u0kRBeT"
UPLOAD_EVERY_S = 120         # attendance upload interval while a session runs
ENROLL_POLL_S = 2            # how often enrollment mode asks for new requests
