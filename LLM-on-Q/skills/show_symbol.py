from typing import Literal

from skill_api import skill, hw


@skill(examples=[
    'make a happy face -> show_symbol name=smile',
    'show a star -> show_symbol name=star',
])
def show_symbol(name: Literal["check", "cross", "heart", "smile", "star"]):
    """Show a symbol on the LED matrix."""
    hw.symbol(name)
