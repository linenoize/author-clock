"""The main loop: once a minute, pick a quote for that minute and show it."""

from __future__ import annotations

import logging
import shutil
import subprocess
import threading
import time
from datetime import datetime, timedelta

from . import dates
from .config import parse_hhmm
from .covers import load_cover
from .quotes import QuoteBook
from .render import Footer, render_message, render_quote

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


def clock_text(moment: datetime, layout: dict) -> str | None:
    """The time in figures for the corner ("9:41", or "21:41"), if it is shown."""
    if not layout["show_time"]:
        return None
    if layout["clock_24h"]:
        return moment.strftime("%H:%M")
    return f"{(moment.hour - 1) % 12 + 1}:{moment.minute:02d}"


def footer_for(minute: datetime, reading, literary_dates: bool) -> Footer | None:
    """The weather, taking turns each minute with any literary date for the day.

    A literary date comes with a calendar showing the day and a caption saying
    why the name is there ("Born on this day in 1882"), so it is not taken for
    the author of the quote.
    """
    lines = dates.lines_for(minute.date()) if literary_dates else []
    if lines and (reading is None or minute.minute % 2 == 1):
        caption, text = dates.describe(lines[(minute.minute // 2) % len(lines)])
        return Footer(text, caption, "calendar", minute.date())
    if reading is None:
        return None
    return Footer(reading.text, icon=reading.icon)


def _floor_minute(moment: datetime) -> datetime:
    return moment.replace(second=0, microsecond=0)


class Clock:
    def __init__(self, config: dict, display, quotes: QuoteBook, weather=None, history=None):
        self.config = config
        self.weather = weather
        self.display = display
        self.quotes = quotes
        self.history = history
        self.stop = threading.Event()
        night = config["night"]
        self._night = (parse_hhmm(night["start"]), parse_hhmm(night["end"]))

    def _is_night(self, moment: datetime) -> bool:
        start, end = self._night
        if start is None or end is None or start == end:
            return False
        minute = moment.hour * 60 + moment.minute
        if start < end:
            return start <= minute < end
        return minute >= start or minute < end  # the quiet hours run past midnight

    def _footer(self, minute: datetime) -> Footer | None:
        """Bottom-left corner: the weather, taking turns with any literary date."""
        return footer_for(minute, self.weather.summary() if self.weather else None,
                          self.config["quotes"]["literary_dates"])

    def _render(self, minute: datetime):
        sfw_only = self._is_night(minute) and self.config["night"]["skip_nsfw"]
        quote = self.quotes.pick(minute.strftime("%H:%M"), sfw_only=sfw_only, history=self.history)
        log.debug("%s  %s — %s", quote.time, quote.title, quote.author)
        layout = self.config["layout"]
        cover = load_cover(quote.title, quote.author) if layout["show_covers"] else None
        return render_quote(quote, self.display.size, layout, self._footer(minute), cover,
                            clock_text(minute, layout))

    def _is_full_refresh(self, minute: datetime) -> bool:
        if self._is_night(minute) and not self.config["night"]["full_refresh"]:
            return False
        every = self.config["display"]["full_refresh_minutes"]
        return bool(every) and (minute.hour * 60 + minute.minute) % every == 0

    def _next_target(self, after: datetime) -> datetime:
        """The next minute to draw: the one after `after`, or at night the next
        multiple of night.refresh_minutes (never running past the end of the night)."""
        target = after + timedelta(minutes=1)
        step = self.config["night"]["refresh_minutes"]
        while step > 1 and self._is_night(target) and (target.hour * 60 + target.minute) % step:
            target += timedelta(minutes=1)
        return target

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
            target = self._next_target(_floor_minute(datetime.now() + lead))

    def shutdown(self) -> None:
        if self.weather:
            self.weather.stop()
        if self.history:
            self.history.save()
        if self.config["display"]["clear_on_exit"]:
            log.info("clearing display")
            self.display.clear()
