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
        # Glyphs may overhang the margin by a few pixels but never reach the edge.
        assert left >= 20 and top >= 20 and right <= SIZE[0] - 20 and bottom <= SIZE[1] - 20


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


def test_weather_summary_line():
    from authorclock.weather import summarise

    assert summarise(FORECAST) == "34° Light snow · H 38° L 27°"
    assert summarise({"current": {"temperature_2m": -2.4, "weather_code": 1234}}) == "-2°"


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
    assert service.refresh() is True and service.summary().startswith("34°")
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
    Image.new("RGB", (180, 270), (200, 30, 30)).save(jpeg, "JPEG")
    calls = []

    def fake_get(url, params=None):
        calls.append((url, params))
        if "search.json" in url:
            if params.get("title") == "Dune":
                return json.dumps({"docs": [
                    {"cover_i": 1, "author_name": ["Somebody Else"]},
                    {"cover_i": 2, "author_name": ["Frank Herbert"]}]}).encode()
            return b'{"docs": []}'
        assert url.endswith("/2-M.jpg")
        return jpeg.getvalue()

    monkeypatch.setattr(covers, "_get", fake_get)
    books = [("Dune", "Frank Herbert"), ("Unfindable", "Nobody")]
    assert covers.download_all(books, tmp_path) == {"already": 0, "found": 1, "missing": 1, "errors": 0}
    assert covers.load_cover("Dune", "Frank Herbert", tmp_path).height == covers.STORED_HEIGHT
    calls.clear()
    assert covers.download_all(books, tmp_path) == {"already": 1, "found": 0, "missing": 1, "errors": 0}
    assert calls == []  # nothing re-fetched on a second run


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
