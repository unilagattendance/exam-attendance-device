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
FP_TOUCH_PIN = 6       # sensor TOUCH/WAK output; set to None if not wired
FP_TOUCH_ACTIVE_HIGH = True

# ---- 0.96" SSD1306 OLED (I2C) ---------------------------------------------
I2C_ID = 0
I2C_SDA_PIN = 8        # GP8
I2C_SCL_PIN = 9        # GP9
I2C_FREQ = 400_000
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
BUTTONS = {
    "up": 10,
    "down": 11,
    "left": 12,
    "right": 13,
    "center": 17,
}
