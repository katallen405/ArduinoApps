import os

from skill_api import skill, hw


@skill(examples=[
    'scroll your IP on the LED grid -> show_ip',
    'what is your IP address -> show_ip',
    'show the board address -> show_ip',
])
def show_ip():
    """Show the board's own IP address: scroll it on the LED matrix and reply with it."""
    ip = os.environ.get("HOST_IP", "").strip()
    if not ip:
        hw.say("I do not know my IP address.", matrix="")
        return
    hw.say(f"My IP address is {ip}", matrix=ip)
