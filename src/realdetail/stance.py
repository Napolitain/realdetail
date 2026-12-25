"""Reads from one chart photo how it was taken: position, angle, light and settings.

`conditions.py` puts the photos of a test together. Apart from it, so that changing what the report
says does not mean reading all photos again.
"""

from pathlib import Path
from typing import NamedTuple

import numpy as np

from realdetail import chart, faults, photos, settings, sharpness
from realdetail.photos import RAW
from realdetail.raw import lens, number, tags
from realdetail.shapes import Floats, Found, Point, Shot
from realdetail.sheet import Stand, outer, stand


class Seen(NamedTuple):
    """What one photo tells about the setup."""

    path: Path
    kind: str
    megapixels: float
    bits: int
    focal: float  # as the file says, 35 mm equivalent, or 0
    shot: Shot
    time: str
    width: float  # mm of wall from corner to corner of the photo
    roll: float  # degrees
    light: float  # brightness of the white paper
    sides: Point | None  # stops that the left is brighter than the right, and the top than the bottom
    stand: Stand | None
    glass: float = 0.0  # true focal length of the lens in mm, which digital zoom does not change, or 0
    digital: float = 0.0  # digital zoom as the file counts it, or 0 if it does not say


def zoomed(path: Path) -> tuple[float, float]:
    """The true focal length and the digital zoom that a file names, each 0 without one."""
    try:
        found = tags(path)
        # In EXIF, a digital zoom of 0 means that none was used.
        return number(found.get(37386)), (number(found[41988]) or 1.0) if 41988 in found else 0.0
    except OSError, SyntaxError, TypeError, ValueError, ZeroDivisionError:
        return 0.0, 0.0


def brighter(raw: Floats, whole: Found) -> Point:
    """How many stops the left is brighter than the right, and the top than the bottom. A lens darkens
    all sides alike, so the rest is the light."""
    corner, scale, _ = sharpness.layout(raw, whole)
    a, b, c, d = (float(np.median(faults.paper(raw, corner[name], scale))) for name in faults.CORNERS)
    return float(np.log2((a + c) / (b + d))), float(np.log2((a + b) / (c + d)))


def look(path: Path) -> Seen | None:
    """The setup of one photo, or None if the chart was not found or the file cannot be read."""
    kind = "RAW" if path.suffix.lower() in RAW else "finished"
    try:
        raw = photos.load(path) if kind == "RAW" else photos.finished(path)
        time = str(tags(path).get(36867) or "").strip("\0 ")
        bits = settings.depth(path)[0] if kind == "finished" else 0
    except Exception:  # Broken files fail in many ways, and `measure` names each one.
        return None
    green = faults.planes(raw)[1]
    middle = chart.locate_middle(green)
    if middle is None:
        return None
    corner, scale, along = sharpness.layout(raw, middle)
    whole = outer(raw, middle)
    if whole is not None and not photos.complete(raw, whole):
        whole = None
    focal, _, _, shot = lens(path)
    glass, digital = zoomed(path)
    return Seen(
        path=path,
        kind=kind,
        megapixels=raw.size / 1e6,
        bits=bits,
        focal=focal,
        shot=shot,
        time=time,
        width=float(np.hypot(*raw.shape)) / scale,
        roll=float(np.degrees(np.arctan2(along[1], along[0]))),
        light=float(np.median(faults.paper(raw, corner["centre"], scale))),
        sides=brighter(raw, whole) if whole is not None else None,
        stand=stand(raw, middle, whole),
        glass=glass,
        digital=digital,
    )
