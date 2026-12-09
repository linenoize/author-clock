"""Current weather for the clock's location, from Open-Meteo (free, no API key).

Fetching happens on a background thread so a slow or missing network can never
delay the minute-by-minute redraw; the clock just asks for the latest summary.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass

log = logging.getLogger(__name__)

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
USER_AGENT = "author-clock/1.0"
STALE_AFTER = 2 * 60 * 60  # stop showing a reading older than this (seconds)

# WMO weather interpretation codes, as used by Open-Meteo -> the icon drawn
# for them (see render.draw_icon). "partly" and "clear" become sun or moon.
WMO_ICONS = {
    0: "clear", 1: "partly", 2: "partly", 3: "cloud",
    45: "fog", 48: "fog",
    51: "drizzle", 53: "drizzle", 55: "drizzle", 56: "sleet", 57: "sleet",
    61: "rain", 63: "rain", 65: "rain", 66: "sleet", 67: "sleet",
    71: "snow", 73: "snow", 75: "snow", 77: "snow",
    80: "rain", 81: "rain", 82: "rain", 85: "snow", 86: "snow",
    95: "storm", 96: "storm", 99: "storm",
}


@dataclass(frozen=True)
class Reading:
    """One weather reading: the icon's name (None if the code is unknown) and
    the numbers, e.g. "34° · H 38° L 27°"."""
    icon: str | None
    text: str


def _get_json(url: str, params: dict) -> dict:
    request = urllib.request.Request(
        f"{url}?{urllib.parse.urlencode(params)}", headers={"User-Agent": USER_AGENT}
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.load(response)


def geocode(place: str) -> tuple[float, float, str]:
    """Look a place name up -> (latitude, longitude, display name).

    Open-Meteo matches on the place name alone, so "Portland, Maine" is
    searched as "Portland" and the rest is used to choose among the results.
    """
    name, _, hint = place.partition(",")
    results = _get_json(GEOCODE_URL, {"name": name.strip(), "count": 10}).get("results") or []
    if not results:
        raise LookupError(f"no place found for {place!r}")
    hints = [word.strip().lower() for word in hint.split(",") if word.strip()]

    def score(result: dict) -> int:
        fields = [
            str(result.get(key, "")).lower()
            for key in ("admin1", "admin2", "country", "country_code")
        ]
        return sum(any(h == field or h in field for field in fields) for h in hints)

    best = max(results, key=score)  # max() keeps the first (most relevant) on ties
    label = ", ".join(part for part in (best.get("name"), best.get("admin1")) if part)
    return best["latitude"], best["longitude"], label


def summarise(data: dict) -> Reading:
    """Turn an Open-Meteo forecast response into an icon and one short line."""
    current = data["current"]
    text = f"{round(current['temperature_2m'])}°"
    icon = WMO_ICONS.get(current.get("weather_code"))
    if icon in ("clear", "partly"):
        icon += "-night" if current.get("is_day") == 0 else "-day"
    daily = data.get("daily") or {}
    highs, lows = daily.get("temperature_2m_max"), daily.get("temperature_2m_min")
    if highs and lows and highs[0] is not None and lows[0] is not None:
        text += f" · H {round(highs[0])}° L {round(lows[0])}°"
    return Reading(icon, text)


def fetch(latitude: float, longitude: float, units: str) -> Reading:
    return summarise(_get_json(FORECAST_URL, {
        "latitude": latitude,
        "longitude": longitude,
        "current": "temperature_2m,weather_code,is_day",
        "daily": "temperature_2m_max,temperature_2m_min",
        "temperature_unit": units,
        "timezone": "auto",
        "forecast_days": 1,
    }))


class Weather:
    """Keeps the latest weather summary fresh in the background."""

    def __init__(self, config: dict):
        self.config = config
        self.enabled = bool(config["location"]) or config["latitude"] is not None
        self._summary: Reading | None = None
        self._fetched_at = 0.0
        self._coordinates: tuple[float, float] | None = None
        self._stop = threading.Event()

    def _resolve(self) -> tuple[float, float]:
        if self._coordinates is None:
            if self.config["latitude"] is not None and self.config["longitude"] is not None:
                self._coordinates = (self.config["latitude"], self.config["longitude"])
            else:
                latitude, longitude, label = geocode(self.config["location"])
                log.info("weather location: %s (%.3f, %.3f)", label, latitude, longitude)
                self._coordinates = (latitude, longitude)
        return self._coordinates

    def refresh(self) -> bool:
        try:
            self._summary = fetch(*self._resolve(), self.config["units"])
            self._fetched_at = time.monotonic()
            log.debug("weather: %s", self._summary)
            return True
        except Exception as error:  # network down, bad place name, API change...
            log.warning("weather update failed: %s", error)
            return False

    def _loop(self) -> None:
        interval = max(5, self.config["refresh_minutes"]) * 60
        while not self._stop.is_set():
            # After a failure (typically: Wi-Fi not up yet at boot) retry sooner.
            self._stop.wait(interval if self.refresh() else 60)

    def start(self) -> None:
        if self.enabled:
            threading.Thread(target=self._loop, name="weather", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def summary(self) -> Reading | None:
        """The latest reading, or None if there isn't a recent one."""
        if self._summary and time.monotonic() - self._fetched_at < STALE_AFTER:
            return self._summary
        return None
