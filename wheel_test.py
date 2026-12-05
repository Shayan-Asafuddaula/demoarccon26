# wheel_test.py  (setup tool, run this from Thonny)
#
# Checks that each wheel spins the right way and that "forward" really is
# forward. Put the robot on the floor with clear space around it, front toward
# a4, and keep a hand near the battery switch. Everything runs at 30 percent.
#
# What you should see:
#   Steps 1-3  Each wheel on its own makes the robot swing COUNTER-CLOCKWISE
#              (viewed from above). Note which wheel is at the front.
#   Step 4     All three wheels together spin the robot COUNTER-CLOCKWISE in place.
#   Step 5     The robot drives straight FORWARD (toward a4).
#
# Fixes:
#   One wheel swings clockwise      -> flip that wheel in INVERT (config.py)
#   Step 4 fine, step 5 goes back   -> set FORWARD_SIGN = -1
#   Step 5 goes sideways or spins   -> WHEEL_ROLES is wrong: swap the wheel numbers
#                                      so "front" is the wheel physically at the front
#   Step 5 curves slowly            -> try ROTATION_TRIM = 0.03 (or -0.03)

import time
import config
import motors

TEST_POWER = 0.30


def step(title, action, seconds=1.5):
    print(title)
    time.sleep(1)
    action()
    time.sleep(seconds)
    motors.stop()
    time.sleep(1.5)


try:
    for n in (1, 2, 3):
        step("Step %d: wheel %d alone, +30%%" % (n, n),
             lambda n=n: motors.set_wheel(n, TEST_POWER))

    def all_three():
        for n in (1, 2, 3):
            motors.set_wheel(n, TEST_POWER)

    step("Step 4: all three wheels together, +30%", all_three)
    step("Step 5: drive FORWARD at 30%", lambda: motors.drive(TEST_POWER), seconds=2)
    print("Done.")
finally:
    motors.stop()
