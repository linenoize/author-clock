"""The quote collection: one or more literary quotes for (almost) every minute."""

from __future__ import annotations

import random
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from .history import quote_key

DATA_FILE = Path(__file__).parent / "data" / "litclock_annotated.csv"

_BREAK = re.compile(r"<br\s*/?>", re.I)
_TAG = re.compile(r"<[^>]+>")
_SPACES = re.compile(r"[ \t ]+")
_TRANSLATE = str.maketrans({"‑": "-", "−": "-"})


@dataclass(frozen=True)
class Quote:
    time: str  # "HH:MM", 24-hour
    time_text: str  # the words in `text` that name the time
    text: str  # may contain "\n" line breaks
    title: str
    author: str
    nsfw: bool = False


def clean(text: str) -> str:
    """Turn the dataset's light HTML into plain text the fonts can draw."""
    text = _TAG.sub("", _BREAK.sub("\n", text)).translate(_TRANSLATE)
    # Some quotes use "mathematical italic" letters for emphasis; fold to ASCII.
    text = "".join(
        unicodedata.normalize("NFKC", ch) if ord(ch) >= 0x1D400 else ch for ch in text
    )
    lines = [_SPACES.sub(" ", line).strip() for line in text.split("\n")]
    return "\n".join(line for line in lines if line)


def spoken_time(hhmm: str) -> str:
    hour, minute = (int(part) for part in hhmm.split(":"))
    if hour < 12:
        period = "in the morning"
    elif hour < 17:
        period = "in the afternoon"
    elif hour < 21:
        period = "in the evening"
    else:
        period = "at night"
    return f"{hour % 12 or 12}:{minute:02d} {period}"


def fallback_quote(hhmm: str) -> Quote:
    """For the few minutes nobody in the collection wrote about."""
    spoken = spoken_time(hhmm)
    return Quote(
        time=hhmm,
        time_text=spoken,
        text=f"It is {spoken}, a minute no author in this collection has written about.",
        title="",
        author="",
    )


class QuoteBook:
    def __init__(self, path: Path = DATA_FILE, allow_nsfw: bool = False):
        self._by_minute: dict[str, list[Quote]] = defaultdict(list)
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                fields = line.rstrip("\n").split("|")
                if len(fields) != 6:
                    continue
                time, time_text, text, title, author, rating = fields
                nsfw = rating.strip().lower() in ("nsfw", "nswf")  # sic: typo in data
                if nsfw and not allow_nsfw:
                    continue
                self._by_minute[time].append(
                    Quote(time, clean(time_text), clean(text), clean(title), clean(author), nsfw)
                )

    def __len__(self) -> int:
        return sum(len(quotes) for quotes in self._by_minute.values())

    def books(self) -> list[tuple[str, str]]:
        """Every distinct (title, author) in the collection."""
        return sorted({(q.title, q.author) for quotes in self._by_minute.values()
                       for q in quotes if q.title})

    def for_minute(self, hhmm: str) -> list[Quote]:
        return list(self._by_minute.get(hhmm, ()))

    def pick(self, hhmm: str, rng: random.Random | None = None, sfw_only: bool = False,
             history=None) -> Quote:
        """A quote for the minute.

        `sfw_only` leaves out NSFW quotes (night mode). `history` (a
        history.History) makes the minute's quotes take turns instead of
        repeating at random.
        """
        quotes = self._by_minute.get(hhmm, [])
        if sfw_only:
            quotes = [quote for quote in quotes if not quote.nsfw]
        if not quotes:
            return fallback_quote(hhmm)
        if history is None:
            return (rng or random).choice(quotes)
        by_key = {quote_key(quote.text): quote for quote in quotes}
        return by_key[history.choose(hhmm, sorted(by_key), rng)]
