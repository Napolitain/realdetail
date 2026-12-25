"""The most detail that the pixels and a perfect lens would allow, in LW/PH like all sharpness here.

A photo cannot hold more lines than its file has rows of pixels, nor one frame more than the rows of the sensor
that saw this part of the wall. With digital zoom these are far fewer: the file is only enlarged. A lens
without any fault still blurs, because
light bends at the edge of its aperture: contrast falls evenly and reaches zero where one line pair is as
fine as wavelength / width of the aperture, seen as an angle. Only the angle that the photo shows matters
then, so the size of the sensor is not needed, and digital zoom is included.
"""

from pathlib import Path

import numpy as np

from realdetail.raw import number, tags
from realdetail.shapes import Item

GREEN = 0.00055  # mm, the wavelength in the middle of what eyes and cameras see
DIAGONAL = 43.27  # mm, of the full-frame sensor that "35 mm equivalent" refers to
SEEN = 0.1  # contrast that is left at the limit; about where two points can just be told apart
TITLES = {"sensor": "Pixels in the file", "sensor pixels": "Sensor pixels used", "perfect lens": "Perfect lens limit"}


def contrast(part: float) -> float:
    """What a perfect round lens leaves of the contrast, at a part of the fineness where nothing is left."""
    x = min(max(part, 0.0), 1.0)
    return float(2 / np.pi * (np.arccos(x) - x * np.sqrt(1 - x * x)))


def finest(left: float = SEEN) -> float:
    """The part of the fineness of a perfect lens where this much contrast is left."""
    low, high = 0.0, 1.0
    for _ in range(40):
        half = (low + high) / 2
        low, high = (half, high) if contrast(half) > left else (low, half)
    return low


def perfect_lens(real: float, aperture: float, seen: float, width: int, height: int) -> float | None:
    """LW/PH that a perfect lens could show, or None if the file does not say enough.

    `real` is the true focal length and `seen` the 35 mm equivalent of what the photo shows, both in mm.
    """
    if not (real and aperture and seen and width and height):
        return None
    pairs = real / aperture / GREEN  # in a photo as high as the lens is far
    return finest() * 2 * pairs * DIAGONAL * height / float(np.hypot(width, height)) / seen


def sensor_rows(lines: int, megapixels: float, stated: float | None) -> float:
    """Rows of the whole sensor, from a photo at the zoom of the lens itself. Most phones save fewer pixels than
    the sensor has, so `stated` megapixels count instead, if known."""
    rows = lines / 2
    return rows if stated is None else rows * float(np.sqrt(stated / megapixels))


def true_focal(path: Path) -> float:
    """The real focal length of the lens in mm, or 0."""
    try:
        return number(tags(path).get(37386))
    except OSError, SyntaxError, TypeError, ValueError, ZeroDivisionError:
        return 0.0


def limits(item: Item, seen: float) -> dict[str, float | None]:
    """What the file and a perfect lens allow, if a photo shows as much as `seen` mm on full frame, corner to corner."""
    height = item["lines"] // 2
    width = round(item["megapixels"] * 1e6 / height)
    lens = perfect_lens(true_focal(item["path"]), item["shot"]["aperture"], seen, width, height)
    return {"sensor": float(height), "perfect lens": lens}
