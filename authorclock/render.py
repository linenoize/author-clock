"""Lay a quote out as a 1-bit image sized for the e-paper panel."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

from .quotes import Quote

FONT_DIR = Path(__file__).parent / "fonts"
# typeface -> (font file prefix, size factor). Garamond's letters are small for
# their point size, so it is set larger to look the same size as the others.
TYPEFACES = {
    "baskerville": ("LibreBaskerville", 1.0),
    "garamond": ("EBGaramond", 1.18),
    "caslon": ("LibreCaslonText", 1.0),
}
LINE_SPACING = 1.35
OPENING_MARKS = "\u201c\u2018\"'"
DROP_CAP_LINES = 3
_typeface = "baskerville"

# A span is (text, style); a word is a list of spans drawn with no gap between
# them (so "midnight." can be bold "midnight" + regular "."); a paragraph is a
# list of words; a laid-out line is a list of (word, width).
Span = tuple[str, str]
Word = list[Span]


@lru_cache(maxsize=256)
def _load(typeface: str, style: str, size: int) -> ImageFont.FreeTypeFont:
    name = f"{TYPEFACES[typeface][0]}-{style.capitalize()}.ttf"
    return ImageFont.truetype(str(FONT_DIR / name), size)


def set_typeface(name: str) -> float:
    """Choose the typeface for everything drawn next; returns its size factor."""
    global _typeface
    if name not in TYPEFACES:
        raise ValueError(f"unknown typeface {name!r}; choose from {', '.join(TYPEFACES)}")
    _typeface = name
    return TYPEFACES[name][1]


def font(style: str, size: int) -> ImageFont.FreeTypeFont:
    return _load(_typeface, style, size)


def _line_height(size: int) -> int:
    return round(size * LINE_SPACING)


def _paragraphs(spans: list[Span]) -> list[list[Word]]:
    paragraphs: list[list[Word]] = [[]]
    word: Word = []
    for text, style in spans:
        for piece in re.split(r"(\s+)", text):
            if not piece:
                continue
            if piece.isspace():
                if word:
                    paragraphs[-1].append(word)
                    word = []
                if "\n" in piece:
                    paragraphs.append([])
            else:
                word.append((piece, style))
    if word:
        paragraphs[-1].append(word)
    return [paragraph for paragraph in paragraphs if paragraph]


def _wrap(paragraphs: list[list[Word]], size: int, max_width: float, indent: float = 0.0):
    """Greedy word wrap. Returns None if a single word is wider than a line.

    `indent` narrows the first DROP_CAP_LINES lines, to leave room for a drop cap.
    """
    space = font("regular", size).getlength(" ")
    lines = []
    for paragraph in paragraphs:
        line, width = [], 0.0
        for word in paragraph:
            word_width = sum(font(style, size).getlength(text) for text, style in word)
            limit = max_width - (indent if len(lines) < DROP_CAP_LINES else 0)
            if word_width > limit:
                return None
            if line and width + space + word_width > limit:
                lines.append(line)
                line, width = [], 0.0
            width += (space if line else 0) + word_width
            line.append((word, word_width))
        lines.append(line)
    return lines


def _block_height(line_count: int, size: int) -> int:
    ascent, descent = font("regular", size).getmetrics()
    return (line_count - 1) * _line_height(size) + ascent + descent


def _drop_cap(letter: str, size: int) -> tuple[int, float]:
    """Font size and width of a drop cap standing DROP_CAP_LINES lines tall."""
    cap_height = -font("regular", size).getbbox("H", anchor="ls")[1]
    wanted = (DROP_CAP_LINES - 1) * _line_height(size) + cap_height
    drop_size = max(1, round(size * wanted / max(1, cap_height)))
    return drop_size, font("regular", drop_size).getlength(letter) + size * 0.18


def _fit(paragraphs, box_width: int, box_height: int, min_size: int, max_size: int,
         drop: str | None = None):
    """Largest font size whose wrapped text fits the box -> (size, lines, indent).

    With `drop` (the quote's first letter, already removed from `paragraphs`)
    the first lines are indented by the returned amount to make room for it.
    """
    best = None
    low, high = min_size, max_size
    while low <= high:
        size = (low + high) // 2
        indent = _drop_cap(drop, size)[1] if drop else 0.0
        lines = _wrap(paragraphs, size, box_width, indent)
        if lines is not None and _block_height(len(lines), size) <= box_height:
            best = (size, lines, indent)
            low = size + 1
        else:
            high = size - 1
    if best:
        return best
    if drop:
        return None  # caller lays the quote out again without a drop cap
    # Too long even at the smallest size: keep the lines that fit, end with "…".
    lines = _wrap(paragraphs, min_size, box_width) or []
    while len(lines) > 1 and _block_height(len(lines), min_size) > box_height:
        lines.pop()
    if lines:
        lines[-1] = lines[-1][:-1] + [([("…", "regular")], font("regular", min_size).getlength("…"))]
    return min_size, lines, 0.0


def _draw_lines(draw, lines, size: int, left: int, top: float, box_width: int, align: str,
                hang: float = 0.0, indent: float = 0.0):
    """Draw laid-out lines.

    `hang`: how far an opening quotation mark at the start of a line may stick
    out to the left, so the letters (not the mark) line up down the edge.
    `indent`: shift for the first DROP_CAP_LINES lines (beside a drop cap).
    """
    space = font("regular", size).getlength(" ")
    ascent = font("regular", size).getmetrics()[0]
    for index, line in enumerate(lines):
        line_width = sum(width for _, width in line) + space * (len(line) - 1)
        x = left + (box_width - line_width if align == "right" else 0)
        if indent and index < DROP_CAP_LINES:
            x += indent
        elif hang and align == "left" and line:
            text, style = line[0][0][0]
            if text[0] in OPENING_MARKS:
                x -= min(hang, font(style, size).getlength(text[0]))
        baseline = top + index * _line_height(size) + ascent
        # Draw each stretch of same-style text in one call so the rasteriser,
        # not our rounding, decides the glyph and word spacing.
        runs: list[list[str]] = []
        for position, (word, _) in enumerate(line):
            for text, style in word:
                if runs and runs[-1][0] == style:
                    runs[-1][1] += text
                else:
                    runs.append([style, text])
            if position < len(line) - 1:
                runs[-1][1] += " "
        for style, text in runs:
            face = font(style, size)
            draw.text((round(x), round(baseline)), text, font=face, fill=0, anchor="ls")
            x += face.getlength(text)


def prepare_cover(cover: Image.Image, height: int, max_width: int, mode: str) -> Image.Image:
    """Scale a cover to fit `height` x `max_width`, in the page's mode, with a border.

    On a 1-bit page the picture is dithered; on a greyscale page it is left smooth.
    """
    ratio = min(height / cover.height, max_width / cover.width)
    width, height = max(1, round(cover.width * ratio)), max(1, round(cover.height * ratio))
    thumbnail = ImageOps.autocontrast(
        cover.convert("L").resize((width, height), Image.LANCZOS), cutoff=1
    )
    if mode == "1":
        # Dithering muddies dark covers and blurs lettering: lift the mid-tones
        # and sharpen the edges first, so titles survive in pure black and white.
        thumbnail = thumbnail.point(lambda value: round(255 * (value / 255) ** 0.8))
        thumbnail = thumbnail.filter(ImageFilter.UnsharpMask(radius=1.5, percent=160, threshold=2))
    thumbnail = thumbnail.convert(mode)  # to "1" = Floyd-Steinberg dithering
    ImageDraw.Draw(thumbnail).rectangle((0, 0, width - 1, height - 1), outline=0)
    return thumbnail


def _quote_spans(quote: Quote) -> list[Span]:
    """Split the quote so the words naming the time come out bold."""
    match = re.search(re.escape(quote.time_text), quote.text, re.I) if quote.time_text else None
    if not match:
        return [(quote.text, "regular")]
    return [
        (quote.text[: match.start()], "regular"),
        (match.group(0), "bold"),
        (quote.text[match.end():], "regular"),
    ]


def _drop_letter(quote: Quote, spans: list[Span]) -> str | None:
    """The quote's first letter if it can be a drop cap, else None."""
    text = quote.text
    if not text or not text[0].isalpha() or not text[0].isupper():
        return None
    if spans[0][1] != "regular" or not spans[0][0]:  # the bold time phrase comes first
        return None
    return text[0]


def render_quote(
    quote: Quote,
    size: tuple[int, int],
    layout: dict,
    footer: str | None = None,
    cover: Image.Image | None = None,
) -> Image.Image:
    """Draw `quote` on an image of `size` (width, height).

    `footer` is a short line (the weather, or a literary date) for the
    bottom-left corner; the attribution keeps to the right of it. `cover` is a
    book-cover picture to sit to the left of the quote.

    Layout sizes are given for an 800x480 panel and scaled to `size`. The image
    is 1-bit for e-paper, or smooth greyscale when layout["antialias"] is set
    (LCD screens); layout["dark"] gives white text on black.
    """
    width, height = size
    scale = min(width / 800, height / 480)
    em = set_typeface(layout.get("typeface", "baskerville"))

    def px(value: float) -> int:
        return max(1, round(value * scale))

    margin = px(layout["margin"])
    box_width = width - 2 * margin
    mode = "L" if layout.get("antialias") else "1"
    image = Image.new(mode, size, 255 if mode == "L" else 1)
    draw = ImageDraw.Draw(image)

    bottom = height - margin
    attribution_size = px(layout["attribution_font_size"] * em)
    footer_width = 0.0
    footer_block = 0
    if footer:
        face = font("regular", attribution_size)
        limit = box_width * 0.5
        if face.getlength(footer) > limit:  # a long literary date: cut it with an ellipsis
            while footer and face.getlength(footer.rstrip() + "…") > limit:
                footer = footer[:-1]
            footer = footer.rstrip() + "…"
        footer_lines = _wrap(_paragraphs([(footer, "regular")]), attribution_size, float("inf"))
        space = face.getlength(" ")
        footer_width = sum(w for _, w in footer_lines[0]) + space * (len(footer_lines[0]) - 1)
        footer_block = _block_height(1, attribution_size)
        _draw_lines(draw, footer_lines, attribution_size, margin, bottom - footer_block,
                    box_width, "left")
    credited = bool(quote.title or quote.author)
    if credited:
        spans: list[Span] = [("— ", "regular"), (quote.title, "italic")]
        if quote.title and quote.author:
            spans.append((", ", "regular"))
        spans.append((quote.author, "regular"))
        # Leave the footer its corner, but never squeeze the attribution below half width.
        attribution_width = min(
            box_width * 0.9, max(box_width * 0.5, box_width - footer_width - px(24))
        )
        lines = _wrap(_paragraphs(spans), attribution_size, attribution_width)
        if lines is None:  # absurdly long single word; let it use the full width
            lines = _wrap(_paragraphs(spans), attribution_size, float("inf"))
        block = _block_height(len(lines), attribution_size)
        _draw_lines(draw, lines, attribution_size, margin, bottom - block, box_width, "right")
        footer_block = max(footer_block, block)
    if footer_block:
        gap = round(attribution_size * 0.9)
        if credited and layout.get("ornament"):
            # A short rule with a diamond, like the one closing a chapter.
            gap = round(attribution_size * 1.5)
            y = bottom - footer_block - gap // 2
            half, centre, radius = px(34), width // 2, max(2, px(3))
            line = max(1, px(1))
            draw.line((centre - half, y, centre - radius - px(4), y), fill=0, width=line)
            draw.line((centre + radius + px(4), y, centre + half, y), fill=0, width=line)
            draw.polygon([(centre, y - radius), (centre + radius, y), (centre, y + radius),
                          (centre - radius, y)], fill=0)
        bottom -= footer_block + gap

    box_height = bottom - margin
    text_left = margin
    hang = margin * 0.6
    if cover is not None:
        thumbnail = prepare_cover(
            cover, min(px(layout["cover_height"]), box_height), round(box_width * 0.3), mode
        )
        if layout.get("dark"):  # the whole page is inverted at the end; keep the cover positive
            thumbnail = ImageChops.invert(thumbnail)
        image.paste(thumbnail, (margin, margin + (box_height - thumbnail.height) // 2))
        text_left += thumbnail.width + px(28)
        box_width -= thumbnail.width + px(28)
        hang = px(28) * 0.6
    spans = _quote_spans(quote)
    sizes = px(layout["min_font_size"] * em), px(layout["max_font_size"] * em)
    fitted = None
    letter = _drop_letter(quote, spans) if layout.get("drop_cap") else None
    if letter:
        rest = [(spans[0][0][1:], "regular")] + spans[1:]
        fitted = _fit(_paragraphs(rest), box_width, box_height, *sizes, drop=letter)
        if fitted and len(fitted[1]) <= DROP_CAP_LINES:  # too short to wrap around a big initial
            fitted = None
    if fitted is None:
        letter = None
        fitted = _fit(_paragraphs(spans), box_width, box_height, *sizes)
    font_size, lines, indent = fitted
    top = margin + (box_height - _block_height(len(lines), font_size)) / 2
    if letter:
        drop_size = _drop_cap(letter, font_size)[0]
        baseline = (top + (DROP_CAP_LINES - 1) * _line_height(font_size)
                    + font("regular", font_size).getmetrics()[0])
        draw.text((text_left, round(baseline)), letter, font=font("regular", drop_size),
                  fill=0, anchor="ls")
    _draw_lines(draw, lines, font_size, text_left, top, box_width, "left",
                hang=hang if layout.get("hanging_quotes") else 0.0, indent=indent)
    if layout.get("dark"):
        image = ImageChops.invert(image)
    return image


def render_message(text: str, size: tuple[int, int], layout: dict) -> Image.Image:
    """A plain centred-vertically notice (startup, waiting for time sync...)."""
    return render_quote(Quote("", "", text, "", ""), size, layout)
