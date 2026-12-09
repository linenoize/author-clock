"""Pack quotes, covers, fonts and settings into android/build/assets for the APK.

Run from the repository root (build-apk.ps1 does this):

    python android/prepare_assets.py

Settings come from config.toml, so the Android clock shows the same quotes and
the same town's weather as the Pi. The town is looked up here, once, so the
device itself only ever asks for the forecast.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from authorclock import weather  # noqa: E402
from authorclock.config import load_config, parse_hhmm  # noqa: E402
from authorclock.covers import COVER_DIR, cover_path  # noqa: E402
from authorclock.dates import DATES_FILE  # noqa: E402
from authorclock.quotes import QuoteBook  # noqa: E402
from authorclock.render import TYPEFACES  # noqa: E402

FONT_DIR = ROOT / "authorclock" / "fonts"


def field(text: str) -> str:
    return text.replace("\t", " ").replace("\n", "\\n")


def main() -> None:
    config = load_config(ROOT / "config.toml")
    assets = Path(__file__).parent / "build" / "assets"
    if assets.exists():
        shutil.rmtree(assets)
    (assets / "covers").mkdir(parents=True)
    (assets / "fonts").mkdir()

    book = QuoteBook(allow_nsfw=config["quotes"]["allow_nsfw"])
    show_covers = config["layout"]["show_covers"]
    rows, covers = [], set()
    for hour in range(24):
        for minute in range(60):
            for quote in book.for_minute(f"{hour:02d}:{minute:02d}"):
                cover = ""
                if show_covers and quote.title:
                    path = cover_path(quote.title, quote.author, COVER_DIR)
                    if path.exists():
                        cover = path.name
                        covers.add(path)
                rows.append("\t".join(field(part) for part in (
                    quote.time, quote.time_text, quote.text, quote.title, quote.author, cover,
                    "1" if quote.nsfw else "0")))
    (assets / "quotes.tsv").write_text("\n".join(rows) + "\n", encoding="utf-8", newline="\n")
    for path in covers:
        shutil.copy(path, assets / "covers" / path.name)
    # Every typeface and the literary dates go in, so they can be switched on the device;
    # config.toml only sets what the app starts with.
    for prefix, _ in TYPEFACES.values():
        for style in ("Regular", "Bold", "Italic"):
            shutil.copy(FONT_DIR / f"{prefix}-{style}.ttf", assets / "fonts")
    shutil.copy(DATES_FILE, assets / "dates.csv")

    def yes(value: bool) -> str:
        return "true" if value else "false"

    night, layout = config["night"], config["layout"]
    start, end = parse_hhmm(night["start"]), parse_hhmm(night["end"])

    settings = {
        "units": config["weather"]["units"],
        "weather_refresh_minutes": config["weather"]["refresh_minutes"],
        # Defaults for the on-device options (long-press the screen to change them).
        "dark": "false",
        "flash": "true",
        "portrait": "false",
        "typeface": layout["typeface"],
        "typefaces": ",".join(TYPEFACES),
        "hanging_quotes": yes(layout["hanging_quotes"]),
        "ornament": yes(layout["ornament"]),
        "drop_cap": yes(layout["drop_cap"]),
        "show_time": yes(layout["show_time"]),
        "clock_24h": yes(layout["clock_24h"]),  # else the Nook's own 12/24-hour setting
        "no_repeats": yes(config["quotes"]["no_repeats"]),
        "literary_dates": yes(config["quotes"]["literary_dates"]),
        # Quiet hours as minutes of the day. With night mode off in config.toml the
        # usual 22:00-07:00 is packed but switched off, so it can be turned on later.
        "night": yes(start is not None),
        "night_start": parse_hhmm("22:00") if start is None else start,
        "night_end": parse_hhmm("07:00") if end is None else end,
        "night_skip_nsfw": yes(night["skip_nsfw"]),
        "night_refresh_minutes": night["refresh_minutes"],
        "night_flash": yes(night["full_refresh"]),
    }
    for name, (prefix, scale) in TYPEFACES.items():
        settings[f"font_{name}"] = prefix
        settings[f"font_scale_{name}"] = scale
    latitude, longitude = config["weather"]["latitude"], config["weather"]["longitude"]
    place = config["weather"]["location"]
    label = place
    if latitude is None and place:
        latitude, longitude, label = weather.geocode(place)
        print(f"weather: {place!r} -> {label} ({latitude}, {longitude})")
    if latitude is not None:
        settings["latitude"], settings["longitude"] = latitude, longitude
        # Shown in the on-device weather dialog (long-press > Weather), where it can be changed.
        settings["place"] = label
    else:
        print("weather: no location set; the clock will show none")
    (assets / "settings.properties").write_text(
        "".join(f"{key}={value}\n" for key, value in settings.items()),
        encoding="utf-8", newline="\n")
    print(f"assets: {len(rows)} quotes, {len(covers)} covers -> {assets}")


if __name__ == "__main__":
    main()
