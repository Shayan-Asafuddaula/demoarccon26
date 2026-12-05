# config.py
# Every setting for the a2 -> a3 -> a4 demo lives in this one file.
# Fill in the two lines marked  <-- EDIT  and check the wheel roles.

# ---------------------------------------------------------------------------
# Wi-Fi (phone hotspot works best; use the 2.4 GHz band)
# ---------------------------------------------------------------------------
WIFI_SSID = "YOUR_HOTSPOT_NAME"          # <-- EDIT
WIFI_PASSWORD = "YOUR_HOTSPOT_PASSWORD"  # <-- EDIT

# ---------------------------------------------------------------------------
# RFID readers (RC522, direct register access, no mfrc522 library)
#
# Shared SPI pins, from your tested wiring:
#   GP16 = MISO, GP18 = SCK, GP19 = MOSI
# Each reader has its own chip select (SDA) and reset (RST) pin.
# Use None for a reader that is not wired yet. The robot works with one reader.
# ---------------------------------------------------------------------------
SPI_ID = 0
PIN_SCK = 18
PIN_MOSI = 19
PIN_MISO = 16
SPI_BAUD = 100000        # the speed your working script used. Raise it only after
                         # everything works (try 500000, then 1000000).

READERS = {
    "RIGHT": {"cs": 17, "rst": 20},     # tested: GP17 = SDA, GP20 = RST
    "LEFT":  {"cs": None, "rst": None}, # <-- EDIT when the left reader is wired
}

RX_GAIN = 0x70           # receiver gain, 0x70 = maximum (48 dB)
FIELD_SETTLE_MS = 6      # only used with two readers: wait after switching an
                         # antenna on, before reading

# The square name is stored on each card in this block, as text ("a2").
# These match the card-writing script you already ran.
CARD_BLOCK = 4
CARD_KEY = [0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF]

# Squares in driving order. The robot drives "forward" toward later squares.
TRACK = ["a2", "a3", "a4"]

# ---------------------------------------------------------------------------
# Driving
# ---------------------------------------------------------------------------
SPEED = 0.50                 # 50 percent of full motor power
RAMP_MS = 400                # speed up gradually (avoids a current spike)
BRAKE_MS = 150               # how long to hold the brake after stopping
CREEP_AFTER_DETECT_MS = 0    # keep driving this long after the target card is
                             # first seen, to get closer to the card center
MOVE_TIMEOUT_S = 10          # give up if the target card never shows up
ALLOW_REVERSE = False        # True lets the robot drive backward (a4 -> a3)

# Which wheel number (1, 2, 3 from the breadboard guide) sits where.
# Front = the single wheel at the front. Looking down on the robot with the
# front pointing toward a4, back_left and back_right are the two rear wheels.
# CHECK THIS with wheel_test.py.
WHEEL_ROLES = {"front": 1, "back_left": 2, "back_right": 3}

# How hard each wheel pushes when driving forward (1.0 = the SPEED above).
# The front wheel idles, the two back wheels run in opposite directions.
FORWARD_MIX = {"front": 0.0, "back_left": -1.0, "back_right": 1.0}

FORWARD_SIGN = 1             # set to -1 if the robot drives backward
ROTATION_TRIM = 0.0          # small value (e.g. 0.03 or -0.03) if the robot
                             # slowly turns while driving straight
INVERT = {1: False, 2: False, 3: False}   # flip a wheel that spins the wrong way

# ---------------------------------------------------------------------------
# Motor pins (from the breadboard guide): (PWM, IN1, IN2) per wheel
# ---------------------------------------------------------------------------
MOTOR_PINS = {
    1: (2, 3, 4),      # TB6612 #1, motor A
    2: (5, 6, 7),      # TB6612 #1, motor B
    3: (8, 9, 10),     # TB6612 #2, motor A
}
PWM_FREQ = 20000
