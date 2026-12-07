"""What a skill file can use: the @skill decorator and the `hw` object.

    from skill_api import skill, hw

    @skill(examples=['flash the light twice -> blink_led times=2'])
    def blink_led(times: int = 3):
        \"\"\"Blink the built-in LED.\"\"\"
        ...

Type hints are required: int, float, str, or Literal["a", "b"] for a fixed set of choices.
All hardware goes through `hw`, which clamps values and lets "stop" interrupt a skill.
"""
import inspect
import threading
import urllib.parse
import urllib.request
import time
import typing
from typing import Literal, get_args, get_origin

REGISTRY = {}
EMPTY = inspect._empty


class Cancelled(Exception):
    """Raised inside a skill (by hw.sleep / hw.check) when the user said stop."""


class Param:
    def __init__(self, name, annotation, default):
        self.name, self.default = name, default
        if get_origin(annotation) is Literal:
            self.kind, self.choices = "choice", [str(c) for c in get_args(annotation)]
        elif annotation in (int, float, str):
            self.kind, self.choices = annotation.__name__, None
        else:
            raise TypeError(f"parameter '{name}': use int, float, str or Literal[...] (got {annotation!r})")

    def describe(self):
        if self.kind == "choice":
            return f"{self.name}=" + "|".join(self.choices)
        return f"{self.name}=" + {"int": "N", "float": "N", "str": '"..."'}[self.kind]

    def coerce(self, raw):
        if self.kind == "str":
            return raw[1:-1].replace('\\"', '"') if raw.startswith('"') else raw
        if self.kind == "int":
            return int(float(raw))
        if self.kind == "float":
            return float(raw)
        if raw not in self.choices:
            raise ValueError(f"{self.name} must be one of {self.choices}, got {raw!r}")
        return raw


class Skill:
    def __init__(self, fn, examples):
        self.fn, self.name = fn, fn.__name__
        self.doc = (inspect.getdoc(fn) or "").strip().split("\n")[0]
        if not self.doc:
            raise ValueError(f"skill '{self.name}' needs a one-line docstring")
        hints = typing.get_type_hints(fn)
        self.params = []
        for p in inspect.signature(fn).parameters.values():
            if p.name not in hints:
                raise TypeError(f"skill '{self.name}': parameter '{p.name}' needs a type hint")
            self.params.append(Param(p.name, hints[p.name], p.default))
        self.examples = list(examples)

    def signature(self):
        return " ".join([self.name] + [p.describe() for p in self.params])


def skill(examples=()):
    def deco(fn):
        REGISTRY[fn.__name__] = Skill(fn, examples)
        return fn
    return deco


# ---------------------------------------------------------------- hardware

# Web access for skills goes through hw.fetch and only to these hosts. To let a skill use another site,
# add its host here on purpose. Text fetched from the web is only ever shown to the user, never fed back
# into the language model's prompt (a web page could otherwise tell the robot what to do).
ALLOWED_HOSTS = {"api.open-meteo.com", "geocoding-api.open-meteo.com", "feeds.npr.org", "feeds.bbci.co.uk"}
MAX_FETCH_BYTES = 300_000

SYMBOLS = {"clear": 0, "check": 1, "cross": 2, "dash": 3, "heart": 4, "smile": 5, "star": 6}


class Hardware:
    """STM32 side (LED matrix, LED) over the Arduino Bridge. Console fallback off the board."""

    def __init__(self):
        self.cancel = threading.Event()
        self.on_note = lambda msg: None      # main.py sets this to publish notes
        self.on_reply = lambda msg: None     # ... and this to show an answer on the web page
        self.bridge, self.app = None, None
        try:
            from arduino.app_utils import App, Bridge
            self.app, self.bridge = App, Bridge
        except Exception as e:
            print(f"[hw] Arduino Bridge unavailable ({e!r}); console mode")

    # -- plumbing
    def _call(self, name, *args):
        if self.bridge:
            try:
                self.bridge.call(name, *args)
            except Exception as e:
                print(f"[hw] Bridge call {name} failed: {e!r}")

    def note(self, msg):
        print(f"[hw] {msg}", flush=True)
        self.on_note(msg)

    # -- safe helpers for skills
    @staticmethod
    def clamp(value, lo, hi):
        return max(lo, min(hi, value))

    def cancelled(self):
        return self.cancel.is_set()

    def check(self):
        if self.cancel.is_set():
            raise Cancelled()

    def sleep(self, seconds):
        """Like time.sleep, but raises Cancelled as soon as the user says stop."""
        end = time.time() + self.clamp(seconds, 0, 60)
        while time.time() < end:
            self.check()
            time.sleep(min(0.05, max(0, end - time.time())))
        self.check()

    # -- what the robot can do
    def text(self, s):
        s = str(s)[:20]
        self.note(f"LED matrix: text {s!r}")
        self._call("show_text", s)

    def scroll(self, text, delay=0.07):
        """Scroll text right-to-left across the 13-column matrix, one pixel column per frame.
        Drawn frame by frame from here (not by the library's blocking scroll) so `stop` can interrupt it."""
        text = str(text)[:120]
        width = len(text) * 6 - 1           # Font_5x7: 5 pixels per character + 1 gap
        self.note(f"LED matrix: scrolling {text!r}")
        try:
            for x in range(13, -width - 1, -1):
                self.check()
                self._call("show_text_at", f"{x}:{text}")
                self.sleep(delay)
        finally:
            self._call("show_symbol", 0)    # clear

    def say(self, reply, matrix=None):
        """Answer the user: full text to the web page / MQTT, and `matrix` (default: reply) scrolled on the LED matrix."""
        self.note(f"reply: {reply}")
        self.on_reply(reply)
        shown = reply if matrix is None else matrix
        if shown:
            self.scroll(shown, delay=0.05)

    def fetch(self, url, timeout=8):
        """GET a web page (allowlisted hosts only, small, with a timeout). Returns the body as text."""
        host = urllib.parse.urlparse(url).hostname
        if host not in ALLOWED_HOSTS:
            raise PermissionError(f"{host} is not in the allowed web hosts")
        self.check()
        req = urllib.request.Request(url, headers={"User-Agent": "unoq-skill"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read(MAX_FETCH_BYTES).decode("utf-8", "replace")

    def symbol(self, name):
        self.note(f"LED matrix: {name}")
        self._call("show_symbol", SYMBOLS.get(name, 0))

    def led(self, on):
        self._call("set_led", 1 if on else 0)

    def stop_all(self):
        """Everything off. Called after every stop and after every cancelled command."""
        self._call("set_led", 0)


hw = Hardware()
