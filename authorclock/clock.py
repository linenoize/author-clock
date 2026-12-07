"""The main loop: once a minute, pick a quote for that minute and show it."""

from __future__ import annotations

import logging
import shutil
import subprocess
import threading
import time
from datetime import datetime, timedelta

from .covers import load_cover
from .quotes import QuoteBook
from .render import render_message, render_quote

log = logging.getLogger(__name__)


def time_is_synced() -> bool:
    """True once NTP has set the clock (or if we can't tell)."""
    if not shutil.which("timedatectl"):
        return True
    try:
        result = subprocess.run(
            ["timedatectl", "show", "--property=NTPSynchronized", "--value"],
            capture_output=True, text=True, timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return True
    return result.returncode != 0 or result.stdout.strip() != "no"


def _floor_minute(moment: datetime) -> datetime:
    return moment.replace(second=0, microsecond=0)


class Clock:
    def __init__(self, config: dict, display, quotes: QuoteBook, weather=None):
        self.config = config
        self.weather = weather
        self.display = display
        self.quotes = quotes
        self.stop = threading.Event()

    def _render(self, minute: datetime):
        quote = self.quotes.pick(minute.strftime("%H:%M"))
        log.debug("%s  %s — %s", quote.time, quote.title, quote.author)
        footer = self.weather.summary() if self.weather else None
        layout = self.config["layout"]
        cover = load_cover(quote.title, quote.author) if layout["show_covers"] else None
        return render_quote(quote, self.display.size, layout, footer, cover)

    def _is_full_refresh(self, minute: datetime) -> bool:
        every = self.config["display"]["full_refresh_minutes"]
        return bool(every) and (minute.hour * 60 + minute.minute) % every == 0

    def wait_for_time_sync(self) -> None:
        limit = self.config["time"]["wait_for_sync_seconds"]
        if limit <= 0 or time_is_synced():
            return
        log.info("clock not yet synchronised; waiting up to %ss", limit)
        self.display.show(
            render_message(
                "Waiting for the network to set the clock…",
                self.display.size, self.config["layout"],
            ),
            full=True,
        )
        deadline = time.monotonic() + limit
        while not self.stop.wait(5):
            if time_is_synced():
                log.info("clock synchronised")
                return
            if time.monotonic() >= deadline:
                log.warning("no time sync after %ss; showing the unsynchronised time", limit)
                return

    def run(self) -> None:
        if self.weather:
            self.weather.start()
        self.wait_for_time_sync()
        lead = timedelta(seconds=self.config["display"]["lead_seconds"])
        # Show something right away: the current minute, or the next one if it
        # is only moments off.
        target = _floor_minute(datetime.now() + lead)
        first = True
        while not self.stop.is_set():
            image = self._render(target)
            delay = (target - lead - datetime.now()).total_seconds()
            if delay > 0 and self.stop.wait(delay):
                break
            # If the wall clock jumped while we slept (NTP sync, DST, manual
            # change), the frame we prepared is for the wrong minute.
            if abs((datetime.now() - (target - lead)).total_seconds()) > 90:
                target = _floor_minute(datetime.now())
                image = self._render(target)
            self.display.show(image, full=first or self._is_full_refresh(target))
            first = False
            target = _floor_minute(datetime.now() + lead) + timedelta(minutes=1)

    def shutdown(self) -> None:
        if self.weather:
            self.weather.stop()
        if self.config["display"]["clear_on_exit"]:
            log.info("clearing display")
            self.display.clear()
