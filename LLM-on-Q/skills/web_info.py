"""Skills that look things up: the time (no network), the weather and the news (free services, no keys).

The answer goes to the user (web page + scrolling on the LED matrix) and nowhere else.
"""
import json
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from html import unescape

from skill_api import skill, hw

HOME = ("Medford", 42.4075, -71.1190)      # default place for the weather
# Words people use for "somewhere in Massachusetts" (the geocoder can't find "MA" itself).
ALIASES = {"ma": "Boston", "mass": "Boston", "massachusetts": "Boston", "here": HOME[0], "tufts": HOME[0]}
WMO = {0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "fog", 51: "light drizzle",
       53: "drizzle", 55: "heavy drizzle", 61: "light rain", 63: "rain", 65: "heavy rain", 71: "light snow",
       73: "snow", 75: "heavy snow", 80: "showers", 81: "showers", 82: "heavy showers", 95: "thunderstorm"}


def _eastern_now():
    """US Eastern time from the board's clock (UTC). Computed by hand so no tz database is needed."""
    utc = datetime.now(timezone.utc)
    def nth_sunday(year, month, n):
        d = datetime(year, month, 1, tzinfo=timezone.utc)
        d += timedelta(days=(6 - d.weekday()) % 7 + 7 * (n - 1))
        return d
    start = nth_sunday(utc.year, 3, 2).replace(hour=7)     # 2:00 EST = 07:00 UTC
    end = nth_sunday(utc.year, 11, 1).replace(hour=6)      # 2:00 EDT = 06:00 UTC
    return utc + timedelta(hours=-4 if start <= utc < end else -5)


@skill(examples=['what time is it -> get_time'])
def get_time():
    """Tell the current time and date (US Eastern)."""
    now = _eastern_now()
    hw.say(now.strftime("%-I:%M %p") + now.strftime("  %a %b %-d"), matrix=now.strftime("%-I:%M %p"))


@skill(examples=["what's the temperature in Boston -> get_weather place=\"Boston\"",
                 "how warm is it outside -> get_weather place=\"Medford\""])
def get_weather(place: str = "Medford"):
    """Tell the current temperature and weather in a place."""
    name = ALIASES.get(place.strip().lower(), place.strip()) or HOME[0]
    if name == HOME[0]:
        lat, lon = HOME[1], HOME[2]
    else:
        q = urllib.parse.urlencode({"name": name, "count": 1})
        found = json.loads(hw.fetch("https://geocoding-api.open-meteo.com/v1/search?" + q)).get("results")
        if not found:
            hw.say(f"I could not find a place called {name}.", matrix="?")
            return
        name, lat, lon = found[0]["name"], found[0]["latitude"], found[0]["longitude"]
    q = urllib.parse.urlencode({"latitude": lat, "longitude": lon, "temperature_unit": "fahrenheit",
                                "current": "temperature_2m,weather_code"})
    cur = json.loads(hw.fetch("https://api.open-meteo.com/v1/forecast?" + q))["current"]
    t, desc = round(cur["temperature_2m"]), WMO.get(cur["weather_code"], "")
    hw.say(f"{name}: {t}°F, {desc}".rstrip(", "), matrix=f"{name} {t}F {desc}".strip())


@skill(examples=['read me the news -> get_news', "what's in the headlines -> get_news"])
def get_news():
    """Read the top news headlines."""
    root = ET.fromstring(hw.fetch("https://feeds.npr.org/1001/rss.xml"))
    titles = [unescape(i.findtext("title", "")).strip() for i in root.iter("item")][:3]
    titles = [t[:100] for t in titles if t]
    if not titles:
        hw.say("I could not read the news right now.", matrix="?")
        return
    # All headlines go to the web page; only the first scrolls on the matrix (a headline takes ~20 s).
    hw.say("\n".join(f"{i}. {t}" for i, t in enumerate(titles, 1)), matrix=titles[0])
