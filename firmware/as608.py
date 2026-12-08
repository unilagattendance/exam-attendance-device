# as608.py - MicroPython driver for AS608 / R307 / ZFM-20 family
# fingerprint sensors (Synochip protocol over UART).
#
# Terminology used here (the datasheet's "upload"/"download" are confusing):
#   get_template()  sensor  -> Pico   (datasheet: UpChar,   0x08)
#   put_template()  Pico    -> sensor (datasheet: DownChar, 0x09)
#
# Low-level methods return the sensor's confirmation code (OK == 0) so the
# caller can react to normal situations such as NO_FINGER without try/except.
# Communication failures (timeout, bad checksum) raise FingerprintError.

import time

try:
    import ustruct as struct
except ImportError:  # CPython (used by the PC tests)
    import struct

try:
    _ticks_ms = time.ticks_ms
    _ticks_add = time.ticks_add
    _ticks_diff = time.ticks_diff
    _sleep_ms = time.sleep_ms
except AttributeError:  # CPython shim so the driver can be tested on a PC
    def _ticks_ms():
        return int(time.monotonic() * 1000)

    def _ticks_add(a, b):
        return a + b

    def _ticks_diff(a, b):
        return a - b

    def _sleep_ms(ms):
        time.sleep(ms / 1000)


# ---- Packet identifiers ----------------------------------------------------
_HEADER = b"\xEF\x01"
PID_COMMAND = 0x01
PID_DATA = 0x02
PID_ACK = 0x07
PID_END = 0x08

# ---- Instruction codes -----------------------------------------------------
_GEN_IMG = 0x01
_IMG2TZ = 0x02
_MATCH = 0x03
_SEARCH = 0x04
_REG_MODEL = 0x05
_STORE = 0x06
_LOAD_CHAR = 0x07
_UP_CHAR = 0x08
_DOWN_CHAR = 0x09
_DELETE = 0x0C
_EMPTY = 0x0D
_SET_SYS_PARA = 0x0E
_READ_SYS_PARA = 0x0F
_VERIFY_PWD = 0x13
_TEMPLATE_NUM = 0x1D
_READ_INDEX = 0x1F

# ---- Confirmation codes (from the sensor) ----------------------------------
OK = 0x00
PACKET_RECEIVE_ERR = 0x01
NO_FINGER = 0x02
IMAGE_FAIL = 0x03
IMAGE_MESSY = 0x06
FEATURE_FAIL = 0x07
NO_MATCH = 0x08
NOT_FOUND = 0x09
ENROLL_MISMATCH = 0x0A
BAD_LOCATION = 0x0B
DB_READ_FAIL = 0x0C
UPLOAD_FEATURE_FAIL = 0x0D
PACKET_RESPONSE_FAIL = 0x0E
UPLOAD_IMAGE_FAIL = 0x0F
DELETE_FAIL = 0x10
DB_CLEAR_FAIL = 0x11
WRONG_PASSWORD = 0x13
INVALID_IMAGE = 0x15
FLASH_ERR = 0x18
INVALID_REG = 0x1A

# ---- Driver-side error codes (never sent by the sensor) --------------------
ERR_TIMEOUT = 0x100
ERR_CHECKSUM = 0x101
ERR_BAD_PACKET = 0x102
ERR_DUPLICATE = 0x103
ERR_LIBRARY_FULL = 0x104
ERR_NO_FINGER_TIMEOUT = 0x105

_MESSAGES = {
    OK: "OK",
    PACKET_RECEIVE_ERR: "packet receive error",
    NO_FINGER: "no finger on sensor",
    IMAGE_FAIL: "failed to capture image",
    IMAGE_MESSY: "image too messy",
    FEATURE_FAIL: "too few features",
    NO_MATCH: "fingers do not match",
    NOT_FOUND: "no match in library",
    ENROLL_MISMATCH: "the two scans did not match",
    BAD_LOCATION: "slot number out of range",
    DB_READ_FAIL: "error reading template",
    UPLOAD_FEATURE_FAIL: "template upload failed",
    PACKET_RESPONSE_FAIL: "cannot receive data packets",
    UPLOAD_IMAGE_FAIL: "image upload failed",
    DELETE_FAIL: "delete failed",
    DB_CLEAR_FAIL: "clear library failed",
    WRONG_PASSWORD: "wrong password",
    INVALID_IMAGE: "no valid image",
    FLASH_ERR: "flash write error",
    INVALID_REG: "invalid register",
    ERR_TIMEOUT: "no reply from sensor (check wiring/baud)",
    ERR_CHECKSUM: "checksum error",
    ERR_BAD_PACKET: "unexpected packet",
    ERR_DUPLICATE: "finger already enrolled",
    ERR_LIBRARY_FULL: "sensor library is full",
    ERR_NO_FINGER_TIMEOUT: "timed out waiting for finger",
}

_PACKET_SIZES = (32, 64, 128, 256)

_COMMAND_NAMES = {
    _GEN_IMG: "take image", _IMG2TZ: "read features", _MATCH: "match", _SEARCH: "search",
    _REG_MODEL: "combine scans", _STORE: "store template", _LOAD_CHAR: "load template",
    _UP_CHAR: "send template to Pico", _DOWN_CHAR: "receive template", _DELETE: "delete",
    _EMPTY: "empty library", _SET_SYS_PARA: "set parameter", _READ_SYS_PARA: "read parameters",
    _VERIFY_PWD: "verify password", _TEMPLATE_NUM: "count templates", _READ_INDEX: "read index",
}


def message(code):
    return _MESSAGES.get(code, "unknown code 0x{:02X}".format(code))


class FingerprintError(Exception):
    def __init__(self, code, where="", slot=None):
        self.code = code
        self.slot = slot  # for ERR_DUPLICATE: the slot that already has it
        text = message(code)
        if where:
            text = where + ": " + text
        super().__init__(text)


class AS608:
    def __init__(self, uart, address=0xFFFFFFFF, password=0, timeout_ms=1000):
        self.uart = uart
        self.address = address
        self._addr = struct.pack(">I", address)
        self.password = password
        self.timeout_ms = timeout_ms
        self.packet_gap_ms = 10  # pause between template data packets
        # Filled in by begin()/read_parameters():
        self.packet_size = 128
        self.capacity = 0
        self.security_level = 0
        self.status = 0

    # ===================================================================
    # Framing
    # ===================================================================
    def _write_packet(self, pid, payload):
        length = len(payload) + 2
        csum = (pid + (length >> 8) + (length & 0xFF) + sum(payload)) & 0xFFFF
        self.uart.write(
            _HEADER
            + self._addr
            + bytes((pid, length >> 8, length & 0xFF))
            + bytes(payload)
            + struct.pack(">H", csum)
        )

    def _read_exact(self, n, deadline):
        buf = bytearray()
        while len(buf) < n:
            chunk = self.uart.read(n - len(buf))
            if chunk:
                buf.extend(chunk)
            elif _ticks_diff(deadline, _ticks_ms()) <= 0:
                raise FingerprintError(ERR_TIMEOUT, "read")
            else:
                _sleep_ms(1)
        return buf

    def _read_packet(self, timeout_ms=None):
        deadline = _ticks_add(_ticks_ms(), timeout_ms or self.timeout_ms)
        # Sync to 0xEF 0x01 (skips any stray bytes, e.g. power-on 0x55)
        prev = 0
        while True:
            b = self._read_exact(1, deadline)[0]
            if prev == 0xEF and b == 0x01:
                break
            prev = b
        head = self._read_exact(7, deadline)  # address(4) pid(1) length(2)
        pid = head[4]
        length = (head[5] << 8) | head[6]
        if length < 2:
            raise FingerprintError(ERR_BAD_PACKET, "length")
        body = self._read_exact(length, deadline)
        payload = bytes(body[:-2])
        csum = (body[-2] << 8) | body[-1]
        if (pid + head[5] + head[6] + sum(payload)) & 0xFFFF != csum:
            raise FingerprintError(ERR_CHECKSUM, "read")
        return pid, payload

    def _flush_input(self):
        while self.uart.any():
            self.uart.read()

    def _command(self, payload, timeout_ms=None):
        """Send a command packet, return (confirmation_code, rest_of_reply)."""
        self._flush_input()
        self._write_packet(PID_COMMAND, payload)
        try:
            pid, data = self._read_packet(timeout_ms)
        except FingerprintError as e:
            # Name the command, so an error says which step failed.
            raise FingerprintError(e.code, _COMMAND_NAMES.get(payload[0], "command 0x%02X" % payload[0]))
        if pid != PID_ACK or not data:
            raise FingerprintError(ERR_BAD_PACKET, _COMMAND_NAMES.get(payload[0], "ack"))
        return data[0], data[1:]

    def resync(self):
        """Recover after the sensor stopped answering mid-transfer: give it
        time to finish or give up on what it was receiving, drop anything
        half-read, then check it answers again. Returns True if it does."""
        _sleep_ms(300)
        self._flush_input()
        try:
            return self.verify_password()
        except FingerprintError:
            _sleep_ms(1000)
            self._flush_input()
            try:
                return self.verify_password()
            except FingerprintError:
                return False

    # ===================================================================
    # Setup / information
    # ===================================================================
    def begin(self):
        """Check the sensor answers and the password is right, then read its
        parameters. Raises FingerprintError on failure."""
        if not self.verify_password():
            raise FingerprintError(WRONG_PASSWORD, "begin")
        self.read_parameters()
        return True

    def verify_password(self):
        code, _ = self._command(bytes((_VERIFY_PWD,)) + struct.pack(">I", self.password))
        return code == OK

    def read_parameters(self):
        code, d = self._command(bytes((_READ_SYS_PARA,)))
        if code != OK or len(d) < 16:
            raise FingerprintError(code if code != OK else ERR_BAD_PACKET, "read_parameters")
        status, sys_id, capacity, level = struct.unpack(">HHHH", d[0:8])
        address = struct.unpack(">I", d[8:12])[0]
        size_code, baud_n = struct.unpack(">HH", d[12:16])
        self.status = status
        self.capacity = capacity
        self.security_level = level
        self.packet_size = _PACKET_SIZES[size_code] if size_code < 4 else 128
        return {
            "status": status,
            "system_id": sys_id,
            "capacity": capacity,
            "security_level": level,
            "address": address,
            "packet_size": self.packet_size,
            "baud": baud_n * 9600,
        }

    def set_security_level(self, level):
        """1 (lenient, fewer rejections) .. 5 (strict, fewer false matches).
        Factory default is usually 3."""
        if not 1 <= level <= 5:
            raise ValueError("level must be 1..5")
        code, _ = self._command(bytes((_SET_SYS_PARA, 5, level)))
        if code == OK:
            self.security_level = level
        return code

    def template_count(self):
        code, d = self._command(bytes((_TEMPLATE_NUM,)))
        if code != OK:
            raise FingerprintError(code, "template_count")
        return (d[0] << 8) | d[1]

    def used_slots(self):
        """Return a sorted list of slot numbers that hold a template."""
        slots = []
        pages = (self.capacity + 255) // 256 if self.capacity else 4
        for page in range(pages):
            code, d = self._command(bytes((_READ_INDEX, page)))
            if code != OK:
                raise FingerprintError(code, "used_slots")
            for i in range(len(d)):
                byte = d[i]
                for bit in range(8):
                    if byte & (1 << bit):
                        slot = page * 256 + i * 8 + bit
                        if not self.capacity or slot < self.capacity:
                            slots.append(slot)
        return slots

    def first_free_slot(self):
        used = set(self.used_slots())
        for slot in range(self.capacity):
            if slot not in used:
                return slot
        return None

    # ===================================================================
    # Image / template primitives
    # ===================================================================
    def get_image(self):
        """Capture an image. Returns OK, NO_FINGER, IMAGE_FAIL ..."""
        code, _ = self._command(bytes((_GEN_IMG,)))
        return code

    def image_to_template(self, buffer_id=1):
        """Convert the captured image into features in char buffer 1 or 2."""
        code, _ = self._command(bytes((_IMG2TZ, buffer_id)), 2000)
        return code

    def create_model(self):
        """Combine char buffers 1 and 2 into one template (in both buffers)."""
        code, _ = self._command(bytes((_REG_MODEL,)), 2000)
        return code

    def store(self, slot, buffer_id=1):
        code, _ = self._command(bytes((_STORE, buffer_id)) + struct.pack(">H", slot), 2000)
        return code

    def load(self, slot, buffer_id=1):
        code, _ = self._command(bytes((_LOAD_CHAR, buffer_id)) + struct.pack(">H", slot), 2000)
        return code

    def delete(self, slot, count=1):
        code, _ = self._command(bytes((_DELETE,)) + struct.pack(">HH", slot, count), 2000)
        return code

    def empty_library(self):
        code, _ = self._command(bytes((_EMPTY,)), 5000)
        return code

    def match(self):
        """Compare char buffers 1 and 2. Returns (code, score)."""
        code, d = self._command(bytes((_MATCH,)), 2000)
        score = (d[0] << 8) | d[1] if code == OK and len(d) >= 2 else 0
        return code, score

    def search(self, buffer_id=1, start=0, count=None):
        """Search the library for char buffer contents.
        Returns (code, slot, score); code is OK or NOT_FOUND normally."""
        if count is None:
            count = (self.capacity or 1000) - start
        code, d = self._command(
            bytes((_SEARCH, buffer_id)) + struct.pack(">HH", start, count), 3000
        )
        if code == OK and len(d) >= 4:
            slot, score = struct.unpack(">HH", d[0:4])
            return code, slot, score
        return code, None, 0

    # ===================================================================
    # Template transfer (needed for cloud storage / roster loading)
    # ===================================================================
    def get_template(self, buffer_id=1):
        """Read the template in a char buffer out of the sensor. Use load()
        first to fetch one from a library slot. Returns bytes (usually 512)."""
        code, _ = self._command(bytes((_UP_CHAR, buffer_id)), 2000)
        if code != OK:
            raise FingerprintError(code, "get_template")
        data = bytearray()
        while True:
            pid, payload = self._read_packet(2000)
            if pid not in (PID_DATA, PID_END):
                raise FingerprintError(ERR_BAD_PACKET, "get_template")
            data.extend(payload)
            if pid == PID_END:
                return bytes(data)

    def put_template(self, data, buffer_id=1):
        """Send template bytes (from get_template) into a char buffer.
        Follow with store(slot, buffer_id) to save it in the library."""
        code, _ = self._command(bytes((_DOWN_CHAR, buffer_id)), 2000)
        if code != OK:
            raise FingerprintError(code, "put_template")
        size = self.packet_size
        n = len(data)
        for offset in range(0, n, size):
            last = offset + size >= n
            self._write_packet(PID_END if last else PID_DATA, data[offset:offset + size])
            # The sensor drops data if packets arrive back to back (confirmed on
            # a real AS608), so wait until each packet has been sent, then pause.
            if hasattr(self.uart, "flush"):
                self.uart.flush()
                _sleep_ms(self.packet_gap_ms)
            else:  # older MicroPython: allow for the transmit time (~25 ms) too
                _sleep_ms(30 + self.packet_gap_ms)
        _sleep_ms(50)  # give the sensor time to digest before the next command
        return OK

    def load_template_to_slot(self, data, slot):
        """put_template() + store() in one go. Returns confirmation code."""
        self.put_template(data, 1)
        return self.store(slot, 1)

    # ===================================================================
    # High-level helpers
    # ===================================================================
    def wait_for_finger(self, timeout_ms=10000, poll_ms=50):
        """Wait until an image is captured. Returns True, or False on timeout."""
        deadline = _ticks_add(_ticks_ms(), timeout_ms)
        while _ticks_diff(deadline, _ticks_ms()) > 0:
            if self.get_image() == OK:
                return True
            _sleep_ms(poll_ms)
        return False

    def wait_for_removal(self, timeout_ms=10000, poll_ms=50):
        deadline = _ticks_add(_ticks_ms(), timeout_ms)
        while _ticks_diff(deadline, _ticks_ms()) > 0:
            if self.get_image() == NO_FINGER:
                return True
            _sleep_ms(poll_ms)
        return False

    def capture(self, buffer_id=1, timeout_ms=10000):
        """Wait for a finger and convert it into char buffer `buffer_id`."""
        if not self.wait_for_finger(timeout_ms):
            raise FingerprintError(ERR_NO_FINGER_TIMEOUT, "capture")
        code = self.image_to_template(buffer_id)
        if code != OK:
            raise FingerprintError(code, "capture")

    def identify(self, timeout_ms=0):
        """Scan once and search the library.
        timeout_ms=0 -> single non-blocking attempt.
        Returns (slot, score) if matched, None if no finger, or raises
        FingerprintError(NOT_FOUND) for an unknown finger."""
        if timeout_ms:
            if not self.wait_for_finger(timeout_ms):
                return None
        elif self.get_image() != OK:
            return None
        code = self.image_to_template(1)
        if code != OK:
            raise FingerprintError(code, "identify")
        code, slot, score = self.search(1)
        if code != OK:
            raise FingerprintError(code, "identify")
        return slot, score

    def enroll(self, slot=None, on_status=None, check_duplicate=True, timeout_ms=15000):
        """Two-scan enrollment.
        on_status(event) is called with: "place", "remove", "again",
        "processing", "stored".
        Returns (slot, template_bytes). Raises FingerprintError on failure
        (code ERR_DUPLICATE with .slot set if the finger is already enrolled)."""
        def status(event):
            if on_status:
                on_status(event)

        if slot is None:
            slot = self.first_free_slot()
            if slot is None:
                raise FingerprintError(ERR_LIBRARY_FULL, "enroll")
        elif self.capacity and not 0 <= slot < self.capacity:
            raise FingerprintError(BAD_LOCATION, "enroll")

        status("place")
        self.capture(1, timeout_ms)

        if check_duplicate:
            code, found, _ = self.search(1)
            if code == OK:
                raise FingerprintError(ERR_DUPLICATE, "enroll", slot=found)

        status("remove")
        self.wait_for_removal(timeout_ms)
        status("again")
        self.capture(2, timeout_ms)

        status("processing")
        code = self.create_model()
        if code != OK:
            raise FingerprintError(code, "enroll")
        code = self.store(slot, 1)
        if code != OK:
            raise FingerprintError(code, "enroll")
        template = self.get_template(1)
        status("stored")
        return slot, template
