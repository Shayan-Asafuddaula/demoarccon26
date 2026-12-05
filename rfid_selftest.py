# rfid_selftest.py  (run this from Thonny BEFORE running main.py)
#
# Checks your RC522 reader(s) and the square names stored on your cards.
# Every check prints PASS or FAIL. Use USB power only: the motors stay off
# unless you switch on the optional noise test (TEST_WITH_MOTORS).
#
# Have your a2, a3 and a4 cards ready. Hold a card flat and parallel to the
# reader, about 1-3 cm above the printed antenna coil (the square loop on the
# board). The script prints a 5 second countdown before each step.
#
# The RC522 code below is an exact copy of the block in main.py, so this test
# exercises the same code the robot will run. It does not use the mfrc522 library.

import time
from machine import Pin, SPI
import config

# ===== RC522 DRIVER BEGIN (direct register access, no mfrc522 library) =====
NAMES = {}      # card UID -> square name, filled in as cards are read


def valid_square(text):
    return len(text) == 2 and text[0] in "abcdefghijkl" and text[1] in "12345678"


class Reader:
    """One RC522 on the shared SPI bus. Every method works on chip registers."""

    def __init__(self, spi, name, cs_pin, rst_pin):
        self.spi = spi
        self.name = name
        self.cs = Pin(cs_pin, Pin.OUT, value=1)
        self.rst = Pin(rst_pin, Pin.OUT, value=1) if rst_pin is not None else None
        self.had_card = False
        self.last_error = None       # plain-English reason for the last failed read

    # --- raw register access (identical to the tested script) -------------
    def wreg(self, reg, val):
        self.cs.value(0)
        self.spi.write(bytearray([(reg << 1) & 0x7E, val]))
        self.cs.value(1)

    def rreg(self, reg):
        tx = bytearray([((reg << 1) & 0x7E) | 0x80, 0x00])
        rx = bytearray(2)
        self.cs.value(0)
        self.spi.write_readinto(tx, rx)
        self.cs.value(1)
        return rx[1]

    # --- setup ------------------------------------------------------------
    def hardware_reset(self):
        if self.rst is not None:
            self.rst.value(0)
            time.sleep_ms(20)
            self.rst.value(1)
            time.sleep_ms(50)

    def init_chip(self):
        self.wreg(0x01, 0x0F)        # SoftReset
        time.sleep_ms(50)
        self.wreg(0x2A, 0x8D)        # timer setup
        self.wreg(0x2B, 0x3E)
        self.wreg(0x2D, 30)
        self.wreg(0x2C, 0)
        self.wreg(0x15, 0x40)        # force 100% ASK modulation (required for MIFARE)
        self.wreg(0x11, 0x3D)        # CRC preset 0x6363
        self.wreg(0x26, config.RX_GAIN)
        self.set_antenna(False)

    def version(self):
        """0x91 or 0x92 is normal. 0x00 or 0xFF means no answer: check the wiring."""
        return self.rreg(0x37)

    def set_antenna(self, on):
        tx = self.rreg(0x14)
        if on:
            if (tx & 0x03) != 0x03:
                self.wreg(0x14, tx | 0x03)
        elif tx & 0x03:
            self.wreg(0x14, tx & 0xFC)

    def antenna_cycle(self):
        self.set_antenna(False)
        time.sleep_ms(3)
        self.set_antenna(True)
        time.sleep_ms(config.FIELD_SETTLE_MS)

    # --- talking to a card ------------------------------------------------
    def calc_crc(self, data):
        self.wreg(0x01, 0x00)
        self.wreg(0x05, 0x04)
        self.wreg(0x0A, 0x80)
        for b in data:
            self.wreg(0x09, b)
        self.wreg(0x01, 0x03)
        for _ in range(500):
            if self.rreg(0x05) & 0x04:
                break
        return [self.rreg(0x22), self.rreg(0x21)]

    def transceive(self, send_data, rx_align=0):
        self.wreg(0x01, 0x00)
        self.wreg(0x02, 0xF7)
        self.wreg(0x04, 0x7F)
        self.wreg(0x0A, 0x80)
        for b in send_data:
            self.wreg(0x09, b)
        self.wreg(0x0D, rx_align)
        self.wreg(0x01, 0x0C)
        self.wreg(0x0D, rx_align | 0x80)

        deadline = time.ticks_add(time.ticks_ms(), 60)
        while time.ticks_diff(deadline, time.ticks_ms()) > 0:
            irq = self.rreg(0x04)
            if irq & 0x30:
                break
            if irq & 0x01:
                return False, [], 0

        self.wreg(0x0D, rx_align)
        if self.rreg(0x06) & 0x1B:
            return False, [], 0

        n = self.rreg(0x0A)
        last_bits = self.rreg(0x0C) & 0x07
        if n == 0:
            return False, [], 0
        valid_bits = ((n - 1) * 8 + last_bits) if last_bits else (n * 8)
        recv = [self.rreg(0x09) for _ in range(n)]
        return True, recv, valid_bits

    def scan_card(self):
        """Wake a card, get its 4-byte UID and select it. Returns the UID bytes or None."""
        self.wreg(0x08, self.rreg(0x08) & ~0x08)           # make sure crypto is off
        ok, _, bits = self.transceive([0x52], 0x07)         # wake-up request
        if not (ok and bits == 16):
            self.last_error = "no card answered (none in range, too far, or a wiring/power problem)"
            return None
        ok, uid5, _ = self.transceive([0x93, 0x20], 0x00)   # anti-collision
        if not (ok and len(uid5) == 5):
            self.last_error = "card woke up but anti-collision failed (card moved, or two cards)"
            return None
        if (uid5[0] ^ uid5[1] ^ uid5[2] ^ uid5[3]) != uid5[4]:
            self.last_error = "UID checksum failed (electrical noise or a bad wire)"
            return None
        sel = [0x93, 0x70] + uid5
        sel += self.calc_crc(sel)
        ok, _, sbits = self.transceive(sel, 0x00)           # select
        if ok and sbits == 24:
            return uid5[:4]
        self.last_error = "card was found but could not be selected"
        return None

    def auth_block(self, block, key, uid4):
        self.wreg(0x01, 0x00)
        self.wreg(0x04, 0x7F)
        self.wreg(0x0A, 0x80)
        for b in ([0x60, block] + key + uid4):
            self.wreg(0x09, b)
        self.wreg(0x01, 0x0E)
        deadline = time.ticks_add(time.ticks_ms(), 60)
        while time.ticks_diff(deadline, time.ticks_ms()) > 0:
            irq = self.rreg(0x04)
            if irq & 0x11:
                break
        return (self.rreg(0x08) & 0x08) != 0

    def read_block(self, block):
        cmd = [0x30, block]
        cmd += self.calc_crc(cmd)
        ok, recv, _ = self.transceive(cmd, 0x00)
        return recv[:16] if (ok and len(recv) == 18) else None

    def halt(self):
        """Put the card to sleep so it answers the next wake-up request."""
        cmd = [0x50, 0x00]
        cmd += self.calc_crc(cmd)
        self.transceive(cmd, 0x00)

    def stop_crypto(self):
        self.wreg(0x08, self.rreg(0x08) & ~0x08)

    def read_name(self, uid4):
        """Read the square name stored in the card's block. Returns e.g. 'a2' or None."""
        if not self.auth_block(config.CARD_BLOCK, config.CARD_KEY, uid4):
            self.last_error = "could not log in to the card's data block (wrong key?)"
            return None
        data = self.read_block(config.CARD_BLOCK)
        if data is None:
            self.last_error = "could not read the card's data block"
            return None
        text = bytes(data).rstrip(b"\x00").decode("utf-8", "ignore")
        if not valid_square(text):
            self.last_error = "the card holds '%s', which is not a square name like a2" % text
            return None
        return text

    def read_tile(self, use_cache=True):
        """Look for a card once.
        Returns (None, None) when there is no card,
        (uid, None) when a card is there but its square name cannot be read,
        (uid, 'a2') when everything worked."""
        uid4 = self.scan_card()
        if uid4 is None and self.had_card:
            self.antenna_cycle()                 # the card we just saw may still be 'awake'
            uid4 = self.scan_card()
        self.had_card = uid4 is not None
        if uid4 is None:
            return None, None
        uid = "".join("%02X" % b for b in uid4)
        square = NAMES.get(uid) if use_cache else None
        if square is None:
            square = self.read_name(uid4)
            if square:
                NAMES[uid] = square
        self.halt()                              # sent before stopping crypto, as usual
        self.stop_crypto()
        return uid, square


class RFID:
    """All readers that are wired. With two readers they take turns (one antenna at a time)."""

    def __init__(self):
        spi = SPI(config.SPI_ID, baudrate=config.SPI_BAUD, polarity=0, phase=0,
                  sck=Pin(config.PIN_SCK), mosi=Pin(config.PIN_MOSI), miso=Pin(config.PIN_MISO))
        self.readers = []
        for name in ("LEFT", "RIGHT"):
            pins = config.READERS.get(name)
            if pins and pins.get("cs") is not None:
                self.readers.append(Reader(spi, name, pins["cs"], pins.get("rst")))
        if not self.readers:
            raise RuntimeError("No RFID reader is configured. Set READERS in config.py.")
        for r in self.readers:                   # every chip select is high before any traffic
            r.hardware_reset()
        for r in self.readers:
            r.init_chip()
            v = r.version()
            print("RFID %s reader version: 0x%02X" % (r.name, v))
            if v in (0x00, 0xFF):
                print("  WARNING: the %s reader is not answering. Check its wiring." % r.name)
        self.multi = len(self.readers) > 1
        if not self.multi:
            self.readers[0].set_antenna(True)    # one reader: leave its antenna on

    def read(self, reader, use_cache=True):
        if not self.multi:
            return reader.read_tile(use_cache)
        reader.set_antenna(True)
        time.sleep_ms(config.FIELD_SETTLE_MS)
        try:
            return reader.read_tile(use_cache)
        finally:
            reader.set_antenna(False)
# ===== RC522 DRIVER END =====

COUNTDOWN_S = 5
HOLD_S = 3
TEST_WITH_MOTORS = False     # True = also run the motor noise test (wheels in the air!)


def countdown(message):
    print("\n>>> " + message)
    for n in range(COUNTDOWN_S, 0, -1):
        print("    starting in %d ..." % n)
        time.sleep(1)


def verdict(ok, text):
    print(("  PASS  " if ok else "  FAIL  ") + text)
    return ok


def measure(rfid, reader, seconds):
    """Read as fast as possible for `seconds`, doing the FULL read every time
    (wake, select, log in, read the stored square name)."""
    attempts = uid_hits = name_hits = 0
    uids, names, reasons = {}, {}, {}
    total_us = 0
    end = time.ticks_add(time.ticks_ms(), int(seconds * 1000))
    while time.ticks_diff(end, time.ticks_ms()) > 0:
        t0 = time.ticks_us()
        uid, square = rfid.read(reader, use_cache=False)
        total_us += time.ticks_diff(time.ticks_us(), t0)
        attempts += 1
        if uid:
            uid_hits += 1
            uids[uid] = uids.get(uid, 0) + 1
        if square:
            name_hits += 1
            names[square] = names.get(square, 0) + 1
        elif reader.last_error:
            reasons[reader.last_error] = reasons.get(reader.last_error, 0) + 1
    return attempts, uid_hits, name_hits, uids, names, reasons, total_us / attempts / 1000


def test_version(reader):
    v = reader.version()
    print("  %s reader chip version: 0x%02X" % (reader.name, v))
    return verdict(v not in (0x00, 0xFF), "%s reader answers over SPI" % reader.name)


def test_empty(rfid, reader):
    attempts, uid_hits, _, _, _, _, ms = measure(rfid, reader, 1.5)
    return verdict(uid_hits == 0, "%s reader sees nothing with no card (%d reads, %.1f ms each)"
                   % (reader.name, attempts, ms))


def test_hold(rfid, reader):
    attempts, uid_hits, name_hits, uids, names, reasons, ms = measure(rfid, reader, HOLD_S)
    print("  %s reader: card found in %d of %d reads, square name read in %d (%.1f ms per full read)"
          % (reader.name, uid_hits, attempts, name_hits, ms))
    if uids:
        print("  UID: %s" % ", ".join("%s x%d" % (u, c) for u, c in uids.items()))
    if names:
        print("  Stored square name: %s" % ", ".join("%s x%d" % (n, c) for n, c in names.items()))
    ok = verdict(attempts > 0 and 100.0 * uid_hits / attempts >= 95,
                 "%s reader finds a held card in at least 95%% of reads" % reader.name)
    ok &= verdict(len(uids) == 1, "%s reader always returns the same single UID" % reader.name)
    ok &= verdict(uid_hits > 0 and 100.0 * name_hits / uid_hits >= 90,
                  "%s reader reads the stored square name in at least 90%% of those reads" % reader.name)
    ok &= verdict(len(names) == 1, "%s reader always reads the same single square name" % reader.name)
    if not ok and reasons:
        worst = max(reasons, key=reasons.get)
        print("  Most common reason for failure: %s" % worst)
    return ok


def test_lift(rfid, reader, seconds=9):
    """Lift the card away and put it back a few times: it must be found again each time."""
    seen_before = False
    returns = 0
    end = time.ticks_add(time.ticks_ms(), seconds * 1000)
    while time.ticks_diff(end, time.ticks_ms()) > 0:
        uid, _ = rfid.read(reader)
        present = uid is not None
        if present and not seen_before:
            returns += 1
        seen_before = present
    print("  %s reader: card was found %d time(s)" % (reader.name, returns))
    return verdict(returns >= 3, "%s reader finds the card again after it is lifted (need 3 or more)"
                   % reader.name)


def test_slide(rfid, seconds=8):
    """Slide the card across the readers, like the robot driving over a tile card."""
    first, last, hits = {}, {}, {}
    for r in rfid.readers:
        first[r.name], last[r.name], hits[r.name] = None, None, 0
    t0 = time.ticks_ms()
    end = time.ticks_add(t0, seconds * 1000)
    while time.ticks_diff(end, time.ticks_ms()) > 0:
        for r in rfid.readers:
            uid, _ = rfid.read(r)
            if uid:
                now = time.ticks_diff(time.ticks_ms(), t0)
                hits[r.name] += 1
                if first[r.name] is None:
                    first[r.name] = now
                last[r.name] = now
    ok = True
    for r in rfid.readers:
        if hits[r.name]:
            print("  %s reader saw the card for %d ms (%d reads)"
                  % (r.name, last[r.name] - first[r.name], hits[r.name]))
        ok &= verdict(hits[r.name] > 0, "%s reader saw the card while it was slid across" % r.name)
    return ok


def test_with_motors(rfid):
    import motors
    print("  Motors on at 30%. Wheels must be OFF the ground.")
    ok = True
    try:
        for n in (1, 2, 3):
            motors.set_wheel(n, 0.30)
        for r in rfid.readers:
            attempts, uid_hits, _, uids, _, _, _ = measure(rfid, r, 3)
            pct = 100.0 * uid_hits / attempts
            print("  %s reader with motors running: %.0f%% of reads succeeded" % (r.name, pct))
            ok &= verdict(pct >= 90 and len(uids) <= 1,
                          "%s reader still works while the motors run" % r.name)
    finally:
        motors.stop()
    return ok


def main():
    print("=== RC522 self-test ===")
    rfid = RFID()
    results = []

    print("\nStep 1: are the readers answering?")
    for r in rfid.readers:
        results.append(test_version(r))
    if not all(results):
        print("\nFix the wiring of the reader that failed (SCK, MOSI, MISO, its SDA, its RST, 3.3V, GND),")
        print("then run this again.")
        return

    countdown("Step 2: take ALL cards away from the readers.")
    for r in rfid.readers:
        results.append(test_empty(rfid, r))

    for r in rfid.readers:
        countdown("Step 3 (%s): hold ONE card steady over the %s reader for %d seconds."
                  % (r.name, r.name, HOLD_S))
        results.append(test_hold(rfid, r))

    for r in rfid.readers:
        countdown("Step 4 (%s): over the next 9 seconds, lift the card away and put it back about 4 times over the %s reader."
                  % (r.name, r.name))
        results.append(test_lift(rfid, r))

    countdown("Step 5: slide the card slowly across the reader(s), like the robot driving over a tile card.")
    results.append(test_slide(rfid))

    if TEST_WITH_MOTORS:
        countdown("Step 6: hold a card over each reader while the motors run (wheels in the air!).")
        results.append(test_with_motors(rfid))

    print("\n=== %d of %d checks passed ===" % (sum(1 for r in results if r), len(results)))
    if all(results):
        print("The RC522 code works with your hardware. Repeat with your a3 and a4 cards, then run main.py.")
    else:
        print("Look at the FAIL lines above. Do not run main.py until they pass.")


if __name__ == "__main__":
    main()
