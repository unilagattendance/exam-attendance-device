# ssd1306.py - minimal SSD1306 OLED driver (I2C) for MicroPython.
# Works with the common 0.96" 128x64 modules. Text uses the built-in 8x8
# font: 16 characters x 8 lines.

import framebuf


class SSD1306_I2C(framebuf.FrameBuffer):
    def __init__(self, width, height, i2c, addr=0x3C, external_vcc=False):
        self.width = width
        self.height = height
        self.i2c = i2c
        self.addr = addr
        self.external_vcc = external_vcc
        self.pages = height // 8
        self.buffer = bytearray(self.pages * width)
        super().__init__(self.buffer, width, height, framebuf.MONO_VLSB)
        self.init_display()

    def write_cmd(self, cmd):
        self.i2c.writeto(self.addr, bytes((0x80, cmd)))

    def init_display(self):
        for cmd in (
            0xAE,                                   # display off
            0x20, 0x00,                             # horizontal addressing
            0x40,                                   # start line 0
            0xA1,                                   # segment remap
            0xA8, self.height - 1,                  # multiplex ratio
            0xC8,                                   # COM scan direction
            0xD3, 0x00,                             # display offset
            0xDA, 0x02 if self.width > 2 * self.height else 0x12,
            0xD5, 0x80,                             # clock divide
            0xD9, 0x22 if self.external_vcc else 0xF1,
            0xDB, 0x30,                             # VCOMH
            0x81, 0xFF,                             # contrast
            0xA4,                                   # follow RAM
            0xA6,                                   # normal (not inverted)
            0x8D, 0x10 if self.external_vcc else 0x14,  # charge pump
            0xAF,                                   # display on
        ):
            self.write_cmd(cmd)
        self.fill(0)
        self.show()

    def poweroff(self):
        self.write_cmd(0xAE)

    def poweron(self):
        self.write_cmd(0xAF)

    def contrast(self, value):
        self.write_cmd(0x81)
        self.write_cmd(value)

    def invert(self, on):
        self.write_cmd(0xA7 if on else 0xA6)

    def show(self):
        for cmd in (0x21, 0, self.width - 1, 0x22, 0, self.pages - 1):
            self.write_cmd(cmd)
        # Send in 128-byte pieces: one 1 KB transfer takes ~90 ms at 100 kHz,
        # longer than the Pico's default 50 ms I2C timeout (ETIMEDOUT).
        mv = memoryview(self.buffer)
        for i in range(0, len(self.buffer), 128):
            self.i2c.writevto(self.addr, (b"\x40", mv[i:i + 128]))
