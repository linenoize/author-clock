import random
import threading
from datetime import datetime

import pytest
from PIL import ImageChops

from authorclock.clock import Clock
from authorclock.config import DEFAULTS, load_config
from authorclock.quotes import Quote, QuoteBook, clean, fallback_quote, spoken_time
from authorclock.render import _quote_spans, render_quote

LAYOUT = DEFAULTS["layout"]
SIZE = (800, 480)


@pytest.fixture(scope="module")
def book():
    return QuoteBook()


def ink_box(image):
    return ImageChops.invert(image.convert("L")).getbbox()


def test_every_minute_yields_a_quote_for_that_minute(book):
    for hour in range(24):
        for minute in range(60):
            hhmm = f"{hour:02d}:{minute:02d}"
            assert book.pick(hhmm).time == hhmm


def test_nsfw_quotes_are_filtered_by_default(book):
    assert not any(q.nsfw for h in range(24) for q in book.for_minute(f"{h:02d}:00"))
    assert len(QuoteBook(allow_nsfw=True)) > len(book)


def test_time_phrase_is_found_in_every_quote(book):
    for hour in range(24):
        for minute in range(60):
            for quote in book.for_minute(f"{hour:02d}:{minute:02d}"):
                assert any(style == "bold" for _, style in _quote_spans(quote)), quote


def test_clean_handles_breaks_tags_and_fancy_letters():
    assert clean("one<br/>two<br> <br />three") == "one\ntwo\nthree"
    assert clean("a <time/>b  c") == "a b c"
    assert clean("\U0001d629\U0001d626\U0001d62d\U0001d62d\U0001d630") == "hello"


def test_spoken_time():
    assert spoken_time("00:05") == "12:05 in the morning"
    assert spoken_time("13:36") == "1:36 in the afternoon"
    assert spoken_time("18:44") == "6:44 in the evening"
    assert spoken_time("23:59") == "11:59 at night"


def test_sample_of_quotes_renders_inside_the_panel(book):
    rng = random.Random(1)
    minutes = [f"{h:02d}:{m:02d}" for h in range(24) for m in range(60)]
    for hhmm in rng.sample(minutes, 120):
        image = render_quote(book.pick(hhmm, rng), SIZE, LAYOUT)
        assert image.size == SIZE and image.mode == "1"
        left, top, right, bottom = ink_box(image)
        # Glyphs (and hanging quotation marks) may overhang the margin but never reach the edge.
        assert left >= 12 and top >= 20 and right <= SIZE[0] - 20 and bottom <= SIZE[1] - 20


def test_overlong_quote_is_truncated_not_clipped():
    quote = Quote("12:00", "noon", "At noon " + "the words kept coming " * 120, "Title", "Author")
    left, top, right, bottom = ink_box(render_quote(quote, SIZE, LAYOUT))
    assert top >= 20 and bottom <= SIZE[1] - 20 and right <= SIZE[0] - 20


def test_fallback_and_untitled_quotes_render():
    assert ink_box(render_quote(fallback_quote("18:44"), SIZE, LAYOUT)) is not None


def test_config_rejects_unknown_settings(tmp_path):
    good = tmp_path / "good.toml"
    good.write_text('[display]\nrefresh = "partial"\nrotate = 180\n')
    config = load_config(good)
    assert config["display"]["refresh"] == "partial"
    assert config["display"]["driver"] == "epd7in5_V2"  # default kept
    bad = tmp_path / "bad.toml"
    bad.write_text("[display]\nrefesh = 'fast'\n")
    with pytest.raises(ValueError):
        load_config(bad)


class RecordingDisplay:
    size = SIZE

    def __init__(self, clock_holder, frames_wanted):
        self.frames = []
        self.clock_holder = clock_holder
        self.frames_wanted = frames_wanted
        self.cleared = False

    def show(self, image, full=False):
        self.frames.append((datetime.now(), full))
        if len(self.frames) >= self.frames_wanted:
            self.clock_holder[0].stop.set()

    def clear(self):
        self.cleared = True


def test_clock_shows_first_frame_immediately_with_full_refresh(book):
    config = load_config(None)
    config["time"]["wait_for_sync_seconds"] = 0
    holder = []
    display = RecordingDisplay(holder, frames_wanted=1)
    clock = Clock(config, display, book)
    holder.append(clock)
    started = datetime.now()
    worker = threading.Thread(target=clock.run)
    worker.start()
    worker.join(timeout=10)
    assert not worker.is_alive()
    shown_at, full = display.frames[0]
    assert full and (shown_at - started).total_seconds() < 5
    clock.shutdown()
    assert display.cleared


def test_full_refresh_schedule(book):
    config = load_config(None)
    clock = Clock(config, RecordingDisplay([], 1), book)
    assert clock._is_full_refresh(datetime(2026, 1, 1, 9, 0))
    assert not clock._is_full_refresh(datetime(2026, 1, 1, 9, 1))
    config["display"]["full_refresh_minutes"] = 0
    assert not clock._is_full_refresh(datetime(2026, 1, 1, 9, 0))


# --- the display wrapper against the real vendored drivers, with fake hardware ---

@pytest.fixture
def fake_hardware(monkeypatch):
    """Replace Waveshare's epdconfig (SPI + GPIO) with a recorder."""
    import sys
    import types

    hw = types.ModuleType("authorclock.waveshare_epd.epdconfig")
    hw.RST_PIN, hw.DC_PIN, hw.CS_PIN, hw.BUSY_PIN, hw.PWR_PIN = 17, 25, 8, 24, 18
    hw.sent = 0
    hw.events = []

    def write(data):
        hw.sent += len(data)

    hw.digital_write = lambda pin, value: None
    hw.busy_reads = 0

    def digital_read(pin):
        # Drivers disagree on BUSY polarity; alternate so every wait loop ends.
        hw.busy_reads += 1
        return hw.busy_reads % 2

    hw.digital_read = digital_read
    hw.delay_ms = lambda ms: None
    hw.spi_writebyte = write
    hw.spi_writebyte2 = write
    hw.SPI = types.SimpleNamespace(writebytes2=write)  # the V2 driver talks to spidev directly
    hw.module_init = lambda: hw.events.append("init") or 0
    hw.module_exit = lambda: hw.events.append("exit")
    for name in list(sys.modules):
        if name.startswith("authorclock.waveshare_epd"):
            monkeypatch.delitem(sys.modules, name)
    monkeypatch.setitem(sys.modules, "authorclock.waveshare_epd.epdconfig", hw)
    import authorclock.waveshare_epd as package
    monkeypatch.setattr(package, "epdconfig", hw, raising=False)
    return hw


@pytest.mark.parametrize("driver,size", [
    ("epd7in5_V2", (800, 480)),
    ("epd7in5_V2_old", (800, 480)),
    ("epd7in5b_V2", (800, 480)),
    ("epd7in5_HD", (880, 528)),
    ("epd7in5", (640, 384)),
])
@pytest.mark.parametrize("refresh", ["full", "fast", "partial"])
def test_display_wrapper_drives_each_vendored_driver(fake_hardware, book, driver, size, refresh):
    from authorclock.display import EpaperDisplay

    display = EpaperDisplay({"driver": driver, "refresh": refresh, "rotate": 180})
    assert display.size == size
    image = render_quote(book.pick("09:00", random.Random(2)), display.size, LAYOUT)
    display.show(image)
    display.show(image, full=True)
    display.clear()
    # A whole frame went over SPI each time, and the panel was put to sleep after each use.
    assert fake_hardware.sent >= 3 * size[0] * size[1] // 8
    assert fake_hardware.events.count("exit") == 3
    assert fake_hardware.events[-1] == "exit"


# --- weather ---

FORECAST = {
    "current": {"temperature_2m": 33.6, "weather_code": 71},
    "daily": {"temperature_2m_max": [38.2], "temperature_2m_min": [26.9]},
}


def test_weather_summary_is_an_icon_and_numbers():
    from authorclock.weather import Reading, summarise

    assert summarise(FORECAST) == Reading("snow", "34° · H 38° L 27°")
    assert summarise({"current": {"temperature_2m": -2.4, "weather_code": 1234}}) == Reading(None, "-2°")
    night = {"current": {"temperature_2m": 50, "weather_code": 0, "is_day": 0}}
    assert summarise(night).icon == "clear-night"
    assert summarise({"current": {"temperature_2m": 50, "weather_code": 2, "is_day": 1}}).icon == "partly-day"


def test_every_weather_icon_draws_inside_its_box():
    from datetime import date

    from authorclock.render import draw_icon
    from authorclock.weather import WMO_ICONS

    names = {name for name in WMO_ICONS.values() if name not in ("clear", "partly")}
    names |= {"clear-day", "clear-night", "partly-day", "partly-night", "calendar"}
    for name in names:
        icon = draw_icon(name, 32, date(2026, 12, 9))
        assert icon.height == 32 and ImageChops.invert(icon).getbbox(), name


def test_geocode_uses_the_part_after_the_comma_to_pick(monkeypatch):
    from authorclock import weather

    places = {"results": [
        {"name": "Portland", "admin1": "Oregon", "country": "United States",
         "country_code": "US", "latitude": 45.5, "longitude": -122.7},
        {"name": "Portland", "admin1": "Maine", "country": "United States",
         "country_code": "US", "latitude": 43.7, "longitude": -70.3},
    ]}
    asked = {}
    monkeypatch.setattr(weather, "_get_json", lambda url, params: asked.update(params) or places)
    assert weather.geocode("Portland, Maine")[:2] == (43.7, -70.3)
    assert asked["name"] == "Portland"
    assert weather.geocode("Portland")[:2] == (45.5, -122.7)  # first result when no hint


def test_weather_failures_are_swallowed_and_stale_readings_hidden(monkeypatch):
    from authorclock import weather

    service = weather.Weather({"location": "", "latitude": 1.0, "longitude": 2.0,
                               "units": "fahrenheit", "refresh_minutes": 20})
    assert service.enabled and service.summary() is None

    def boom(url, params):
        raise OSError("network unreachable")

    monkeypatch.setattr(weather, "_get_json", boom)
    assert service.refresh() is False and service.summary() is None
    monkeypatch.setattr(weather, "_get_json", lambda url, params: FORECAST)
    assert service.refresh() is True and service.summary().text.startswith("34°")
    service._fetched_at -= weather.STALE_AFTER + 1
    assert service.summary() is None
    assert not weather.Weather({"location": "", "latitude": None, "longitude": None,
                                "units": "fahrenheit", "refresh_minutes": 20}).enabled


def test_footer_and_attribution_do_not_collide(book):
    footer = "34° Light snow · H 38° L 27°"
    rng = random.Random(4)
    minutes = [f"{h:02d}:{m:02d}" for h in range(24) for m in range(60)]
    for hhmm in rng.sample(minutes, 60):
        quote = book.pick(hhmm, rng)
        both = render_quote(quote, SIZE, LAYOUT, footer)
        footer_only = render_quote(Quote("", "", quote.text, "", ""), SIZE, LAYOUT, footer)
        # Bottom-left region (where the footer sits) is identical with and without
        # the attribution, i.e. the attribution never runs into it.
        region = (0, SIZE[1] - 36 - 34, 36 + 300, SIZE[1])
        assert both.crop(region).tobytes() == footer_only.crop(region).tobytes(), quote
        assert ink_box(both)[3] <= SIZE[1] - 20


# --- covers, scaling, framebuffer ---

def test_cover_lookup_is_by_title_and_author_and_tolerates_missing(tmp_path):
    from PIL import Image

    from authorclock.covers import cover_path, load_cover

    assert load_cover("Dune", "Frank Herbert", tmp_path) is None
    Image.new("L", (200, 320), 90).save(cover_path("Dune", "Frank Herbert", tmp_path))
    assert load_cover("dune", "FRANK HERBERT", tmp_path).size == (200, 320)
    assert load_cover("", "", tmp_path) is None
    cover_path("Emma", "Jane Austen", tmp_path).write_bytes(b"not a jpeg")
    assert load_cover("Emma", "Jane Austen", tmp_path) is None


def test_cover_search_prefers_matching_author_and_remembers_misses(tmp_path, monkeypatch):
    import io
    import json

    from PIL import Image

    from authorclock import covers

    monkeypatch.setattr(covers, "PAUSE", 0)
    jpeg = io.BytesIO()
    Image.new("RGB", (800, 1200), (200, 30, 30)).save(jpeg, "JPEG")
    calls = []

    def fake_get(url, params=None):
        calls.append((url, params))
        if "search.json" in url:
            if params.get("title") == "Dune":
                return json.dumps({"docs": [
                    {"cover_i": 1, "author_name": ["Somebody Else"]},
                    {"cover_i": 2, "author_name": ["Frank Herbert"]}]}).encode()
            return b'{"docs": []}'
        assert url.endswith("/2-L.jpg")
        return jpeg.getvalue()

    monkeypatch.setattr(covers, "_get", fake_get)
    books = [("Dune", "Frank Herbert"), ("Unfindable", "Nobody")]
    assert covers.download_all(books, tmp_path) == {"already": 0, "found": 1, "missing": 1, "errors": 0}
    assert covers.load_cover("Dune", "Frank Herbert", tmp_path).height == covers.STORED_HEIGHT
    calls.clear()
    assert covers.download_all(books, tmp_path) == {"already": 1, "found": 0, "missing": 1, "errors": 0}
    assert calls == []  # nothing re-fetched on a second run
    # Already fetched at the large size, so an upgrade has nothing to do either.
    assert covers.download_all(books, tmp_path, upgrade=True)["already"] == 1
    assert calls == []


def test_cover_upgrade_replaces_old_small_covers(tmp_path, monkeypatch):
    import io
    import json

    from PIL import Image

    from authorclock import covers

    monkeypatch.setattr(covers, "PAUSE", 0)
    old = covers.cover_path("Dune", "Frank Herbert", tmp_path)
    Image.new("L", (213, 320), 90).save(old, "JPEG")
    kept = covers.cover_path("Emma", "Jane Austen", tmp_path)
    Image.new("L", (213, 320), 90).save(kept, "JPEG")

    def fake_get(url, params=None):
        if "search.json" in url:
            found = [{"cover_i": 7, "author_name": [params.get("author", "")]}]
            return json.dumps({"docs": found if params.get("title") == "Dune" else []}).encode()
        if url.endswith("-L.jpg"):  # no large picture: fall back to the medium one
            raise covers.urllib.error.HTTPError(url, 404, "Not Found", None, None)
        jpeg = io.BytesIO()
        Image.new("RGB", (300, 450), (10, 10, 10)).save(jpeg, "JPEG")
        return jpeg.getvalue()

    monkeypatch.setattr(covers, "_get", fake_get)
    books = [("Dune", "Frank Herbert"), ("Emma", "Jane Austen")]
    stats = covers.download_all(books, tmp_path, upgrade=True)
    assert stats == {"already": 1, "found": 1, "missing": 0, "errors": 0}
    assert covers.load_cover("Dune", "Frank Herbert", tmp_path).height == 450  # not enlarged
    assert covers.load_cover("Emma", "Jane Austen", tmp_path).height == 320  # old one kept


def test_cover_never_squeezes_text_out_of_the_panel(book):
    from PIL import Image

    wide = Image.new("L", (900, 300), 128)  # box-set style, wider than tall
    tall = Image.new("L", (200, 320), 128)
    longest = max((q for h in range(24) for m in range(60)
                   for q in book.for_minute(f"{h:02d}:{m:02d}")), key=lambda q: len(q.text))
    for cover in (wide, tall):
        image = render_quote(longest, SIZE, LAYOUT, "34° Light snow · H 38° L 27°", cover)
        left, top, right, bottom = ink_box(image)
        assert top >= 20 and bottom <= SIZE[1] - 20 and right <= SIZE[0] - 20


def test_layout_scales_to_a_laptop_screen_in_greyscale_and_dark(book):
    layout = dict(LAYOUT, antialias=True)
    quote = book.pick("09:00", random.Random(2))
    light = render_quote(quote, (1366, 768), layout)
    assert light.mode == "L" and light.size == (1366, 768)
    left, top, right, bottom = ink_box(light)
    assert right - left > 1366 * 0.6  # text grew with the screen rather than staying 800px wide
    assert len(light.getcolors()) > 2  # smooth edges, not just black and white
    dark = render_quote(quote, (1366, 768), dict(layout, dark=True))
    assert dark.getpixel((0, 0)) == 0 and light.getpixel((0, 0)) == 255


@pytest.mark.parametrize("bits,stride,pixel", [
    (32, 64 * 4, b"\x00\x00\xff\x00"),   # red as B,G,R,X
    (32, 64 * 4 + 16, b"\x00\x00\xff\x00"),
    (16, 64 * 2, b"\x00\xf8"),            # red in RGB565, little-endian
])
def test_framebuffer_display_writes_native_pixels(tmp_path, bits, stride, pixel):
    from PIL import Image

    from authorclock.display import FramebufferDisplay

    (tmp_path / "virtual_size").write_text("64,48\n")
    (tmp_path / "bits_per_pixel").write_text(f"{bits}\n")
    (tmp_path / "stride").write_text(f"{stride}\n")
    device = tmp_path / "fb0"
    device.write_bytes(bytes(stride * 48))
    display = FramebufferDisplay(str(device), str(tmp_path))
    assert display.size == (64, 48)
    display.show(Image.new("RGB", (64, 48), (255, 0, 0)))
    data = device.read_bytes()
    assert len(data) == stride * 48
    assert data[:len(pixel)] == pixel
    assert data[stride:stride + len(pixel)] == pixel  # second row starts at the stride
    display.clear()
    assert device.read_bytes() == bytes(stride * 48)


# --- typography, literary dates, night mode, no repeats ---

@pytest.mark.parametrize("typeface", ["baskerville", "garamond", "caslon"])
@pytest.mark.parametrize("drop_cap", [False, True])
def test_every_typeface_keeps_quotes_inside_the_panel(typeface, drop_cap):
    from PIL import Image

    everything = QuoteBook(allow_nsfw=True)
    layout = dict(LAYOUT, typeface=typeface, drop_cap=drop_cap)
    cover = Image.new("L", (200, 300), 90)
    rng = random.Random(7)
    minutes = [f"{h:02d}:{m:02d}" for h in range(24) for m in range(60)]
    for hhmm in rng.sample(minutes, 40):
        quote = everything.pick(hhmm, rng)
        image = render_quote(quote, SIZE, layout, "56° Clear · H 63° L 39°", cover)
        left, top, right, bottom = ink_box(image)
        assert left >= 12 and top >= 20 and right <= SIZE[0] - 20 and bottom <= SIZE[1] - 20


def test_unknown_typeface_is_rejected(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[layout]\ntypeface = "comic sans"\n')
    with pytest.raises(ValueError):
        load_config(path)


def test_opening_quotation_mark_hangs_in_the_margin():
    quote = Quote("07:00", "seven", "“Seven,” she said, and that was all.", "T", "A")
    hung = ink_box(render_quote(quote, SIZE, dict(LAYOUT, hanging_quotes=True)))
    flush = ink_box(render_quote(quote, SIZE, dict(LAYOUT, hanging_quotes=False)))
    assert hung[0] < flush[0]


def test_drop_cap_only_on_quotes_that_suit_it():
    from authorclock.render import _drop_letter

    def letter(text, time_text="noon"):
        quote = Quote("12:00", time_text, text, "T", "A")
        return _drop_letter(quote, _quote_spans(quote))

    assert letter("It was noon when they came.") == "I"
    assert letter("“It was noon,” he said.") is None  # starts with punctuation
    assert letter("Noon struck.", "Noon") is None  # the bold time phrase comes first
    # Too short to wrap around a big initial: drawn exactly as without one.
    short = Quote("12:00", "noon", "At noon.", "T", "A")
    assert (render_quote(short, SIZE, dict(LAYOUT, drop_cap=True)).tobytes()
            == render_quote(short, SIZE, dict(LAYOUT, drop_cap=False)).tobytes())


def test_long_footer_is_cut_to_half_the_width():
    quote = Quote("12:00", "noon", "At noon.", "A Title", "An Author")
    footer = "An extremely long literary date line that could never fit in its corner at all"
    image = render_quote(quote, SIZE, LAYOUT, footer)
    bottom_strip = ink_box(image.crop((0, 420, 430, 480)))
    assert bottom_strip is not None and bottom_strip[2] <= 36 + (800 - 72) * 0.5 + 6


def test_literary_dates_file_and_lookup(tmp_path):
    import datetime as dt

    from authorclock import dates

    assert any("Bloomsday" in line for line in dates.lines_for(dt.date(2027, 6, 16)))
    path = tmp_path / "dates.csv"
    path.write_text("# mine\n03-04|My own day\n\n" + dates.MARKER + "\n01-01|Old Name, born 1900\n",
                    encoding="utf-8")
    assert dates.write_birthdays({"Jane Austen": (1775, 12, 16)}, path) == 1
    assert dates.lines_for(dt.date(2027, 3, 4), path) == ["My own day"]  # hand-written part kept
    assert dates.lines_for(dt.date(2027, 12, 16), path) == ["Jane Austen, born 1775"]
    assert dates.lines_for(dt.date(2027, 1, 1), path) == []  # generated part replaced


def test_birthday_lookup_skips_ambiguous_names(monkeypatch):
    from authorclock import dates

    def row(name, item, date, links):
        return {"name": {"value": name}, "item": {"value": item},
                "date": {"value": date}, "links": {"value": str(links)}}

    monkeypatch.setattr(dates.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(dates, "_query", lambda names: [
        row("Jane Austen", "Q1", "1775-12-16T00:00:00Z", 200),
        row("Jane Austen", "Q2", "1950-01-01T00:00:00Z", 3),   # far less known: ignored
        row("John Smith", "Q3", "1900-02-02T00:00:00Z", 20),
        row("John Smith", "Q4", "1910-03-03T00:00:00Z", 15),   # too close to call
    ])
    assert dates.find_birthdays(["Jane Austen", "John Smith"]) == {"Jane Austen": (1775, 12, 16)}


def night_clock(book, **night):
    config = load_config(None)
    config["night"].update({"start": "22:00", "end": "07:00", **night})
    return Clock(config, RecordingDisplay([], 1), book)


def test_night_window_runs_past_midnight(book):
    clock = night_clock(book)
    assert clock._is_night(datetime(2026, 1, 1, 22, 0))
    assert clock._is_night(datetime(2026, 1, 1, 3, 30))
    assert not clock._is_night(datetime(2026, 1, 1, 7, 0))
    assert not clock._is_night(datetime(2026, 1, 1, 21, 59))
    assert not night_clock(book, start="", end="")._is_night(datetime(2026, 1, 1, 3, 0))
    daytime = night_clock(book, start="13:00", end="15:00")
    assert daytime._is_night(datetime(2026, 1, 1, 14, 0))
    assert not daytime._is_night(datetime(2026, 1, 1, 15, 0))


def test_night_slows_the_clock_and_stops_the_flash(book):
    clock = night_clock(book, refresh_minutes=5)
    assert clock._next_target(datetime(2026, 1, 1, 12, 0)) == datetime(2026, 1, 1, 12, 1)
    assert clock._next_target(datetime(2026, 1, 1, 23, 1)) == datetime(2026, 1, 1, 23, 5)
    assert clock._next_target(datetime(2026, 1, 1, 23, 55)) == datetime(2026, 1, 2, 0, 0)
    assert clock._next_target(datetime(2026, 1, 1, 21, 59)) == datetime(2026, 1, 1, 22, 0)
    # The night ends off the 5-minute grid: resume at once rather than overshoot.
    odd = night_clock(book, end="06:58", refresh_minutes=5)
    assert odd._next_target(datetime(2026, 1, 1, 6, 55)) == datetime(2026, 1, 1, 6, 58)
    assert not clock._is_full_refresh(datetime(2026, 1, 1, 23, 0))
    assert clock._is_full_refresh(datetime(2026, 1, 1, 7, 0))
    assert night_clock(book, full_refresh=True)._is_full_refresh(datetime(2026, 1, 1, 23, 0))


def test_night_config_is_validated(tmp_path):
    path = tmp_path / "config.toml"
    for body in ('start = "22:00"\nend = ""', 'start = "25:00"\nend = "07:00"',
                 'start = "22:00"\nend = "07:00"\nrefresh_minutes = 0'):
        path.write_text("[night]\n" + body + "\n")
        with pytest.raises(ValueError):
            load_config(path)


def test_sfw_only_picks_never_return_nsfw():
    everything = QuoteBook(allow_nsfw=True)
    rng = random.Random(3)
    risky = [f"{h:02d}:{m:02d}" for h in range(24) for m in range(60)
             if any(q.nsfw for q in everything.for_minute(f"{h:02d}:{m:02d}"))]
    assert risky
    for hhmm in risky:
        for _ in range(5):
            quote = everything.pick(hhmm, rng, sfw_only=True)
            assert not quote.nsfw and quote.time == hhmm


def test_history_makes_quotes_take_turns_and_survives_restarts(tmp_path):
    from authorclock.history import History

    everything = QuoteBook(allow_nsfw=True)
    hhmm = max((f"{h:02d}:{m:02d}" for h in range(24) for m in range(60)),
               key=lambda minute: len(everything.for_minute(minute)))
    count = len({q.text for q in everything.for_minute(hhmm)})
    assert count >= 3
    path = tmp_path / "history.json"
    rng = random.Random(5)
    history = History(path)
    first_round = [everything.pick(hhmm, rng, history=history).text for _ in range(count - 1)]
    history.save()
    last = everything.pick(hhmm, rng, history=History(path)).text  # after a "restart"
    assert len(set(first_round + [last])) == count  # every quote shown once before any repeat
    # A new round never starts with the quote just shown.
    full = History()
    keys = ["a", "b", "c"]
    shown = [full.choose("00:00", keys, rng) for _ in range(30)]
    assert all(shown[i] != shown[i + 1] for i in range(29))
    assert all(set(shown[i:i + 3]) == set(keys) for i in (0, 2, 4))


def test_history_tolerates_a_damaged_or_unwritable_file(tmp_path):
    from authorclock.history import History

    path = tmp_path / "history.json"
    path.write_text("{not json", encoding="utf-8")
    history = History(path)
    assert history.choose("12:00", ["a"]) == "a"  # a single quote simply repeats
    assert history.choose("12:00", ["a"]) == "a"
    History(tmp_path / "no-such-folder" / "history.json").save()  # nothing to save: no error
    broken = History(tmp_path / "no-such-folder" / "history.json")
    broken.choose("12:00", ["a", "b"])
    broken.save()  # cannot write: logged, not raised


def test_footer_takes_turns_between_weather_and_literary_dates(book, monkeypatch):
    from authorclock import dates

    from authorclock.render import Footer
    from authorclock.weather import Reading

    class FakeWeather:
        def summary(self):
            return Reading("clear-day", "56°")

    monkeypatch.setattr(dates, "lines_for", lambda day: ["Bloomsday"] if day.day == 16 else [])
    config = load_config(None)
    clock = Clock(config, RecordingDisplay([], 1), book, FakeWeather())
    sunny = Footer("56°", icon="clear-day")
    bloomsday = Footer("Bloomsday", "On this day", "calendar", datetime(2026, 6, 16).date())
    assert clock._footer(datetime(2026, 6, 16, 9, 0)) == sunny
    assert clock._footer(datetime(2026, 6, 16, 9, 1)) == bloomsday
    assert clock._footer(datetime(2026, 6, 17, 9, 1)) == sunny
    clock.weather = None
    assert clock._footer(datetime(2026, 6, 16, 9, 0)) == bloomsday
    config["quotes"]["literary_dates"] = False
    assert clock._footer(datetime(2026, 6, 16, 9, 0)) is None


def test_birthdays_are_captioned_so_they_are_not_taken_for_the_quote_author():
    from authorclock import dates

    assert dates.describe("Joanna Trollope, born 1943") == ("Born on this day in 1943", "Joanna Trollope")
    assert dates.describe("Bloomsday: the day of Ulysses, 1904") == (
        "On this day", "Bloomsday: the day of Ulysses, 1904")


def test_time_in_figures_for_the_corner():
    from authorclock.clock import clock_text

    layout = dict(LAYOUT, show_time=True, clock_24h=False)
    assert clock_text(datetime(2026, 1, 1, 0, 5), layout) == "12:05"
    assert clock_text(datetime(2026, 1, 1, 21, 41), layout) == "9:41"
    assert clock_text(datetime(2026, 1, 1, 21, 41), dict(layout, clock_24h=True)) == "21:41"
    assert clock_text(datetime(2026, 1, 1, 21, 41), dict(layout, show_time=False)) is None


def test_corner_time_sits_in_the_top_right_margin():
    quote = Quote("21:41", "nine forty-one", "It was nine forty-one.", "T", "A")
    plain = render_quote(quote, SIZE, LAYOUT)
    timed = render_quote(quote, SIZE, LAYOUT, clock="9:41")
    changed = ImageChops.difference(plain.convert("L"), timed.convert("L")).getbbox()
    assert changed and changed[1] >= 0 and changed[3] <= 36 and changed[0] > 800 / 2
