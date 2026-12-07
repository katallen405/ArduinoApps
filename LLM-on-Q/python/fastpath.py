"""Commands that never need the LLM. Instant, and `stop` must not depend on a language model."""
import re

_STOP = re.compile(r"\b(stop|halt|freeze|abort|emergency|e-stop)\b", re.I)
_TYPE = re.compile(
    r"^\s*(?:type|write|print|spell)\s+(.+?)"
    r"(?:\s+(?:on|onto|in|to)\s+(?:the\s+)?(?:led\s+)?(?:matrix|display|screen))?\s*[.!]?\s*$", re.I)


_SCROLL = re.compile(
    r"^\s*scroll\s+(.+?)(?:\s+(?:on|onto|in|across|along)\s+(?:the\s+)?(?:led\s+)?(?:matrix|display|screen))?\s*[.!]?\s*$", re.I)


_IP = re.compile(r"\b(?:ip(?:\s+address)?|network address|board address)\b", re.I)   # "scroll your IP", "what is your IP address"


_TIME = re.compile(r"\b(what('?s| is)? the time|what time is it|current time|time now|tell me the time)\b", re.I)


_WEATHER = re.compile(r"\b(weather|temperature|forecast|how (cold|warm|hot)|degrees outside)\b", re.I)
_PLACE = re.compile(r"\b(?:in|for|at)\s+(?:the\s+)?([A-Za-z][A-Za-z .'-]{1,30}?)\s*[?.!]*\s*$", re.I)
_NEWS = re.compile(r"\b(news|headlines?)\b", re.I)


_THAT = r"(?:that|it|this|the same(?:\s+thing)?|the last(?:\s+one|\s+command|\s+thing)?)(?:\s+(?:sequence|command|one|thing|pattern|again))?"
_AGAIN = r"(?:again|once more|one more time|one more)"
_REPEAT = re.compile(
    rf"^\s*(?:please\s+)?(?:"
    rf"(?:do|show|play|run|try|send|make|say)\s+{_THAT}\s+{_AGAIN}"      # "do that again", "show that sequence again"
    rf"|(?:do|show|play|run|try|send|make)\s+{_AGAIN}"                    # "do it once more" is covered above; "do again"
    rf"|{_AGAIN}"                                                         # "again"
    rf"|repeat(?:\s+{_THAT})?"                                            # "repeat", "repeat that"
    rf"|(?:the\s+)?same(?:\s+thing)?(?:\s+again)?"                        # "same again", "the same thing"
    rf")\s*[.!]?\s*$", re.I)


def is_stop(text):
    return bool(_STOP.search(text))


def is_repeat(text):
    """True for 'do that again', 'repeat', 'again', 'once more' ... (re-run the last plan, no LLM)."""
    return bool(_REPEAT.match(text))


def match(text):
    """-> list of step lines, or None if the LLM is needed."""
    if _IP.search(text):          # before the scroll rule, which would scroll the words "your IP" literally
        return ["show_ip"]
    if _TIME.search(text):
        return ["get_time"]
    if _WEATHER.search(text):
        m = _PLACE.search(text)
        place = m.group(1).strip().replace('"', "") if m and m.group(1).lower() not in ("outside", "now", "today") else "Medford"
        return [f'get_weather place="{place}"']
    if _NEWS.search(text):
        return ["get_news"]
    m = _SCROLL.match(text)
    if m:
        word = m.group(1).strip().strip("\"'")
        if 0 < len(word) <= 60 and "\n" not in word:
            return [f'scroll_text text="{word}"']
    m = _TYPE.match(text)
    if m:
        word = m.group(1).strip().strip("\"'")
        if 0 < len(word) <= 20 and "\n" not in word:
            return [f'show_text text="{word}"']
    return None
