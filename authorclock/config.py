"""Configuration: built-in defaults overlaid with an optional TOML file."""

from __future__ import annotations

import copy
import os
import tomllib
from pathlib import Path

DEFAULTS: dict = {
    "display": {
        # Waveshare driver module: epd7in5_V2 (800x480 black/white, the common
        # one), epd7in5_V2_old (V2 panels sold before Sept 2023), epd7in5b_V2
        # (red/black/white), epd7in5_HD (880x528), epd7in5 (V1, 640x384).
        # "framebuffer" draws on a Linux PC's own screen instead (laptop variant).
        "driver": "epd7in5_V2",
        # full: ~4 s, flashes, cleanest. fast: ~1.5 s, one flash.
        # partial: ~0.4 s, no flash, ghosting builds up (experimental).
        "refresh": "fast",
        # In fast/partial mode, do a full refresh whenever the minute of the
        # day is a multiple of this (60 = on the hour). 0 disables.
        "full_refresh_minutes": 60,
        "rotate": 0,  # 0 or 180
        # Start pushing the image this many seconds before the minute turns,
        # to cover SPI transfer + panel refresh time.
        "lead_seconds": 4.0,
        "clear_on_exit": True,
    },
    "quotes": {
        "allow_nsfw": False,
    },
    "layout": {
        "margin": 36,
        "min_font_size": 18,
        "max_font_size": 64,
        "attribution_font_size": 21,
        "cover_height": 240,
        "show_covers": True,  # book-cover thumbnail beside the quote, when one is stored
        # For LCD screens (the laptop variant): smooth greyscale text, and
        # white-on-black. Leave both off for e-paper.
        "antialias": False,
        "dark": False,
    },
    "weather": {
        # Where the clock lives, e.g. "Portland, Maine". Empty = no weather.
        "location": "",
        # Or give coordinates directly (these win over `location`).
        "latitude": None,
        "longitude": None,
        "units": "fahrenheit",  # or "celsius"
        "refresh_minutes": 20,
    },
    "time": {
        # At startup, wait up to this long for NTP before showing a time
        # (a Pi has no battery-backed clock). 0 disables the wait.
        "wait_for_sync_seconds": 180,
    },
}


def find_config_file() -> Path | None:
    candidates = [
        os.environ.get("AUTHORCLOCK_CONFIG"),
        Path.cwd() / "config.toml",
        Path(__file__).resolve().parent.parent / "config.toml",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return Path(candidate)
    return None


def load_config(path: str | os.PathLike | None = None) -> dict:
    """Return defaults merged with the TOML file at `path` (or the first found)."""
    config = copy.deepcopy(DEFAULTS)
    file = Path(path) if path else find_config_file()
    if file is None:
        return config
    with open(file, "rb") as handle:
        user = tomllib.load(handle)
    for section, values in user.items():
        if section not in config or not isinstance(values, dict):
            raise ValueError(f"{file}: unknown section [{section}]")
        for key, value in values.items():
            if key not in config[section]:
                raise ValueError(f"{file}: unknown setting {section}.{key}")
            config[section][key] = value
    if config["display"]["refresh"] not in ("full", "fast", "partial"):
        raise ValueError("display.refresh must be full, fast or partial")
    if config["weather"]["units"] not in ("fahrenheit", "celsius"):
        raise ValueError("weather.units must be fahrenheit or celsius")
    if config["display"]["rotate"] not in (0, 180):
        raise ValueError("display.rotate must be 0 or 180")
    return config
