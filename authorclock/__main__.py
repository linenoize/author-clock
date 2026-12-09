"""Command line entry point: python3 -m authorclock [run|show|clear|preview]."""

from __future__ import annotations

import argparse
import logging
import random
import signal
import sys
from datetime import datetime

from . import __version__
from .clock import Clock, clock_text, footer_for
from .config import load_config
from .covers import download_all, load_cover
from .history import History
from .quotes import QuoteBook
from .render import render_quote
from .weather import Reading, Weather


def _hhmm(value: str) -> str:
    try:
        return datetime.strptime(value, "%H:%M").strftime("%H:%M")
    except ValueError:
        raise argparse.ArgumentTypeError("time must be HH:MM (24-hour)") from None


def _mmdd(value: str) -> str:
    try:
        return datetime.strptime(f"2000-{value}", "%Y-%m-%d").strftime("%m-%d")
    except ValueError:
        raise argparse.ArgumentTypeError("date must be MM-DD") from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="authorclock", description=__doc__)
    parser.add_argument("--config", help="path to config.toml")
    parser.add_argument("-v", "--verbose", action="store_true", help="log every quote shown")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command")

    run = commands.add_parser("run", help="run the clock (default)")
    run.add_argument("--png", metavar="FILE", help="write frames to a PNG instead of the panel")

    show = commands.add_parser("show", help="draw one quote on the panel and exit (hardware test)")
    show.add_argument("--time", type=_hhmm, help="HH:MM to show (default: now)")
    show.add_argument("--refresh", choices=("full", "fast", "partial"), default="full")

    commands.add_parser("clear", help="blank the panel")

    preview = commands.add_parser("preview", help="render a quote to a PNG (no hardware needed)")
    preview.add_argument("--time", type=_hhmm, help="HH:MM to render (default: now)")
    preview.add_argument("--out", default="preview.png")
    preview.add_argument("--seed", type=int, help="make the quote choice repeatable")
    preview.add_argument("--size", default="800x480", help="WIDTHxHEIGHT")
    preview.add_argument("--weather", metavar="TEXT",
                         help='weather text to draw instead of fetching it, e.g. "34° · H 38° L 27°"')
    preview.add_argument("--icon", help="weather icon for --weather: clear-day, clear-night, "
                         "partly-day, partly-night, cloud, fog, drizzle, rain, sleet, snow, storm")
    preview.add_argument("--date", type=_mmdd,
                         help="MM-DD: draw that day's literary date (calendar) instead of the weather")

    covers = commands.add_parser(
        "covers", help="download book covers from Open Library (run on a PC, not the Pi)")
    covers.add_argument("--limit", type=int, help="only try this many books (for a quick test)")
    covers.add_argument("--retry-missing", action="store_true",
                        help="look again for books that had no cover last time")
    covers.add_argument("--upgrade", action="store_true",
                        help="fetch stored covers again at the larger, sharper size")

    commands.add_parser(
        "dates", help="look up the authors' birthdays on Wikidata (run on a PC, not the Pi)")

    args = parser.parse_args(argv)
    command = args.command or "run"
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("PIL").setLevel(logging.INFO)
    config = load_config(args.config)
    quotes = QuoteBook(allow_nsfw=config["quotes"]["allow_nsfw"])
    now = datetime.now().strftime("%H:%M")
    weather = Weather(config["weather"])

    def reading_now() -> Reading | None:
        """Fetch the weather once, for the one-shot commands."""
        return weather.summary() if weather.enabled and weather.refresh() else None

    def cover_for(quote):
        if not config["layout"]["show_covers"]:
            return None
        return load_cover(quote.title, quote.author)

    if command == "covers":
        stats = download_all(QuoteBook(allow_nsfw=True).books(), limit=args.limit,
                             retry_missing=args.retry_missing, upgrade=args.upgrade)
        print(f"covers: {stats}")
        return 0

    if command == "dates":
        from . import dates

        authors = sorted({author for _, author in QuoteBook(allow_nsfw=True).books() if author})
        count = dates.write_birthdays(dates.find_birthdays(authors))
        print(f"dates: {count} birthdays for {len(authors)} authors -> {dates.DATES_FILE}")
        return 0

    if command == "preview":
        size = tuple(int(part) for part in args.size.lower().split("x"))
        rng = random.Random(args.seed) if args.seed is not None else None
        quote = quotes.pick(args.time or now, rng)
        moment = datetime.strptime(quote.time, "%H:%M").replace(year=datetime.now().year)
        if args.date:
            day = datetime.strptime(f"2000-{args.date}", "%Y-%m-%d")
            moment = moment.replace(year=2000, month=day.month, day=day.day, minute=moment.minute | 1)
            footer = footer_for(moment, None, True)
        else:
            moment = datetime.now().replace(hour=moment.hour, minute=moment.minute)
            reading = Reading(args.icon, args.weather) if args.weather else reading_now()
            footer = footer_for(moment.replace(minute=moment.minute & ~1), reading, False)
        render_quote(quote, size, config["layout"], footer, cover_for(quote),
                     clock_text(moment, config["layout"])).save(args.out)
        label = f"{footer.caption} {footer.text}".strip() if footer else "no weather"
        print(f"{quote.time}  {quote.title} — {quote.author}  [{label}]  ->  {args.out}")
        return 0

    from .display import EpaperDisplay, FileDisplay, FramebufferDisplay

    if command == "run" and args.png:
        display = FileDisplay(args.png)
    elif config["display"]["driver"] == "framebuffer":
        display = FramebufferDisplay()
    else:
        display = EpaperDisplay(config["display"])

    if command == "clear":
        display.clear()
        return 0
    if command == "show":
        display.refresh = args.refresh
        quote = quotes.pick(args.time or now)
        moment = datetime.now()
        if args.time:
            moment = moment.replace(hour=int(args.time[:2]), minute=int(args.time[3:]))
        footer = footer_for(moment, reading_now(), config["quotes"]["literary_dates"])
        display.show(render_quote(quote, display.size, config["layout"], footer,
                                  cover_for(quote), clock_text(moment, config["layout"])))
        return 0

    history = History("history.json") if config["quotes"]["no_repeats"] else None
    clock = Clock(config, display, quotes, weather if weather.enabled else None, history)
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: clock.stop.set())
    logging.getLogger(__name__).info("author clock %s: %d quotes loaded", __version__, len(quotes))
    try:
        clock.run()
    finally:
        clock.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
