from skill_api import skill, hw


@skill(examples=['print Go on the matrix -> show_text text="Go"'])
def show_text(text: str):
    """Show short text on the LED matrix."""
    hw.text(text)


@skill(examples=['scroll Hello World across the display -> scroll_text text="Hello World"'])
def scroll_text(text: str):
    """Scroll longer text across the LED matrix."""
    hw.scroll(text)
