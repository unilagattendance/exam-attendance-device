# sensor_probe.py - find out why the fingerprint sensor does not answer.
# Run it in Thonny (open the file, press Run). It sends the sensor's
# "are you there?" command at every common speed and prints exactly what
# comes back, plus whether anything is driving the sensor TX line.

import time
from machine import UART, Pin

# VerifyPassword command (address FFFFFFFF, password 0)
PING = bytes([0xEF, 0x01, 0xFF, 0xFF, 0xFF, 0xFF, 0x01, 0x00, 0x07,
              0x13, 0x00, 0x00, 0x00, 0x00, 0x00, 0x1B])
BAUDS = (57600, 9600, 19200, 38400, 115200)


def try_one(tx, rx, baud):
    u = UART(1, baudrate=baud, tx=Pin(tx), rx=Pin(rx), timeout=300)
    while u.any():
        u.read()
    u.write(PING)
    time.sleep_ms(400)
    data = u.read() or b""
    u.deinit()
    return data


def main():
    print("Sensor probe. Pico pins: UART1 on GP4/GP5.")
    found = False
    for baud in BAUDS:
        data = try_one(4, 5, baud)
        if not data:
            print("%6d baud: no reply" % baud)
            continue
        print("%6d baud: got %d bytes: %s" % (baud, len(data), " ".join("%02X" % b for b in data)))
        if data[:2] == b"\xEF\x01" and len(data) >= 10:
            code = data[9]
            print("   -> the sensor ANSWERS at %d baud (reply code %d: %s)"
                  % (baud, code, "OK" if code == 0 else "wrong password" if code == 0x13 else "error"))
            found = True
    # Is anything arriving on the RX pin at all?
    rx = Pin(5, Pin.IN, Pin.PULL_DOWN)
    time.sleep_ms(5)
    level = rx.value()
    print("\nGP5 (from sensor TX) idle level with pull-down: %d" % level)
    if not found:
        print("\nRESULT: no answer at any speed.")
        if level == 0:
            print(" - GP5 stays LOW: the sensor's TX is not reaching GP5, or the")
            print("   sensor has no power (its light should flash at power-up).")
            print("   Try swapping the TX and RX wires at the sensor, and check")
            print("   VCC on 3V3(OUT) pin 36 and GND on pin 38.")
        else:
            print(" - GP5 is HIGH (sensor seems powered) but it does not answer:")
            print("   swap the sensor's TX and RX wires, then unplug the USB for")
            print("   10 seconds and run this again.")
    else:
        print("\nRESULT: the sensor works. If it answered at a speed other than")
        print("57600, tell Claude the speed shown above.")


main()
