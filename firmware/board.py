# board.py - creates every hardware object from config.py and offers simple
# helpers (LEDs, beeps, OLED text, buttons). Each part is optional: if the
# OLED or sensor is missing, the rest still works and the error is kept in
# board.errors so a test script can report it.

import time
from machine import Pin, UART, I2C, PWM

import config
from as608 import AS608


class Board:
    def __init__(self):
        self.errors = {}

        # LEDs
        self.green = Pin(config.LED_GREEN_PIN, Pin.OUT, value=0)
        self.red = Pin(config.LED_RED_PIN, Pin.OUT, value=0)

        # Buzzer
        if config.BUZZER_PASSIVE:
            self._pwm = PWM(Pin(config.BUZZER_PIN))
            self._pwm.freq(config.BUZZER_FREQ)
            self._pwm.duty_u16(0)
            self._buzzer = None
        else:
            self._pwm = None
            self._buzzer = Pin(config.BUZZER_PIN, Pin.OUT, value=0)

        # Buttons (active low, internal pull-ups)
        self.buttons = {}
        for name, pin in config.BUTTONS.items():
            if pin is not None:
                self.buttons[name] = Pin(pin, Pin.IN, Pin.PULL_UP)
        self._candidate = None    # reading waiting to be stable
        self._candidate_since = 0
        self._armed = True        # True once every contact has been released

        # OLED
        self.i2c = I2C(config.I2C_ID, sda=Pin(config.I2C_SDA_PIN),
                       scl=Pin(config.I2C_SCL_PIN), freq=config.I2C_FREQ,
                       timeout=200_000)
        self.oled = None
        try:
            if not getattr(config, "OLED_ENABLED", True):
                raise RuntimeError("OLED disabled in config")
            from ssd1306 import SSD1306_I2C
            self.oled = SSD1306_I2C(config.OLED_WIDTH, config.OLED_HEIGHT,
                                    self.i2c, addr=config.OLED_ADDR)
        except Exception as e:
            self.errors["oled"] = repr(e)

        # Fingerprint sensor
        self.uart = UART(config.FP_UART_ID, baudrate=config.FP_BAUD,
                         tx=Pin(config.FP_TX_PIN), rx=Pin(config.FP_RX_PIN),
                         rxbuf=1024, timeout=0)
        self.fp = AS608(self.uart, address=config.FP_ADDRESS,
                        password=config.FP_PASSWORD)
        self.touch = None
        if config.FP_TOUCH_PIN is not None:
            self.touch = Pin(config.FP_TOUCH_PIN, Pin.IN, Pin.PULL_DOWN
                             if config.FP_TOUCH_ACTIVE_HIGH else Pin.PULL_UP)

    # ---- sensor --------------------------------------------------------
    def start_sensor(self):
        """Returns sensor parameters dict, or None (error in self.errors)."""
        time.sleep_ms(200)  # sensor needs ~200 ms after power-up
        try:
            self.fp.begin()
            return self.fp.read_parameters()
        except Exception as e:
            self.errors["sensor"] = str(e)
            return None

    def finger_touching(self):
        """True/False from the TOUCH pin, or None if it is not wired."""
        if self.touch is None:
            return None
        return self.touch.value() == (1 if config.FP_TOUCH_ACTIVE_HIGH else 0)

    # ---- display -------------------------------------------------------
    def show(self, *lines, invert_first=False, echo=True):
        """Show up to 8 lines (16 chars each). Also prints to the console."""
        if echo:
            print(" | ".join(str(l) for l in lines if l != ""))
        if not self.oled:
            return
        o = self.oled
        o.fill(0)
        for i, line in enumerate(lines[:8]):
            text = str(line)[:16]
            if i == 0 and invert_first:
                o.fill_rect(0, 0, 128, 9, 1)
                o.text(text, 0, 1, 0)
            else:
                o.text(text, 0, i * 8 + (2 if invert_first else 0), 1)
        o.show()

    # ---- signals -------------------------------------------------------
    def buzz(self, on):
        if self._pwm:
            self._pwm.duty_u16(32768 if on else 0)
        else:
            self._buzzer.value(1 if on else 0)

    def beep(self, ms=80, times=1, gap_ms=80):
        for i in range(times):
            self.buzz(True)
            time.sleep_ms(ms)
            self.buzz(False)
            if i < times - 1:
                time.sleep_ms(gap_ms)

    def leds_off(self):
        self.green.value(0)
        self.red.value(0)

    def signal_ok(self):
        self.red.value(0)
        self.green.value(1)
        self.beep(80)
        time.sleep_ms(600)
        self.green.value(0)

    def signal_error(self):
        self.green.value(0)
        self.red.value(1)
        self.beep(500)
        time.sleep_ms(400)
        self.red.value(0)

    def signal_warn(self):
        self.green.value(0)
        self.red.value(1)
        self.beep(80, times=2)
        time.sleep_ms(500)
        self.red.value(0)

    # ---- buttons -------------------------------------------------------
    def held(self):
        """Names of buttons currently held down."""
        return [n for n, p in self.buttons.items() if p.value() == 0]

    def pressed(self, debounce_ms=40):
        """Return a button name once per press, else None.
        A press counts once the reading has been stable for debounce_ms.
        Pressing the stick can also close a side contact for a moment, so
        'center' wins whenever it is held, and nothing new is reported until
        every contact has been released."""
        down = self.held()
        name = ("center" if "center" in down else down[0]) if down else None
        now = time.ticks_ms()
        if name != self._candidate:
            self._candidate = name
            self._candidate_since = now
            return None
        if time.ticks_diff(now, self._candidate_since) < debounce_ms:
            return None
        if name is None:
            self._armed = True
            return None
        if self._armed:
            self._armed = False
            return name
        return None
