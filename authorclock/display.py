"""Thin wrapper over the vendored Waveshare drivers.

Every update wakes the panel, draws, and puts it back into deep sleep: Waveshare
warns that a panel left powered between refreshes degrades over time.
"""

from __future__ import annotations

import importlib
import logging

from PIL import Image, ImageChops

log = logging.getLogger(__name__)


class EpaperDisplay:
    def __init__(self, config: dict):
        self.refresh = config["refresh"]
        self.rotate = config["rotate"]
        # Imported lazily: the driver needs spidev/gpiozero, which only exist on the Pi.
        module = importlib.import_module(f"authorclock.waveshare_epd.{config['driver']}")
        self.epd = module.EPD()
        self.size = (self.epd.width, self.epd.height)
        # Red/black/white panels take a second (red) plane.
        self.two_plane = config["driver"].startswith("epd7in5b")
        log.info("display %s %dx%d, refresh=%s", config["driver"], *self.size, self.refresh)

    def _init(self, mode: str) -> str:
        """Wake the panel in the requested mode, falling back to a full init."""
        epd = self.epd
        if mode == "partial" and not self.two_plane and hasattr(epd, "display_Partial"):
            init = getattr(epd, "init_part", None)
        elif mode == "fast":
            init = getattr(epd, "init_fast", None) or getattr(epd, "init_Fast", None)
        else:
            init = None
        if init is None:
            mode, init = "full", epd.init
        if init() not in (0, None):
            raise RuntimeError("e-paper init failed")
        return mode

    def show(self, image: Image.Image, full: bool = False) -> None:
        if self.rotate:
            image = image.rotate(self.rotate)
        epd = self.epd
        mode = self._init("full" if full else self.refresh)
        try:
            buffer = epd.getbuffer(image)
            if mode == "partial":
                epd.display_Partial(buffer, 0, 0, epd.width, epd.height)
            elif self.two_plane:
                epd.display(buffer, epd.getbuffer(Image.new("1", image.size, 1)))
            else:
                epd.display(buffer)
        finally:
            epd.sleep()

    def clear(self) -> None:
        self._init("full")
        try:
            self.epd.Clear()
        finally:
            self.epd.sleep()


class FramebufferDisplay:
    """A Linux PC's own screen, drawn straight to the console framebuffer.

    No desktop, X or Wayland needed: any machine whose kernel gives /dev/fb0
    (every normal laptop graphics chip does) shows the clock full screen.
    """

    refresh = "full"  # accepted for interface parity; a screen has no refresh modes

    def __init__(self, device: str = "/dev/fb0", sysfs: str = "/sys/class/graphics/fb0"):
        self.device = device

        def read(name: str) -> str:
            with open(f"{sysfs}/{name}") as handle:
                return handle.read().strip()

        width, height = (int(part) for part in read("virtual_size").split(","))
        self.size = (width, height)
        self.bits = int(read("bits_per_pixel"))
        self.stride = int(read("stride"))
        if self.bits not in (32, 24, 16):
            raise RuntimeError(f"unsupported framebuffer depth: {self.bits} bits")
        log.info("framebuffer %s %dx%d, %d bpp", device, width, height, self.bits)

    def _write(self, image: Image.Image) -> None:
        width, height = self.size
        image = image.convert("RGB")
        if self.bits == 16:  # RGB565, little-endian
            red, green, blue = image.split()
            high = ImageChops.add(red.point(lambda v: v & 0xF8), green.point(lambda v: v >> 5))
            low = ImageChops.add(green.point(lambda v: (v << 3) & 0xE0), blue.point(lambda v: v >> 3))
            data = Image.merge("LA", (low, high)).tobytes()
        else:
            data = image.tobytes("raw", "BGRX" if self.bits == 32 else "BGR")
        row = width * self.bits // 8
        if self.stride != row:  # rows are padded in video memory
            padding = bytes(self.stride - row)
            data = b"".join(data[y * row:(y + 1) * row] + padding for y in range(height))
        with open(self.device, "r+b", buffering=0) as framebuffer:
            framebuffer.write(data)

    def show(self, image: Image.Image, full: bool = False) -> None:
        self._write(image)

    def clear(self) -> None:
        self._write(Image.new("RGB", self.size, 0))


class FileDisplay:
    """Stand-in for development: writes each frame to a PNG instead of a panel."""

    def __init__(self, path: str, size: tuple[int, int] = (800, 480)):
        self.path = path
        self.size = size

    def show(self, image: Image.Image, full: bool = False) -> None:
        image.save(self.path)
        log.info("wrote %s%s", self.path, " (full refresh)" if full else "")

    def clear(self) -> None:
        Image.new("1", self.size, 1).save(self.path)
