"""Remembers which quotes have been shown, so a minute's quotes take turns.

Each minute of the day has its own "bag": a quote is not shown again at that
minute until every other quote for it has had a turn.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import random
import time
from pathlib import Path

log = logging.getLogger(__name__)

SAVE_EVERY = 600  # seconds; keeps writes to the Pi's SD card rare


def quote_key(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]


class History:
    def __init__(self, path: str | os.PathLike | None = None):
        self.path = Path(path) if path else None
        self._seen: dict[str, list[str]] = {}
        self._dirty = False
        self._saved_at = time.monotonic()
        if self.path:
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    self._seen = {str(minute): [str(key) for key in keys]
                                  for minute, keys in data.items() if isinstance(keys, list)}
            except FileNotFoundError:
                pass
            except (OSError, ValueError) as error:  # damaged file: start again
                log.warning("ignoring unreadable history %s: %s", self.path, error)

    def choose(self, minute: str, keys: list[str], rng: random.Random | None = None) -> str:
        """Pick one of `keys` for `minute`, avoiding those already shown."""
        seen = [key for key in self._seen.get(minute, []) if key in keys]
        fresh = [key for key in keys if key not in seen]
        if not fresh:  # everything has had a turn: start over, but not with the last one
            seen = seen[-1:] if len(keys) > 1 else []
            fresh = [key for key in keys if key not in seen]
        choice = (rng or random).choice(fresh)
        self._seen[minute] = seen + [choice]
        self._dirty = True
        if time.monotonic() - self._saved_at >= SAVE_EVERY:
            self.save()
        return choice

    def save(self) -> None:
        if not self.path or not self._dirty:
            return
        self._saved_at = time.monotonic()
        try:
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps(self._seen, sort_keys=True), encoding="utf-8")
            os.replace(temporary, self.path)
            self._dirty = False
        except OSError as error:  # read-only folder: carry on without remembering
            log.warning("could not save history %s: %s", self.path, error)
