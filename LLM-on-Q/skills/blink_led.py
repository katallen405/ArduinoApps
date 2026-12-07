from skill_api import skill, hw


@skill(examples=['flash the light 4 times -> blink_led times=4'])
def blink_led(times: int = 3):
    """Blink the built-in LED N times."""
    for _ in range(int(hw.clamp(times, 1, 20))):
        hw.led(True)
        hw.sleep(0.25)
        hw.led(False)
        hw.sleep(0.25)
