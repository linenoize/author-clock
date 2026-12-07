"""Book-cover thumbnails, looked up on Open Library.

Covers are downloaded once, ahead of time, on a PC (`python -m authorclock
covers`) and stored as small grey JPEGs in authorclock/covers/. The clock only
ever reads that folder, so a missing cover or a dead network costs nothing: the
quote is simply drawn full width.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image

log = logging.getLogger(__name__)

COVER_DIR = Path(__file__).parent / "covers"
MISSING_FILE = "_missing.json"
SEARCH_URL = "https://openlibrary.org/search.json"
IMAGE_URL = "https://covers.openlibrary.org/b/id/{id}-M.jpg"
USER_AGENT = "author-clock/1.0 (personal literary clock; cover lookup)"
STORED_HEIGHT = 320  # enough for the Pi panel and a laptop screen
PAUSE = 1.0  # seconds between requests; Open Library asks for gentle use


def _key(title: str, author: str) -> str:
    return hashlib.sha1(f"{title}|{author}".lower().encode("utf-8")).hexdigest()[:16]


def cover_path(title: str, author: str, folder: Path = COVER_DIR) -> Path:
    return folder / f"{_key(title, author)}.jpg"


def load_cover(title: str, author: str, folder: Path = COVER_DIR) -> Image.Image | None:
    """The stored cover for a book, or None."""
    if not title:
        return None
    path = cover_path(title, author, folder)
    try:
        with Image.open(path) as image:
            image.load()
            return image
    except (OSError, ValueError):  # not downloaded, or a damaged file
        return None


# --- downloading (PC side) ---

def _words(text: str) -> set[str]:
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return set(re.findall(r"[a-z]{2,}", folded))


def _author_matches(author: str, candidates: list[str]) -> bool:
    """Loose check that a search hit is by the same person (shared surname-ish word)."""
    wanted = _words(author) - {"and", "the", "von", "van", "de", "jr", "sr"}
    if not wanted:
        return True
    return any(wanted & _words(candidate) for candidate in candidates)


def _get(url: str, params: dict | None = None) -> bytes:
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            if error.code not in (429, 500, 502, 503, 504) or attempt == 3:
                raise
        except (urllib.error.URLError, TimeoutError):
            if attempt == 3:
                raise
        time.sleep(5 * (attempt + 1))
    raise AssertionError("unreachable")


def find_cover_id(title: str, author: str) -> int | None:
    """Search Open Library, strictest query first."""
    short_title = re.split(r"[:(]", title)[0].strip()
    queries = [{"title": title, "author": author}]
    if short_title and short_title != title:
        queries.append({"title": short_title, "author": author})
    queries.append({"q": f"{short_title or title} {author}"})
    for query in queries:
        query.update({"fields": "cover_i,author_name,title", "limit": 5})
        docs = json.loads(_get(SEARCH_URL, query)).get("docs", [])
        for doc in docs:
            if doc.get("cover_i") and _author_matches(author, doc.get("author_name") or []):
                return doc["cover_i"]
        time.sleep(PAUSE)
    return None


def _store(raw: bytes, path: Path) -> bool:
    image = Image.open(io.BytesIO(raw))
    if image.width < 60 or image.height < 90:  # Open Library's "no cover" placeholder
        return False
    width = max(1, round(image.width * STORED_HEIGHT / image.height))
    image = image.convert("L").resize((width, STORED_HEIGHT), Image.LANCZOS)
    image.save(path, "JPEG", quality=80)
    return True


def download_all(books: list[tuple[str, str]], folder: Path = COVER_DIR, limit: int | None = None,
                 retry_missing: bool = False) -> dict:
    """Fetch a cover for every (title, author) not already stored. Safe to re-run."""
    folder.mkdir(parents=True, exist_ok=True)
    missing_path = folder / MISSING_FILE
    missing: set[str] = set()
    if missing_path.exists() and not retry_missing:
        missing = set(json.loads(missing_path.read_text(encoding="utf-8")))
    stats = {"already": 0, "found": 0, "missing": 0, "errors": 0}
    todo = []
    for title, author in books:
        if cover_path(title, author, folder).exists():
            stats["already"] += 1
        elif _key(title, author) in missing:
            stats["missing"] += 1
        else:
            todo.append((title, author))
    if limit is not None:
        todo = todo[:limit]
    for number, (title, author) in enumerate(todo, 1):
        try:
            cover_id = find_cover_id(title, author)
            stored = bool(cover_id) and _store(
                _get(IMAGE_URL.format(id=cover_id)), cover_path(title, author, folder))
        except Exception as error:  # keep going; a re-run will try this book again
            stats["errors"] += 1
            log.warning("%s — %s: %s", title, author, error)
            time.sleep(PAUSE)
            continue
        if stored:
            stats["found"] += 1
        else:
            stats["missing"] += 1
            missing.add(_key(title, author))
        if number % 25 == 0 or number == len(todo):
            missing_path.write_text(json.dumps(sorted(missing)), encoding="utf-8")
            log.info("%d/%d  %s", number, len(todo), stats)
        time.sleep(PAUSE)
    return stats
