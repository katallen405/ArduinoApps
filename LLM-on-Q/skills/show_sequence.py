from skill_api import skill, hw

# Words people (and a small model) might use, mapped to the symbols the sketch can draw.
_ALIASES = {
    "check": "check", "tick": "check", "checkmark": "check", "yes": "check",
    "cross": "cross", "x": "cross", "no": "cross",
    "dash": "dash", "line": "dash", "minus": "dash",
    "heart": "heart", "love": "heart",
    "smile": "smile", "smiley": "smile", "happy": "smile", "face": "smile",
    "star": "star", "stars": "star", "sparkle": "star",
    "clear": "clear", "blank": "clear", "off": "clear",
}
MAX_SYMBOLS = 8


@skill(examples=[
    'show a heart, a smile, then a check mark -> show_sequence symbols="heart smile check" seconds=1 times=1',
    'flash a cross and a dash back and forth 3 times -> show_sequence symbols="cross dash" seconds=0.5 times=3',
    'play heart blank heart blank quickly -> show_sequence symbols="heart clear heart clear" seconds=0.3 times=1',
])
def show_sequence(symbols: str, seconds: float = 1.0, times: int = 1):
    """Show several LED matrix symbols one after another."""
    names = []
    for word in symbols.lower().replace(",", " ").split():
        name = _ALIASES.get(word.strip(".!?"))
        if name:
            names.append(name)
    names = names[:MAX_SYMBOLS]
    if not names:
        hw.say("I don't know those symbols. Try heart, smile, star, check, cross, dash or clear.", matrix="?")
        return
    pause = hw.clamp(seconds, 0.1, 5)
    try:
        for _ in range(int(hw.clamp(times, 1, 10))):
            for name in names:
                hw.symbol(name)
                hw.sleep(pause)
    finally:
        hw.symbol("clear")
