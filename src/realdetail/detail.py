"""The sixth sheet, new in chart 2: letters like those of an eye chart, and dots of low contrast.

It hangs right below the middle sheet, where chart 1 had nothing. The other five sheets are the same in both
charts, so photos of either can be compared. Letters are in random order, because words can be guessed.
"""

import functools
from pathlib import Path
from typing import NamedTuple

import numpy as np
from numpy.typing import NDArray
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage

from realdetail import chart, ink
from realdetail.shapes import Floats, Point

PLACE = chart.DETAIL
LETTERS = "CDHKNORSVZ"  # those of eye charts: about equally hard to read
STEP = 10**0.1  # from one size of letters to the next, as on eye charts
LARGEST = 12.0  # mm, height of the largest letters
ROWS = ((0,), (1, 5), (2, 3), (4, 6, 7, 8), (9, 10, 11, 12))  # sizes side by side, from the largest
TOP = -93.0  # mm, upper border of the letters; the middle of the sheet is 0
GAP = 5.5  # mm between rows
SOFT = (30, 10)  # %, contrast of the soft dots
# Middle of each field of dots in mm, and its size. Full contrast is in between, to lay the drawing over it.
FIELD = (90.0, 112.0)
FIELDS: dict[int, Point] = {30: (-95.0, 37.0), 100: (0.0, 37.0), 10: (95.0, 37.0)}
KINDS = ((5, 500), (2.5, 2500), (1.2, 9000), (0.6, 30000), (0.35, 60000))  # as on the other sheets


class Letter(NamedTuple):
    """One letter, the number of its size, and its middle in mm."""

    text: str
    size: int
    place: Point


def height(size: int) -> float:
    """Height of the letters of a size, in mm."""
    return float(LARGEST / STEP**size)


def letters() -> list[Letter]:
    """Ten letters of each size, every one once, with a letter's height of space between them."""
    random = np.random.default_rng(2)
    found = []
    y = TOP
    for row in ROWS:
        widths = [20 * height(size) for size in row]
        gap = (chart.SHEET[0] - 20 - sum(widths)) / len(row)
        x = -chart.SHEET[0] / 2 + 10 + gap / 2
        y += height(row[0]) / 2
        for size, wide in zip(row, widths, strict=True):
            for at, number in enumerate(random.permutation(len(LETTERS))):
                found.append(Letter(LETTERS[number], size, (x + (2 * at + 1) * height(size), y)))
            x += wide + gap
        y += height(row[0]) / 2 + GAP
    return found


@functools.cache
def shape(text: str, dots: int) -> NDArray[np.uint8]:
    """A black letter on white that is `dots` high, in a square twice as large."""
    font = ImageFont.load_default(4 * dots)
    left, top, right, low = font.getbbox(text)
    large = Image.new("L", (round(right - left), round(low - top)), 255)
    ImageDraw.Draw(large).text((-left, -top), text, fill=0, font=font)
    wide = min(round(large.width * dots / large.height), 2 * dots)
    page = Image.new("L", (2 * dots, 2 * dots), 255)
    page.paste(large.resize((wide, dots), Image.Resampling.BOX), (dots - wide // 2, dots - dots // 2))
    return np.where(np.asarray(page) < 128, 0, 255).astype(np.uint8)


def value(light: float) -> int:
    """The sRGB value of a part of the light that white paper reflects."""
    return round(255 * (light * 12.92 if light <= 0.0031308 else 1.055 * light ** (1 / 2.4) - 0.055))


def dots(contrast: int) -> NDArray[np.uint8]:
    """A field of random dots at 300 dpi, as on the other sheets, but with two greys instead of black and white."""
    random = np.random.default_rng(100 + contrast)
    fine = chart.FINE / 2
    wide, tall = (round(side * fine) for side in FIELD)
    dark, light = (0, 255) if contrast == 100 else (value(0.5 - contrast / 200), value(0.5 + contrast / 200))
    page = np.full((tall, wide), light, np.uint8)
    part = FIELD[0] * FIELD[1] / ((chart.SHEET[0] - 16) * (chart.SHEET[1] - 16))
    for size, count in KINDS:
        radius = size * fine / 2
        reach = int(np.ceil(radius))
        down, across = np.mgrid[-reach : reach + 1, -reach : reach + 1]
        dot = down**2 + across**2 <= radius**2
        for _ in range(round(count * part)):
            x, y = int(random.uniform(reach, wide - reach)), int(random.uniform(reach, tall - reach))
            page[y - reach : y + reach + 1, x - reach : x + reach + 1][dot] = (dark, light)[random.integers(0, 2)]
    return page


def around(place: Point, size: tuple[int, int]) -> tuple[slice, slice]:
    """Rows and columns of a part of the sheet around a place in mm. `size` is its height and width in dots."""
    row = round((place[1] + chart.SHEET[1] / 2) * chart.FINE) - size[0] // 2
    column = round((place[0] + chart.SHEET[0] / 2) * chart.FINE) - size[1] // 2
    return slice(row, row + size[0]), slice(column, column + size[1])


def printed() -> NDArray[np.uint8]:
    """The drawing as it is sent to the printer, with chart.FINE dots per mm."""
    page = np.full([round(side * chart.FINE) for side in reversed(chart.SHEET)], 255, np.uint8)
    for letter in letters():
        drawn = shape(letter.text, round(height(letter.size) * chart.FINE))
        page[around(letter.place, (len(drawn), len(drawn)))] = drawn
    for contrast, place in FIELDS.items():
        field = dots(contrast).repeat(2, axis=0).repeat(2, axis=1)
        page[around(place, (len(field), field.shape[1]))] = field
    return page


def page() -> Image.Image:
    """The sheet to print."""
    drawn = Image.fromarray(printed())
    text = "realdetail 2, A4: FINE DETAIL. Print at 100% (actual size), best quality. Right below CENTRE. This side up."
    ImageDraw.Draw(drawn).text((240, 40), text, fill=0, font_size=88)
    return drawn


def write_all(folder: Path) -> None:
    """Writes every chart: chart 1 on all papers, and chart 2 for the wall and for the board."""
    chart.write_all(folder)
    chart.make(folder / "sharpness-a4-v2.pdf", sixth=page())
    chart.make(folder / "outdoor-board-a4-v2.pdf", board=True, sixth=page())


def paper() -> Floats:
    """The light that the sheet reflects, from 0 to 1, with the ink that spreads around everything black."""
    page = printed()
    steps = np.arange(256) / 255
    light = np.where(steps <= 0.04045, steps / 12.92, ((steps + 0.055) / 1.055) ** 2.4).astype(np.float32)
    seen = light[page]
    # Greys are made of tiny printed dots, whose ink the printer already allows for.
    below = round((FIELDS[100][1] - FIELD[1] / 2 + chart.SHEET[1] / 2) * chart.FINE) - 20
    seen[:below] = ink.spread(page[:below]) / 255
    whole = around(FIELDS[100], (round(FIELD[1] * chart.FINE), round(FIELD[0] * chart.FINE)))
    seen[whole] = ink.spread(page[whole]) / 255
    return seen


@functools.lru_cache(maxsize=1)  # 140 MB each
def smooth(size: int) -> Floats:
    """The sheet, averaged over the area of a pixel that is `size` dots wide."""
    return ndimage.uniform_filter(paper(), size, output=np.float32)


@functools.cache
def rough() -> Floats:
    """The sheet with one point for each mm, to look for it."""
    coarse = ndimage.gaussian_filter(paper(), chart.FINE / 2)
    return ndimage.zoom(coarse, 1 / chart.FINE, order=1, mode="nearest", grid_mode=True)
