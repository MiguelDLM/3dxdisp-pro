#!/usr/bin/env python3
# This file is part of spacepilot-pro-lcd. License: GPL-3.0 (see LICENSE).
"""Current weather for the Clock & Weather applet, from Open-Meteo
(https://open-meteo.com, no account or key needed; data CC BY 4.0).

Nothing is requested until a location is set. Open-Meteo then receives the
place name once, and after that only coordinates rounded to one decimal
(about 10 km).
"""

import json
import sys
import threading
import time
import urllib.parse
import urllib.request

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search?"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast?"
UPDATE_SECONDS = 20 * 60
RETRY_SECONDS = 3 * 60
STALE_SECONDS = 3 * 3600        # older readings are not worth showing


class PlaceNotFound(Exception):
    pass


def _get(url, params):
    request = urllib.request.Request(url + urllib.parse.urlencode(params),
                                     headers={"User-Agent": "3dxdisp-pro"})
    with urllib.request.urlopen(request, timeout=15) as reply:
        return json.loads(reply.read(1 << 20))


def find_place(name):
    """(place name, latitude, longitude) of the best match for `name`."""
    found = _get(GEOCODE_URL, {"count": 1, "language": "en", "name": name})
    if not found.get("results"):
        raise PlaceNotFound(name)
    best = found["results"][0]
    return (str(best["name"]), f"{float(best['latitude']):.1f}",
            f"{float(best['longitude']):.1f}")


def fetch(place):
    """Current readings for a place returned by find_place()."""
    name, latitude, longitude = place
    data = _get(FORECAST_URL, {
        "latitude": latitude, "longitude": longitude,
        "current": "temperature_2m,apparent_temperature,weather_code,"
                   "wind_speed_10m,is_day",
        "daily": "temperature_2m_max,temperature_2m_min",
        "forecast_days": 1, "timezone": "auto", "wind_speed_unit": "ms"})
    now, day = data["current"], data["daily"]
    return {"place": name, "code": int(now["weather_code"]),
            "night": now["is_day"] == 0,
            "temp": float(now["temperature_2m"]),
            "feels": float(now["apparent_temperature"]),
            "wind": float(now["wind_speed_10m"]),
            "high": float(day["temperature_2m_max"][0]),
            "low": float(day["temperature_2m_min"][0]),
            "updated": time.time()}


def describe(code):
    """Short text for a WMO weather code."""
    exact = {0: "Clear", 1: "Mostly clear", 2: "Partly cloudy", 3: "Overcast",
             61: "Light rain", 65: "Heavy rain", 66: "Freezing rain",
             67: "Freezing rain", 71: "Light snow", 75: "Heavy snow"}
    if code in exact:
        return exact[code]
    for last, text in ((48, "Fog"), (57, "Drizzle"), (65, "Rain"),
                       (77, "Snow"), (82, "Showers"), (86, "Snow showers")):
        if code <= last:
            return text
    return "Thunderstorm"


class Weather:
    """Background poller; the applet reads .snapshot() and never blocks."""

    def __init__(self, cfg=None):
        self._location = self._wanted(cfg)
        self._snapshot = {}
        self._changed = threading.Event()
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    @staticmethod
    def _wanted(cfg):
        return str((cfg or {}).get("location") or "").strip()

    def configure(self, cfg):
        wanted = self._wanted(cfg)
        if wanted != self._location:
            self._location = wanted
            self._snapshot = {}
            self._changed.set()

    def snapshot(self):
        """Latest readings and/or "error"; replaced as a whole, so a new
        object means there is something new to draw."""
        return self._snapshot

    def stop(self):
        self._running = False
        self._changed.set()

    def _run(self):
        location, place, due = None, None, 0.0
        while self._running:
            if location != self._location:
                # Let typing in the settings app pause before asking.
                self._changed.clear()
                if self._changed.wait(1.0):
                    continue
                location, place, due = self._location, None, 0.0
            # Wall clock and short waits, so it also updates after suspend.
            if location and time.time() >= due:
                old = self._snapshot
                try:
                    place = place or find_place(location)
                    new, delay = fetch(place), UPDATE_SECONDS
                except PlaceNotFound:
                    new, delay = {"error": "Place not found"}, 3600
                except Exception as err:      # never kill the poll thread
                    print(f"weather: {err}", file=sys.stderr)
                    new = dict(old, error="Weather unavailable")
                    delay = RETRY_SECONDS
                if location != self._location:
                    continue                  # changed meanwhile: discard
                self._snapshot, due = new, time.time() + delay
            self._changed.wait(30)
            self._changed.clear()


if __name__ == "__main__":       # quick check: python3 weather.py Paris
    print(json.dumps(fetch(find_place(" ".join(sys.argv[1:]) or "Paris")),
                     indent=2, ensure_ascii=False))
