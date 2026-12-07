from skill_api import skill, hw


@skill(examples=['pause for 3 seconds then show a check -> wait seconds=3 ; show_symbol name=check'])
def wait(seconds: float):
    """Pause for N seconds."""
    hw.sleep(seconds)
