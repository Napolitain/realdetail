"""Whether a photo's detail is real: curves, halos, colours and noise, from chart photos."""

import math

import numpy as np
from numpy.typing import NDArray
from scipy import ndimage

from realdetail.raw import colours_of
from realdetail.shapes import Floats, Found, Noise, Point
from realdetail.sharpness import GRID, layout

FAIR = 8e6  # pixels: grain is given as if every photo had this many
PAPER = 0.4  # brightness of white paper that grain is given for


def texture_curves(
    cross: NDArray[np.complexfloating], plain: Floats, own: Floats, filled: bool
) -> tuple[Floats, Floats]:
    """Contrast of the printed dots, and how much of what is seen was really printed.

    Both are on GRID, in cycles per pixel. `cross`, `plain` and `own` are sums of spectra:
    photo with drawing, the drawing alone, and the photo alone.
    """
    block = len(cross)
    sideways, upward = np.meshgrid(np.fft.fftfreq(block), np.fft.fftfreq(block))
    cycles = np.hypot(sideways, upward)
    steps = np.arange(1.5, 32) / 64
    keep = [np.abs(cycles - step) <= 1 / 128 for step in steps]
    # Noise and invented detail add to the photo alone, not to what it shares with the drawing.
    real = np.array([max(cross[k].real.sum(), 0) ** 2 / (plain[k].sum() * own[k].sum()) for k in keep])
    if filled:
        # Half of the green values are averages of their neighbours, which blurs exactly this much.
        cross = cross / (0.5 + (np.cos(2 * np.pi * sideways) + np.cos(2 * np.pi * upward)) / 4 + 1e-3)
    # The drawing was already averaged over a pixel: that part of the blur is put back.
    curve = np.array([cross[k].real.sum() / plain[k].sum() for k in keep]) * np.sinc(steps)
    curve /= curve[:3].mean()
    return np.interp(GRID, steps, curve), np.interp(GRID, steps, real)


def falls_below(curve: Floats, level: float = 0.5) -> float:
    """Where a curve on GRID first falls below a level, in cycles per pixel."""
    low = np.flatnonzero(curve < level)
    if not len(low):
        return float(GRID[-1])
    i = low[0]
    if i == 0:
        return 0.0
    return float(GRID[i - 1] + (curve[i - 1] - level) / (curve[i - 1] - curve[i]) * (GRID[i] - GRID[i - 1]))


def kept(edges: Floats, dots: Floats) -> float:
    """Contrast of random dots in % of that of edges. Even sharpening gives 100."""
    used = (GRID > 0.03) & (GRID < 0.4)
    return 100 * float(np.maximum(dots[used], 0).mean() / edges[used].mean())


def walls(shape: tuple[int, ...], place: Point | Floats, scale: float) -> list[tuple[slice, slice]]:
    """The plain wall left and right of the middle sheet, as slices of one colour plane."""
    height, width = shape
    x, y = place
    parts = []
    rows = slice(max(int(y - 95 * scale), 8) // 2, min(int(y + 95 * scale), height - 8) // 2)
    for near, far in ((-440, -185), (185, 440)):
        left, right = max(int(x + near * scale), 8) // 2, min(int(x + far * scale), width - 8) // 2
        if right - left > 40 and rows.stop - rows.start > 40:
            parts.append((rows, slice(left, right)))
    return parts


def spread(values: Floats) -> float:
    """Standard deviation without outliers, also right for values rounded to a few steps."""
    values = values - np.median(values)
    limit = 4 * values.std()
    return float(values[np.abs(values) <= limit].std())


def averaged(image: Floats, size: int) -> Floats:
    height, width = (side // size * size for side in image.shape)
    return image[:height, :width].reshape(height // size, size, width // size, size).mean((1, 3))


def noise(first: Floats, second: Floats, found: Found) -> Noise | None:
    """Noise of the plain wall, from what differs between two photos of it, or None.

    grain: of single pixels, in %, for equal size and brightness. blotches: how much more is
    left in larger spots than fine grain would leave, which is 1. colour: of spots, in %.
    """
    corner, scale, _ = layout(first, found)
    height = first.shape[0]
    spot = max(round(height / 750), 2)  # In a colour plane: the same part of every photo.
    grains, spots, colours, alike, levels = [], [], [], [], []
    for window in walls(first.shape, corner["centre"], scale):
        changes = []
        for row, column in ((0, 0), (0, 1), (1, 1)):
            one, two = (np.asarray(raw[row::2, column::2][window], float) for raw in (first, second))
            change = (one / one.mean() - two / two.mean()) / 2**0.5
            changes.append(change - ndimage.uniform_filter(change, 8 * spot + 1))
            if column > row:
                levels.append((one.mean() + two.mean()) / 2)
        red, green, blue = changes
        grains.append(spread(green))
        spots.append(spread(averaged(green, spot)) * spot)
        colours += [spread(averaged(other - green, spot)) for other in (red, blue)]
        alike.append(float((green[:, 1:] * green[:, :-1]).mean() / max(green.var(), 1e-12)))
    if not grains or not min(grains):
        return None
    bright = float(np.sqrt(np.mean(levels) / PAPER))
    return {
        "grain": 100 * float(np.mean(grains)) * float(np.sqrt(FAIR / first.size)) * bright,
        "blotches": float(np.mean(spots) / np.mean(grains)),
        "colour_noise": 100 * float(np.sqrt(np.mean(np.square(colours)))) * bright,
        "smoothed": float(np.mean(alike)) > 0.15,
    }


def false_colours(raw: Floats, found: Found) -> float | None:
    """Colour in the black and white dots, in % of white, or None without finished colours."""
    colours = colours_of(raw)
    if colours is None:
        return None
    corner, scale, _ = layout(raw, found)
    x, y = corner["centre"]
    parts = []
    for top, low in ((-90, -34), (34, 90)):
        rows = slice(max(int(y + top * scale), 0), int(y + low * scale))
        part = colours[rows, max(int(x - 130 * scale), 0) : int(x + 130 * scale)]
        # White paper must count as white, whatever the light.
        parts.append(tint(part / np.percentile(part, 95, axis=(0, 1))))
    plain = []
    for rows, columns in walls(raw.shape, (x, y), scale):
        part = colours[2 * rows.start : 2 * rows.stop, 2 * columns.start : 2 * columns.stop]
        plain.append(tint(part / part.mean((0, 1))))
    return 100 * float(np.sqrt(max(np.mean(parts) - (np.mean(plain) if plain else 0), 0)))


def tint(part: Floats) -> float:
    """How much the colour differs from pixel to pixel, as a variance."""
    seen = np.maximum(part, 0) ** (1 / 2.2)
    total = 0.0
    for other in (0, 2):
        change = seen[..., other] - seen[..., 1]
        total += float((change - ndimage.gaussian_filter(change, 4)).var())
    return total / 2


def tilt(sides: dict[str, Point]) -> tuple[float, float]:
    """How much sharper the left is than the right, and the top than the bottom, in %."""

    def both(one: str, two: str) -> float:
        return math.sqrt(float(np.sqrt(np.prod(sides[one]) * np.prod(sides[two]))))

    left, right = both("top left", "bottom left"), both("top right", "bottom right")
    top, bottom = both("top left", "top right"), both("bottom left", "bottom right")
    return 200 * (left - right) / (left + right), 200 * (top - bottom) / (top + bottom)
