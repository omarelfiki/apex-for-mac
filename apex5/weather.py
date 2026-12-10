"""Current weather from Open-Meteo (free, no account or API key).

Only the city name you set (for the one-off place lookup) and its
coordinates are sent to open-meteo.com.
"""
import json
import logging
import threading
import time
import urllib.parse
import urllib.request

log = logging.getLogger("apex5.weather")

GEOCODE = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST = "https://api.open-meteo.com/v1/forecast"
UA = {"User-Agent": "apex5-oled/0.1"}

# WMO weather codes -> (short label, icon name)
CODES = {
    0: ("Clear", "clear"), 1: ("Mostly clear", "clear"), 2: ("Partly cloudy", "partly"),
    3: ("Cloudy", "cloud"), 45: ("Fog", "fog"), 48: ("Fog", "fog"),
    51: ("Drizzle", "rain"), 53: ("Drizzle", "rain"), 55: ("Drizzle", "rain"),
    56: ("Icy drizzle", "rain"), 57: ("Icy drizzle", "rain"),
    61: ("Light rain", "rain"), 63: ("Rain", "rain"), 65: ("Heavy rain", "rain"),
    66: ("Icy rain", "rain"), 67: ("Icy rain", "rain"),
    71: ("Light snow", "snow"), 73: ("Snow", "snow"), 75: ("Heavy snow", "snow"), 77: ("Snow", "snow"),
    80: ("Showers", "rain"), 81: ("Showers", "rain"), 82: ("Heavy showers", "rain"),
    85: ("Snow showers", "snow"), 86: ("Snow showers", "snow"),
    95: ("Thunderstorm", "storm"), 96: ("Thunderstorm", "storm"), 99: ("Thunderstorm", "storm"),
}


def _get_json(url, params):
    with urllib.request.urlopen(urllib.request.Request(f"{url}?{urllib.parse.urlencode(params)}", headers=UA),
                                timeout=10) as r:
        return json.load(r)


def geocode(city):
    """'Berlin' -> {'name', 'country', 'latitude', 'longitude'} or None."""
    res = _get_json(GEOCODE, {"name": city, "count": 1, "language": "en", "format": "json"})
    hits = res.get("results") or []
    if not hits:
        return None
    h = hits[0]
    return {"name": h["name"], "country": h.get("country_code", ""),
            "latitude": h["latitude"], "longitude": h["longitude"]}


def fetch(place):
    res = _get_json(FORECAST, {
        "latitude": place["latitude"], "longitude": place["longitude"],
        "current": "temperature_2m,apparent_temperature,weather_code,is_day",
        "daily": "temperature_2m_max,temperature_2m_min",
        "forecast_days": 1, "timezone": "auto",
    })
    cur, daily = res["current"], res["daily"]
    label, icon = CODES.get(cur["weather_code"], ("", "cloud"))
    if icon == "clear" and not cur.get("is_day", 1):
        icon = "moon"
    elif icon == "partly" and not cur.get("is_day", 1):
        icon = "cloud"
    return {
        "place": place["name"], "temp": cur["temperature_2m"], "feels": cur["apparent_temperature"],
        "high": daily["temperature_2m_max"][0], "low": daily["temperature_2m_min"][0],
        "label": label, "icon": icon, "fetched_at": time.time(),
    }


class Weather:
    def __init__(self, get_settings):
        self.get_settings = get_settings  # -> dict with weather_place
        self.current = None
        self.error = None
        self._wake = threading.Event()

    def refresh_soon(self):
        self._wake.set()

    def start_polling(self, every=15 * 60):
        def loop():
            while True:
                s = self.get_settings()
                place = s.get("weather_place")
                if place:
                    try:
                        self.current = fetch(place)
                        self.error = None
                    except Exception as e:  # offline, timeouts: keep the last reading
                        self.error = str(e)
                        log.info("weather fetch failed: %s", e)
                else:
                    self.current = None
                self._wake.wait(every)
                self._wake.clear()
        threading.Thread(target=loop, daemon=True).start()
