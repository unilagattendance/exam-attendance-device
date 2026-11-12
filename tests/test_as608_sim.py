"""PC test for firmware/as608.py using a simulated AS608 sensor.

Run on any computer with Python 3:   python tests/test_as608_sim.py
It checks packet framing, checksums, enrollment, duplicate detection,
search, template export/import and the slot index - no hardware needed.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "firmware"))
import as608  # noqa: E402
from as608 import AS608, FingerprintError  # noqa: E402

CAPACITY = 300
TEMPLATE_LEN = 512


def template_for(finger_id):
    return bytes((finger_id * 7 + i) & 0xFF for i in range(TEMPLATE_LEN))


class FakeSensor:
    """Speaks the AS608 UART protocol. Pretends a finger is present when
    `self.finger` is a number; `self.script` can schedule per-GenImg values."""

    def __init__(self, packet_size_code=2):
        self.inbox = bytearray()
        self.outbox = bytearray()
        self.finger = None
        self.script = []
        self.library = {}
        self.buffers = {1: None, 2: None}
        self.packet_size_code = packet_size_code
        self.level = 3
        self.receiving = None  # (buffer_id, bytearray) during DownChar
        self.corrupt_next = False
        self.outbox += b"\x55"  # some modules send this byte on power-up

    # --- UART interface used by the driver ---
    def write(self, data):
        self.inbox += data
        self._process()

    def read(self, n=-1):
        if not self.outbox:
            return None
        n = len(self.outbox) if n is None or n < 0 else n
        out, self.outbox = bytes(self.outbox[:n]), self.outbox[n:]
        return out

    def any(self):
        return len(self.outbox)

    # --- protocol ---
    def _send(self, pid, payload):
        length = len(payload) + 2
        csum = (pid + (length >> 8) + (length & 0xFF) + sum(payload)) & 0xFFFF
        if self.corrupt_next:
            csum ^= 1
            self.corrupt_next = False
        self.outbox += b"\xEF\x01\xFF\xFF\xFF\xFF" + bytes((pid, length >> 8, length & 0xFF)) + payload + struct.pack(">H", csum)

    def _ack(self, code, extra=b""):
        self._send(0x07, bytes((code,)) + extra)

    def _process(self):
        while len(self.inbox) >= 9:
            assert self.inbox[:2] == b"\xEF\x01", "bad header from driver"
            length = (self.inbox[7] << 8) | self.inbox[8]
            if len(self.inbox) < 9 + length:
                return
            pid = self.inbox[6]
            payload = bytes(self.inbox[9:9 + length - 2])
            csum = (self.inbox[9 + length - 2] << 8) | self.inbox[9 + length - 1]
            assert (pid + self.inbox[7] + self.inbox[8] + sum(payload)) & 0xFFFF == csum, "driver checksum wrong"
            self.inbox = self.inbox[9 + length:]
            if pid in (0x02, 0x08):
                assert self.receiving, "data packet without DownChar"
                assert len(payload) <= (32, 64, 128, 256)[self.packet_size_code]
                self.receiving[1].extend(payload)
                if pid == 0x08:
                    self.buffers[self.receiving[0]] = bytes(self.receiving[1])
                    self.receiving = None
            else:
                self._command(payload)

    def _current_finger(self):
        return self.script.pop(0) if self.script else self.finger

    def _command(self, p):
        op = p[0]
        if op == 0x13:  # VfyPwd
            self._ack(0 if p[1:5] == b"\0\0\0\0" else 0x13)
        elif op == 0x0F:  # ReadSysPara
            self._ack(0, struct.pack(">HHHHIHH", 0, 9, CAPACITY, self.level, 0xFFFFFFFF, self.packet_size_code, 6))
        elif op == 0x0E:  # SetSysPara
            if p[1] == 5:
                self.level = p[2]
            self._ack(0)
        elif op == 0x1D:  # TemplateNum
            self._ack(0, struct.pack(">H", len(self.library)))
        elif op == 0x1F:  # ReadIndexTable
            table = bytearray(32)
            for slot in self.library:
                if slot // 256 == p[1]:
                    i = slot % 256
                    table[i // 8] |= 1 << (i % 8)
            self._ack(0, bytes(table))
        elif op == 0x01:  # GenImg
            f = self._current_finger()
            self._last_image = f
            self._ack(0 if f is not None else 0x02)
        elif op == 0x02:  # Img2Tz
            self.buffers[p[1]] = template_for(self._last_image)
            self._ack(0)
        elif op == 0x05:  # RegModel
            if self.buffers[1] == self.buffers[2]:
                self._ack(0)
            else:
                self._ack(0x0A)
        elif op == 0x06:  # Store
            slot = struct.unpack(">H", p[2:4])[0]
            if slot >= CAPACITY:
                self._ack(0x0B)
            else:
                self.library[slot] = self.buffers[p[1]]
                self._ack(0)
        elif op == 0x07:  # LoadChar
            slot = struct.unpack(">H", p[2:4])[0]
            if slot in self.library:
                self.buffers[p[1]] = self.library[slot]
                self._ack(0)
            else:
                self._ack(0x0C)
        elif op == 0x04:  # Search
            start, count = struct.unpack(">HH", p[2:6])
            for slot in sorted(self.library):
                if start <= slot < start + count and self.library[slot] == self.buffers[p[1]]:
                    self._ack(0, struct.pack(">HH", slot, 180))
                    return
            self._ack(0x09)
        elif op == 0x0C:  # Delete
            slot, n = struct.unpack(">HH", p[1:5])
            for s in range(slot, slot + n):
                self.library.pop(s, None)
            self._ack(0)
        elif op == 0x0D:  # Empty
            self.library.clear()
            self._ack(0)
        elif op == 0x08:  # UpChar
            data = self.buffers[p[1]]
            self._ack(0)
            size = (32, 64, 128, 256)[self.packet_size_code]
            for off in range(0, len(data), size):
                self._send(0x08 if off + size >= len(data) else 0x02, data[off:off + size])
        elif op == 0x09:  # DownChar
            self.receiving = (p[1], bytearray())
            self._ack(0)
        else:
            self._ack(0x01)


class NoReply(FakeSensor):
    def write(self, data):
        pass


def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        check.failed += 1


check.failed = 0


def main():
    s = FakeSensor()
    fp = AS608(s, timeout_ms=200)
    fp.begin()
    check("begin + read_parameters", fp.capacity == CAPACITY and fp.packet_size == 128)
    check("empty library count", fp.template_count() == 0)

    # Enroll finger 1: place, (dup search uses same image), remove, place again
    s.script = [1, None, 1]
    events = []
    slot, tpl = fp.enroll(on_status=events.append, timeout_ms=500)
    check("enroll returns slot 0", slot == 0)
    check("enroll returns 512-byte template", tpl == template_for(1))
    check("enroll status events", events == ["place", "remove", "again", "processing", "stored"])

    # Duplicate detection
    s.script = [1]
    try:
        fp.enroll(timeout_ms=500)
        check("duplicate rejected", False)
    except FingerprintError as e:
        check("duplicate rejected", e.code == as608.ERR_DUPLICATE and e.slot == 0)

    # Mismatched second scan
    s.script = [2, None, 3]
    try:
        fp.enroll(timeout_ms=500)
        check("mismatch rejected", False)
    except FingerprintError as e:
        check("mismatch rejected", e.code == as608.ENROLL_MISMATCH)

    # Enroll finger 2 into a chosen slot
    s.script = [2, None, 2]
    slot, _ = fp.enroll(slot=257, timeout_ms=500)
    check("enroll into slot 257 (second index page)", slot == 257)
    check("used_slots", fp.used_slots() == [0, 257])
    check("first_free_slot", fp.first_free_slot() == 1)

    # Identify
    s.finger = 2
    check("identify known finger", fp.identify() == (257, 180))
    s.finger = 9
    try:
        fp.identify()
        check("identify unknown raises NOT_FOUND", False)
    except FingerprintError as e:
        check("identify unknown raises NOT_FOUND", e.code == as608.NOT_FOUND)
    s.finger = None
    check("identify with no finger returns None", fp.identify() is None)

    # Export -> wipe -> import -> identify (the cloud round trip)
    fp.load(257, 1)
    exported = fp.get_template(1)
    check("export template", exported == template_for(2))
    check("empty library", fp.empty_library() == 0 and fp.template_count() == 0)
    check("import template", fp.load_template_to_slot(exported, 5) == 0)
    s.finger = 2
    check("identify after import", fp.identify() == (5, 180))

    # Different packet size (some modules are set to 32 or 256)
    for code in (0, 3):
        s2 = FakeSensor(packet_size_code=code)
        fp2 = AS608(s2, timeout_ms=200)
        fp2.begin()
        fp2.load_template_to_slot(template_for(4), 0)
        fp2.load(0, 2)
        check("packet size {} round trip".format(fp2.packet_size), fp2.get_template(2) == template_for(4))

    check("delete", fp.delete(5) == 0 and fp.template_count() == 0)
    check("set_security_level", fp.set_security_level(4) == 0 and fp.read_parameters()["security_level"] == 4)

    # Error handling
    s.corrupt_next = True
    try:
        fp.template_count()
        check("bad checksum detected", False)
    except FingerprintError as e:
        check("bad checksum detected", e.code == as608.ERR_CHECKSUM)
    try:
        AS608(NoReply(), timeout_ms=100).begin()
        check("timeout detected", False)
    except FingerprintError as e:
        check("timeout detected", e.code == as608.ERR_TIMEOUT)

    print("\n{} failure(s)".format(check.failed))
    sys.exit(1 if check.failed else 0)


if __name__ == "__main__":
    main()
