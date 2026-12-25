"""Measures the sixth sheet of chart 2, if it hangs there: the smallest letters that can be read, and real
detail in dots of low contrast. Photos of chart 1 do not have it, and nothing else about them changes.
"""

from typing import NamedTuple

import numpy as np
from scipy import ndimage, signal

from realdetail import chart, detail, match, quality, sharpness
from realdetail.raw import green_of
from realdetail.shapes import Floats, Found, Point, Values

MISHUNG = 20  # mm that the sheet may hang off its place
TURNED = np.arange(-2, 2.1, 0.5)  # degrees
ALIKE = 0.5  # correlation with the drawing from which on it is the sheet
FEWEST = 4  # pieces that must fit to lay the drawing over the sheet
FEWEST_DOTS = 6  # pieces that must be in view to measure a field
GUESS = 1 / len(detail.LETTERS)
STROKES = 5  # lines in the height of a letter, as on eye charts
SMALLEST = 5.0  # pixels in the height of a letter: one for each stroke is the least that can hold it


class Seen(NamedTuple):
    """A photo in which the sheet was found, and where a place on the sheet lies in it."""

    green: Floats
    scale: float
    middle: Floats  # x and y in pixels
    along: Floats
    bend: Floats  # pixels to add, for x, y and 1 on the sheet in mm

    def at(self, x: Floats, y: Floats) -> tuple[Floats, Floats]:
        """Pixels of places on the sheet."""
        right, down = self.along, np.array([-self.along[1], self.along[0]])
        more = np.stack([x, y, np.ones_like(x)], -1) @ self.bend
        return (
            self.middle[0] + self.scale * (x * right[0] + y * down[0]) + more[..., 0],
            self.middle[1] + self.scale * (x * right[1] + y * down[1]) + more[..., 1],
        )

    def shows(self, place: Point, wide: float, tall: float) -> bool:
        """Whether the photo shows all of a part of the sheet."""
        x, y = self.at(
            place[0] + np.array([-1.0, 1.0, -1.0, 1.0]) * wide / 2,
            place[1] + np.array([-1.0, -1.0, 1.0, 1.0]) * tall / 2,
        )
        height, width = self.green.shape
        return bool(min(x.min(), y.min()) > 2 and x.max() < width - 3 and y.max() < height - 3)


def measure(raw: Floats, middle: Found) -> Values:
    """The values of the sixth sheet in LW/PH, or none if it is not in the photo."""
    corner, scale, along = sharpness.layout(raw, middle)
    x, y = corner["centre"] + scale * detail.PLACE[1] * np.array([-along[1], along[0]])
    reach = (chart.SHEET[0] / 2 + 2 * MISHUNG) * scale
    top, left = (max(round(at - reach), 0) // 2 * 2 for at in (y, x))
    part = (slice(top, max(round(y + reach), 0)), slice(left, max(round(x + reach), 0)))
    if min(raw[part].shape) < SMALLEST:
        return {}
    whole = green_of(raw)
    green = match.filled_green(raw[part]) if whole is None else np.asarray(whole[part])
    seen = find(green, corner["centre"] - (left, top), scale, along)
    if seen is None:
        return {}
    lines = 2 * len(raw)
    letter = smallest(seen)
    values: Values = {"letters": None if letter is None else min(STROKES * len(raw) / scale / letter, lines / 2)}
    black = dots(seen, 100, whole is None)
    for contrast in detail.SOFT:
        curves = dots(seen, contrast, whole is None)
        if curves is None:
            continue
        values[f"soft {contrast}"] = min(quality.falls_below(curves[1]), 0.5) * lines
        values[f"soft {contrast} kept"] = None if black is None else kept(curves[0], *black)
    return values


def smooth(scale: float) -> Floats:
    """The drawing, averaged over the pixels of a photo with this scale."""
    return detail.smooth(max(round(chart.FINE / scale), 1))


def drawn(printed: Floats, x: Floats, y: Floats) -> Floats:
    """The drawing at places on the sheet in mm."""
    rows, columns = (y + chart.SHEET[1] / 2) * chart.FINE - 0.5, (x + chart.SHEET[0] / 2) * chart.FINE - 0.5
    return ndimage.map_coordinates(printed, [rows, columns], order=1, mode="nearest")


def find(green: Floats, centre: Floats, scale: float, along: Floats) -> Seen | None:
    """Looks for the sheet near its place below the middle one."""
    down = np.array([-along[1], along[0]])
    middle = centre + scale * (detail.PLACE[0] * along + detail.PLACE[1] * down)
    # Only as much of it as is in the photo, but at least all letters.
    low = int(min((len(green) - middle[1]) / scale - MISHUNG, chart.SHEET[1] / 2) + chart.SHEET[1] / 2)
    if scale < 1 or low < detail.FIELDS[100][1] - detail.FIELD[1] / 2 + chart.SHEET[1] / 2:
        return None
    pattern = plain(detail.rough())[:low]
    reach = (chart.SHEET[0] / 2 + MISHUNG + 8) * scale
    rows = slice(max(round(middle[1] - reach), 0), round(middle[1] + reach))
    columns = slice(max(round(middle[0] - reach), 0), round(middle[0] + reach))
    near = ndimage.gaussian_filter(green[rows, columns].astype(np.float32), scale / 2)
    y, x = np.mgrid[0 : low + 2 * MISHUNG, 0 : chart.SHEET[0] + 2 * MISHUNG] + 0.5
    x, y = x - MISHUNG - chart.SHEET[0] / 2, y - MISHUNG - chart.SHEET[1] / 2
    best: tuple[float, Floats, Floats] | None = None
    for turn in np.radians(TURNED):
        right = along * np.cos(turn) + down * np.sin(turn)
        below = np.array([-right[1], right[0]])
        across, over = (middle[i] + scale * (x * right[i] + y * below[i]) for i in (0, 1))
        seen = ndimage.map_coordinates(near, [over - rows.start, across - columns.start], order=1, mode="nearest")
        alike = likeness(plain(seen), pattern)
        row, column = np.unravel_index(alike.argmax(), alike.shape)
        if best is None or alike[row, column] > best[0]:
            moved = middle + scale * ((column - MISHUNG) * right + (row - MISHUNG) * below)
            best = float(alike[row, column]), moved, right
    if best is None or best[0] < ALIKE:
        return None
    return laid_over(Seen(green, scale, best[1], best[2], np.zeros((3, 2))))


def plain(image: Floats) -> Floats:
    """Without slow changes of the light."""
    return image - ndimage.gaussian_filter(image, 12)


def likeness(image: Floats, pattern: Floats) -> Floats:
    """The correlation of a pattern with each place of a larger image."""
    pattern = pattern - pattern.mean()
    ones = np.ones_like(pattern)
    total, squares = (signal.fftconvolve(part, ones, "valid") for part in (image, image**2))
    spread = np.maximum(squares - total**2 / pattern.size, 1e-9) * (pattern**2).sum()
    return signal.fftconvolve(image, pattern[::-1, ::-1], "valid") / np.sqrt(spread)


def laid_over(seen: Seen) -> Seen | None:
    """The same, with the drawing laid exactly over the letters and the dots of full contrast."""
    printed, block = smooth(seen.scale), size_of(seen.scale)
    size = block / seen.scale
    places: list[Point] = [(float(x), y) for x in np.linspace(-90, 90, 5) for y in (-75.0, -52.0)]
    places += spots(detail.FIELDS[100], size)
    known: list[Point] = []
    moved: list[Floats] = []
    for place in places:
        if not seen.shows(place, size + 2, size + 2):
            continue
        rows, columns = pixels(seen, place, block)
        part = seen.green[rows, columns].astype(float)
        down, across = np.mgrid[rows, columns].astype(float)
        fit = match.matched(
            part,
            printed,
            (across - seen.middle[0]) / seen.scale,
            (down - seen.middle[1]) / seen.scale,
            seen.along,
            seen.scale,
        )
        if fit is not None and np.hypot(*fit[1]) < 4 * seen.scale:
            known.append(place)
            # What `matched` says is how far the drawing has to move, seen from the photo.
            moved.append(-fit[1])
    if len(known) < FEWEST:
        return None
    x, steps = np.column_stack([known, np.ones(len(known))]), np.array(moved)
    keep = np.hypot(*(steps - np.median(steps, axis=0)).T) < 1.5 * seen.scale
    if keep.sum() < FEWEST:
        return None
    return seen._replace(bend=np.linalg.lstsq(x[keep], steps[keep], rcond=None)[0])


def size_of(scale: float) -> int:
    """Pixels in the side of a piece to compare, as in photos.texture."""
    return 64 if scale < 2.5 else 128


def pixels(seen: Seen, place: Point, block: int) -> tuple[slice, slice]:
    x, y = seen.at(np.array(place[0]), np.array(place[1]))
    row, column = round(float(y) - block / 2), round(float(x) - block / 2)
    return slice(row, row + block), slice(column, column + block)


def spots(middle: Point, size: float) -> list[Point]:
    """Middles of pieces that fill a field of dots, at least six if it is large enough."""
    wide, tall = ((side - size) / 2 - 1.5 for side in detail.FIELD)
    if min(wide, tall) < 0:
        return []
    across, down = (max(int(np.ceil(4 * reach / size)) + 1, 3) for reach in (wide, tall))
    return [
        (middle[0] + x, middle[1] + y) for x in np.linspace(-wide, wide, across) for y in np.linspace(-tall, tall, down)
    ]


def dots(seen: Seen, contrast: int, filled: bool) -> tuple[Floats, Floats] | None:
    """Contrast of the dots of a field, and the share that was really printed, as curves, or None if not in view."""
    printed, block = smooth(seen.scale), size_of(seen.scale)
    size = block / seen.scale
    window = np.hanning(block)[:, None] * np.hanning(block)
    pairs: list[Floats] = []
    places: list[Point] = []
    for place in spots(detail.FIELDS[contrast], size):
        if not seen.shows(place, size + 2, size + 2):
            continue
        rows, columns = pixels(seen, place, block)
        part, truth = seen.green[rows, columns].astype(float), under(seen, printed, rows, columns)
        pairs.append(np.array([np.fft.fft2((image / image.mean() - 1) * window) for image in (part, truth)]))
        places.append(place)
    if len(pairs) < FEWEST_DOTS:
        return None
    photo, drawing = np.stack(pairs, 1)
    cross = photo * np.conj(drawing) * turned(photo * np.conj(drawing), places)
    return quality.texture_curves(cross.sum(0), (np.abs(drawing) ** 2).sum(0), (np.abs(photo) ** 2).sum(0), filled)


def turned(cross: Floats, places: list[Point]) -> Floats:
    """What undoes the part of a pixel that the drawing still lies off, which may change evenly over a field.

    Without this, the fields at the sides seem to hold less than the one in the middle.
    """
    steps = np.fft.fftfreq(cross.shape[-1])
    sideways, upward = np.meshgrid(steps, steps)
    # Coarse detail only: finer waves are weaker, and could be off by a whole one.
    used = (np.hypot(sideways, upward) < 0.15) & (np.hypot(sideways, upward) > 0.02)
    waves = -2 * np.pi * np.stack([sideways[used], upward[used]], 1)
    off = []
    for one in cross:
        weight = np.sqrt(np.abs(one[used]))
        off.append(np.linalg.lstsq(waves * weight[:, None], np.angle(one[used]) * weight, rcond=None)[0])
    x = np.column_stack([places, np.ones(len(places))])
    even = x @ np.linalg.lstsq(x, np.array(off), rcond=None)[0]
    return np.exp(2j * np.pi * (even[:, 0, None, None] * sideways + even[:, 1, None, None] * upward))


def kept(soft: Floats, black: Floats, real: Floats) -> float | None:
    """Contrast of soft dots in % of that of black ones beside them. A plain lens and sensor give 100, whatever
    the blur and noise. Software that takes faint detail for noise gives less."""
    used = (sharpness.GRID > 0.03) & (quality.falls_below(real) > sharpness.GRID)
    return 100 * float(np.maximum(soft[used], 0).sum() / black[used].sum()) if used.any() else None


def under(seen: Seen, printed: Floats, rows: slice, columns: slice) -> Floats:
    """The drawing that lies under some pixels of the photo."""
    down, across = np.mgrid[rows, columns].astype(float)
    right, below = seen.along, np.array([-seen.along[1], seen.along[0]])
    across, down = across - seen.middle[0], down - seen.middle[1]
    x, y = ((across * way[0] + down * way[1]) / seen.scale for way in (right, below))
    more = np.stack([x, y, np.ones_like(x)], -1) @ seen.bend / seen.scale
    x, y = x - more @ right, y - more @ below
    return drawn(printed, x, y)


def smallest(seen: Seen) -> float | None:
    """Height in mm of the smallest letters that can be read. As with an eye chart, every letter counts."""
    if not seen.shows((0.0, detail.TOP + 30), chart.SHEET[0] - 20, 62):
        return None
    letters = detail.letters()
    sizes = sorted({letter.size for letter in letters})
    known = 0.0
    for size in sizes:
        row = [letter for letter in letters if letter.size == size]
        right = np.mean([read(seen, letter, row) == letter.text for letter in row])
        known += max(float(right) - GUESS, 0) / (1 - GUESS)
    return float(detail.LARGEST * detail.STEP / detail.STEP**known) if known >= 1 else None


def read(seen: Seen, letter: detail.Letter, row: list[detail.Letter]) -> str | None:
    """The letter of the row that looks most like this one. Nothing tells it which one was printed."""
    tall = detail.height(letter.size)
    if tall * seen.scale < SMALLEST:
        return None
    reach = np.arange(-round(0.75 * tall * seen.scale), round(0.75 * tall * seen.scale) + 1) / seen.scale
    x, y = np.meshgrid(reach, reach)
    printed = smooth(seen.scale)
    shapes = [drawn(printed, one.place[0] + x, one.place[1] + y) for one in row]
    # Blurred as well, because a sharp letter fits a blurred one badly.
    shapes += [ndimage.gaussian_filter(shape, 1.0, mode="nearest") for shape in shapes]
    patterns = np.array([(shape - shape.mean()).ravel() / max(float(shape.std()), 1e-6) for shape in shapes])
    best = np.full(len(row), -1.0)
    steps = np.arange(-1.5, 1.6, 0.5) / seen.scale
    for aside in steps:
        for down in steps:
            across, over = seen.at(letter.place[0] + x + aside, letter.place[1] + y + down)
            part = ndimage.map_coordinates(seen.green, [over, across], order=1, mode="nearest").ravel()
            alike = patterns @ (part - part.mean()) / max(float(part.std()) * part.size, 1e-9)
            best = np.maximum(best, alike.reshape(2, -1).max(0))
    return row[int(best.argmax())].text
