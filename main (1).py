# main.py  - Wizard Chess demo robot (a2 -> a3 -> a4)
#
# What it does:
#   1. Joins your Wi-Fi and serves a small web page (the IP is printed in Thonny).
#   2. Reads the RFID card under the robot. Each card has its square name
#      ("a2") written in block 4. The first starting-square card the robot
#      reads decides which chess piece it is (a2 = white pawn P1).
#   3. When you press "Go to a3" or "Go to a4" it drives forward at SPEED until
#      one of its readers sees that square's card, then brakes.
#
# There are no encoders yet, so this is open loop: the robot does not track
# its position, it just drives until the target card appears.
#
# The RC522 code below talks to the chip registers directly (the same way as
# your working card-writing script). It does NOT import the mfrc522 library.

import asyncio
import json
import time
import network
from machine import Pin, SPI

import config
import motors
import webpage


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


# ---------------------------------------------------------------------------
# Piece identities for starting squares (the same ids the chess code uses)
# ---------------------------------------------------------------------------
BACK_RANK = ["R1", "N1", "B1", "Q", "K", "B2", "N2", "R2"]
KIND = {"R": "rook", "N": "knight", "B": "bishop", "Q": "queen", "K": "king", "P": "pawn"}


def start_piece(square):
    """Return (label, id) for a starting square like 'a2', or None if it is not one."""
    file_index = "abcdefgh".find(square[0])
    rank = square[1]
    if file_index < 0:
        return None
    if rank == "1":
        pid = BACK_RANK[file_index]
    elif rank == "2":
        pid = "P%d" % (file_index + 1)
    elif rank == "7":
        pid = "p%d" % (file_index + 1)
    elif rank == "8":
        pid = BACK_RANK[file_index].lower()
    else:
        return None
    color = "White" if pid[0].isupper() else "Black"
    return "%s %s" % (color, KIND[pid[0].upper()]), pid


# ---------------------------------------------------------------------------
# Shared state (shown on the web page)
# ---------------------------------------------------------------------------
WAITING = "Waiting for the first card. Put me on a2."

S = {
    "piece": None, "piece_id": None, "start_square": None,
    "square": None, "target": None, "direction": 0, "moving": False,
    "status": WAITING, "tone": "", "log": [],
}
# internal bookkeeping for the control loop
M = {"pending": None, "started": 0, "creep_until": None, "passed": [],
     "release_at": None, "cand": None, "cand_n": 0}
SEEN = {}        # reader name -> (uid, square, time) of the last card it saw
wlan = None


def log(text):
    print(text)
    S["log"].append([time.ticks_ms() // 1000, text])
    if len(S["log"]) > 14:
        S["log"].pop(0)


def set_status(text, tone=""):
    S["status"] = text
    S["tone"] = tone


# ---------------------------------------------------------------------------
# Moving
# ---------------------------------------------------------------------------
def request_move(target):
    """Called by the web page. Returns (ok, message)."""
    if S["moving"]:
        return False, "Already moving. Press Stop first."
    if S["piece"] is None:
        return False, "I do not have a piece yet. Put me on the a2 card first."
    if target not in config.TRACK:
        return False, "I do not know the square %s." % target
    here = S["square"]
    if here is None:
        return False, "I do not know which square I am on. Move me onto a card."
    if target == here:
        return False, "I am already on %s." % target
    direction = 1 if config.TRACK.index(target) > config.TRACK.index(here) else -1
    if direction < 0 and not config.ALLOW_REVERSE:
        return False, "Pawns cannot move backward. Put me back on a2 and press Reset piece."
    M["pending"] = (target, direction)
    return True, "Okay, driving to %s." % target


def begin_move(target, direction):
    S["target"] = target
    S["direction"] = direction
    S["moving"] = True
    M["started"] = time.ticks_ms()
    M["creep_until"] = None
    M["passed"] = []
    set_status("Driving to %s at %d percent speed." % (target, int(config.SPEED * 100)), "moving")
    log("Moving from %s to %s." % (S["square"], target))


def finish_move(arrived):
    motors.brake()
    M["release_at"] = time.ticks_add(time.ticks_ms(), config.BRAKE_MS)
    S["moving"] = False
    target = S["target"]
    S["target"] = None
    if arrived:
        S["square"] = target
        set_status("Arrived at %s." % target, "ready")
        log("Arrived at %s." % target)
    else:
        S["square"] = None
        set_status("Stopped: never saw the %s card within %d s. Move me onto a card."
                   % (target, config.MOVE_TIMEOUT_S), "bad")
        log("Timed out looking for %s." % target)


def emergency_stop(reason="Stopped by you"):
    M["pending"] = None
    if S["moving"]:
        motors.brake()
        M["release_at"] = time.ticks_add(time.ticks_ms(), config.BRAKE_MS)
        S["moving"] = False
        S["target"] = None
        S["square"] = None
        set_status(reason + ". Move me onto a card to re-sync.", "bad")
        log(reason + ".")
    else:
        motors.stop()


def reset_piece():
    emergency_stop("Stopped by reset")
    S.update(piece=None, piece_id=None, start_square=None, square=None, target=None)
    M["cand"], M["cand_n"] = None, 0
    set_status(WAITING)
    log("Piece cleared. Waiting for the first card.")


# ---------------------------------------------------------------------------
# First-card piece assignment
# ---------------------------------------------------------------------------
def try_assign(squares, unknown=None):
    if not squares:
        M["cand"], M["cand_n"] = None, 0
        if unknown:
            msg = "I see a card but cannot read a square name from it (%s). Check the card." % unknown
            if S["status"] != msg:
                log(msg)
            set_status(msg, "bad")
        elif S["tone"] == "bad" and S["status"] != WAITING:
            set_status(WAITING)           # the card that caused an error is gone
        return
    sq = squares[0]
    if sq == M["cand"]:
        M["cand_n"] += 1
    else:
        M["cand"], M["cand_n"] = sq, 1
    if M["cand_n"] < 2:                 # need the same card twice in a row
        return
    found = start_piece(sq)
    if found:
        label, pid = found
        S.update(piece=label, piece_id=pid, start_square=sq, square=sq)
        set_status("Ready on %s. Choose a square." % sq, "ready")
        log("First card read: %s. I am the %s (%s)." % (sq, label.lower(), pid))
    else:
        msg = "This card is %s, which is not a starting square. Put me on a2." % sq
        if S["status"] != msg:
            log(msg)
        set_status(msg, "bad")


# ---------------------------------------------------------------------------
# The control loop: read cards, decide, drive
# ---------------------------------------------------------------------------
def read_cards(rfid):
    """Poll every reader once. Returns (squares seen, UID of a card with no readable name or None)."""
    squares = []
    unknown = None
    for reader in rfid.readers:
        uid, square = rfid.read(reader)
        if uid:
            SEEN[reader.name] = (uid, square, time.ticks_ms())
            if square is None:
                unknown = uid
            elif square not in squares:
                squares.append(square)
    return squares, unknown


async def control_loop(rfid):
    try:
        while True:
            squares, unknown = read_cards(rfid)
            now = time.ticks_ms()

            # let the wheels coast once the brake has been held long enough
            if M["release_at"] is not None and time.ticks_diff(now, M["release_at"]) >= 0:
                motors.stop()
                M["release_at"] = None

            if S["moving"]:
                target = S["target"]
                elapsed = time.ticks_diff(now, M["started"])
                if target in squares and M["creep_until"] is None:
                    M["creep_until"] = time.ticks_add(now, config.CREEP_AFTER_DETECT_MS)
                    log("Saw the %s card." % target)
                for sq in squares:
                    if sq != target and sq != S["square"] and sq not in M["passed"]:
                        M["passed"].append(sq)
                        log("Drove over %s." % sq)
                if M["creep_until"] is not None and time.ticks_diff(now, M["creep_until"]) >= 0:
                    finish_move(True)
                elif elapsed > config.MOVE_TIMEOUT_S * 1000:
                    finish_move(False)
                else:
                    ramp = min(1.0, elapsed / config.RAMP_MS)
                    motors.drive(S["direction"] * config.SPEED * ramp)

            elif M["pending"]:
                target, direction = M["pending"]
                M["pending"] = None
                begin_move(target, direction)

            elif S["piece"] is None:
                try_assign(squares, unknown)

            elif squares and S["square"] != squares[0]:
                S["square"] = squares[0]
                log("Now on %s." % squares[0])
                if S["tone"] == "bad":
                    set_status("Ready on %s. Choose a square." % squares[0], "ready")

            await asyncio.sleep_ms(0)
    except Exception as e:
        motors.stop()
        print("Control loop crashed:", repr(e))
        raise


# ---------------------------------------------------------------------------
# Web server
# ---------------------------------------------------------------------------
def describe(name):
    if name not in SEEN:
        return "no card"
    uid, square, t = SEEN[name]
    if time.ticks_diff(time.ticks_ms(), t) > 2000:
        return "no card"
    return "%s (%s)" % (square, uid) if square else "card %s, name unreadable" % uid


def reader_text(rfid, name):
    for r in rfid.readers:
        if r.name == name:
            return describe(name)
    return "not wired"


def get_rssi():
    try:
        return wlan.status("rssi")
    except Exception:
        return None


def recent_log():
    items = S["log"][-10:]
    items.reverse()                       # newest first
    return items


def status_dict(rfid):
    return {
        "piece": S["piece"], "piece_id": S["piece_id"], "start_square": S["start_square"],
        "square": S["square"], "target": S["target"], "moving": S["moving"],
        "status": S["status"], "tone": S["tone"], "speed": int(config.SPEED * 100),
        "left": reader_text(rfid, "LEFT"), "right": reader_text(rfid, "RIGHT"),
        "rssi": get_rssi(), "uptime": time.ticks_ms() // 1000, "track": config.TRACK,
        "log": recent_log(),
    }


def query_value(query, name):
    for pair in query.split("&"):
        key, _, value = pair.partition("=")
        if key == name:
            return value
    return ""


async def read_request(reader):
    request_line = await reader.readline()
    while True:                                       # skip the headers
        line = await reader.readline()
        if not line or line == b"\r\n":
            break
    return request_line


async def handle(reader, writer, rfid):
    try:
        request_line = await asyncio.wait_for(read_request(reader), 5)
        parts = request_line.decode().split()
        target = parts[1] if len(parts) > 1 else "/"
        path, _, query = target.partition("?")

        status_line = b"200 OK"
        ctype = "application/json"
        if path == "/":
            body, ctype = webpage.PAGE, "text/html; charset=utf-8"
        elif path == "/status":
            body = json.dumps(status_dict(rfid))
        elif path == "/go":
            ok, message = request_move(query_value(query, "to"))
            body = json.dumps({"ok": ok, "message": message})
        elif path == "/stop":
            emergency_stop()
            body = json.dumps({"ok": True, "message": "Stopped."})
        elif path == "/reset":
            reset_piece()
            body = json.dumps({"ok": True, "message": "Piece cleared. Put me on a2."})
        else:
            status_line = b"404 Not Found"
            body, ctype = "Not found", "text/plain"

        data = body.encode()
        writer.write(b"HTTP/1.0 " + status_line + b"\r\nContent-Type: " + ctype.encode()
                     + b"\r\nContent-Length: " + str(len(data)).encode()
                     + b"\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n")
        writer.write(data)
        await writer.drain()
    except Exception as e:
        print("Web request error:", repr(e))
    finally:
        writer.close()
        await writer.wait_closed()


# ---------------------------------------------------------------------------
# Wi-Fi
# ---------------------------------------------------------------------------
def connect_wifi():
    global wlan
    if config.WIFI_SSID.startswith("YOUR_"):
        raise SystemExit("Set WIFI_SSID and WIFI_PASSWORD in config.py first.")
    led = Pin("LED", Pin.OUT)
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    try:
        wlan.config(pm=network.WLAN.PM_NONE)      # no power saving: faster responses
    except Exception:
        pass
    while not wlan.isconnected():
        print("Connecting to Wi-Fi '%s' ..." % config.WIFI_SSID)
        wlan.connect(config.WIFI_SSID, config.WIFI_PASSWORD)
        for _ in range(40):                       # wait up to 20 seconds
            if wlan.isconnected():
                break
            led.toggle()
            time.sleep_ms(500)
        if not wlan.isconnected():
            print("Could not connect. Check the name and password in config.py. Retrying.")
            wlan.disconnect()
    led.on()
    ip = wlan.ifconfig()[0]
    print("=" * 44)
    print("Connected. Open this address in a browser:")
    print("    http://%s/" % ip)
    print("(your phone or laptop must be on the same Wi-Fi)")
    print("=" * 44)
    return ip


async def wifi_watchdog():
    while True:
        await asyncio.sleep(5)
        if not wlan.isconnected():
            print("Wi-Fi dropped. Reconnecting ...")
            try:
                wlan.connect(config.WIFI_SSID, config.WIFI_PASSWORD)
            except Exception as e:
                print("Reconnect failed:", repr(e))


# ---------------------------------------------------------------------------
async def main():
    motors.stop()
    rfid = RFID()
    connect_wifi()

    async def serve(reader, writer):
        await handle(reader, writer, rfid)

    await asyncio.start_server(serve, "0.0.0.0", 80)
    log("Ready. Put me on the a2 card.")
    asyncio.create_task(wifi_watchdog())
    await control_loop(rfid)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    finally:
        motors.stop()
