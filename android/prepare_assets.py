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
from authorclock.config import load_config  # noqa: E402
from authorclock.covers import COVER_DIR, cover_path  # noqa: E402
from authorclock.quotes import QuoteBook  # noqa: E402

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
                    quote.time, quote.time_text, quote.text, quote.title, quote.author, cover)))
    (assets / "quotes.tsv").write_text("\n".join(rows) + "\n", encoding="utf-8", newline="\n")
    for path in covers:
        shutil.copy(path, assets / "covers" / path.name)
    for path in FONT_DIR.glob("*.ttf"):
        shutil.copy(path, assets / "fonts" / path.name)

    settings = {
        "units": config["weather"]["units"],
        "weather_refresh_minutes": config["weather"]["refresh_minutes"],
        # Defaults for the on-device options (long-press the screen to change them).
        "dark": "false",
        "flash": "true",
        "portrait": "false",
    }
    latitude, longitude = config["weather"]["latitude"], config["weather"]["longitude"]
    place = config["weather"]["location"]
    if latitude is None and place:
        latitude, longitude, label = weather.geocode(place)
        print(f"weather: {place!r} -> {label} ({latitude}, {longitude})")
    if latitude is not None:
        settings["latitude"], settings["longitude"] = latitude, longitude
    else:
        print("weather: no location set; the clock will show none")
    (assets / "settings.properties").write_text(
        "".join(f"{key}={value}\n" for key, value in settings.items()),
        encoding="ascii", newline="\n")
    print(f"assets: {len(rows)} quotes, {len(covers)} covers -> {assets}")


if __name__ == "__main__":
    main()
