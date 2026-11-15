# clock.py - date/time helpers.
# All times are "local seconds since 1970-01-01", computed from the RTC's
# date fields. This avoids differences between MicroPython ports (some count
# from 2000) and makes the same code run on a PC for testing.

import time


def epoch(y, mo, d, h=0, mi=0, s=0):
    """Date/time fields -> seconds since 1970-01-01 (no time zone)."""
    y2 = y - (1 if mo <= 2 else 0)
    era = y2 // 400
    yoe = y2 - era * 400
    doy = (153 * (mo - 3 if mo > 2 else mo + 9) + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    days = era * 146097 + doe - 719468
    return days * 86400 + h * 3600 + mi * 60 + s


def parts(e):
    """Seconds since 1970 -> (year, month, day, hour, minute, second)."""
    days, rem = divmod(e, 86400)
    z = days + 719468
    era = z // 146097
    doe = z - era * 146097
    yoe = (doe - doe // 1460 + doe // 36524 - doe // 146096) // 365
    doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
    mp = (5 * doy + 2) // 153
    d = doy - (153 * mp + 2) // 5 + 1
    m = mp + 3 if mp < 10 else mp - 9
    y = yoe + era * 400 + (1 if m <= 2 else 0)
    return y, m, d, rem // 3600, rem % 3600 // 60, rem % 60


def now():
    return epoch(*time.localtime()[:6])


def is_set():
    """The Pico's clock starts at 2021 after power-up until something sets it."""
    return time.localtime()[0] >= 2025


def hm(e):
    p = parts(e)
    return "{:02d}:{:02d}".format(p[3], p[4])


def date_str(e):
    p = parts(e)
    return "{:04d}-{:02d}-{:02d}".format(p[0], p[1], p[2])


def stamp(e):
    p = parts(e)
    return "{:04d}-{:02d}-{:02d} {:02d}:{:02d}:{:02d}".format(*p)


def duration(seconds):
    m = seconds // 60
    return "{}h{:02d}".format(m // 60, m % 60)


def parse(date_text, time_text="00:00"):
    """'2026-11-16', '09:00' -> epoch. Raises ValueError if malformed."""
    try:
        y, mo, d = [int(x) for x in date_text.strip().split("-")]
        h, mi = [int(x) for x in time_text.strip().split(":")]
    except Exception:
        raise ValueError("use YYYY-MM-DD and HH:MM")
    if not (1 <= mo <= 12 and 1 <= d <= 31 and 0 <= h < 24 and 0 <= mi < 60):
        raise ValueError("date or time out of range")
    return epoch(y, mo, d, h, mi)


def set_rtc(e):
    from machine import RTC
    p = parts(e)
    weekday = (e // 86400 + 3) % 7  # 1970-01-01 was a Thursday; Monday = 0
    RTC().datetime((p[0], p[1], p[2], weekday, p[3], p[4], p[5], 0))


def sync_from_internet(networks, utc_offset_hours, timeout_s=15, log=print):
    """Join the first reachable Wi-Fi network and set the clock by NTP.
    Returns True on success. Wi-Fi is switched off again afterwards."""
    import network
    import ntptime
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    try:
        for ssid, password in networks:
            log("Wi-Fi: connecting to", ssid)
            wlan.connect(ssid, password)
            for _ in range(timeout_s * 10):
                if wlan.isconnected():
                    break
                time.sleep_ms(100)
            if not wlan.isconnected():
                log("Wi-Fi: could not join", ssid)
                wlan.disconnect()
                continue
            for _ in range(3):
                try:
                    ntptime.settime()  # sets the RTC to UTC
                    set_rtc(now() + int(utc_offset_hours * 3600))
                    log("Clock set from internet:", stamp(now()))
                    return True
                except Exception as e:
                    log("Time server error:", e)
                    time.sleep(1)
        return False
    finally:
        try:
            wlan.disconnect()
        except Exception:
            pass
        wlan.active(False)
