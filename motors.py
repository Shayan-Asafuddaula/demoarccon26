# motors.py
# Drives the three wheels through the two TB6612FNG drivers.
#
# Kiwi drive with one wheel at the front and two at the back: driving straight
# "forward" keeps the front wheel idle and spins the two back wheels in
# opposite directions. The mix lives in config.FORWARD_MIX.

from machine import Pin, PWM
import config


class _Wheel:
    def __init__(self, pwm_pin, in1_pin, in2_pin, invert):
        self.pwm = PWM(Pin(pwm_pin))
        self.pwm.freq(config.PWM_FREQ)
        self.pwm.duty_u16(0)
        self.in1 = Pin(in1_pin, Pin.OUT, value=0)
        self.in2 = Pin(in2_pin, Pin.OUT, value=0)
        self.invert = invert

    def set(self, power):
        """power runs from -1.0 (full backward) to +1.0 (full forward)."""
        if self.invert:
            power = -power
        power = max(-1.0, min(1.0, power))
        self.pwm.duty_u16(int(abs(power) * 65535))
        if power > 0:
            self.in1.value(1)
            self.in2.value(0)
        elif power < 0:
            self.in1.value(0)
            self.in2.value(1)
        else:
            self.in1.value(0)     # both low = coast
            self.in2.value(0)

    def brake(self):
        self.in1.value(1)         # both high = brake
        self.in2.value(1)
        self.pwm.duty_u16(65535)


_wheels = {}
for _n, _pins in config.MOTOR_PINS.items():
    _wheels[_n] = _Wheel(_pins[0], _pins[1], _pins[2], config.INVERT[_n])


def set_wheel(number, power):
    """Run one wheel on its own (used by wheel_test.py)."""
    _wheels[number].set(power)


def drive(power):
    """Drive along the track. +1.0 is full speed toward a4, -1.0 is toward a2."""
    p = power * config.FORWARD_SIGN
    for role, factor in config.FORWARD_MIX.items():
        wheel = config.WHEEL_ROLES[role]
        _wheels[wheel].set(factor * p + config.ROTATION_TRIM * p)


def brake():
    for w in _wheels.values():
        w.brake()


def stop():
    """Let all wheels coast."""
    for w in _wheels.values():
        w.set(0)
