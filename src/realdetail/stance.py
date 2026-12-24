"""Reads from one chart photo how it was taken: position, angle, light and settings.

`conditions.py` puts the photos of a test together. Apart from it, so that changing what the report
says does not mean reading all photos again.
"""

from pathlib import Path
from typing import NamedTuple

import numpy as np

from realdetail import chart, faults, photos, settings, sharpness
from realdetail.cameras import lens
from realdetail.photos import RAW
from realdetail.raw import tags
from realdetail.shapes import Floats, Found, Point, Shot


class Stand(NamedTuple):
    """Where a camera stood, in parts of its distance. Multiply by the distance for mm."""

    turn: Point  # change of the distance for each mm to the right and down: the angle
    aim: Point  # mm from the middle of the chart to where the camera pointed
    unsure: float  # of `turn`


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


def stand(raw: Floats, whole: Found) -> Stand | None:
    """Position and direction of the camera, from the perspective of the five sheets."""
    fit = faults.perspective(raw, whole)
    if fit is None:
        return None
    wall = np.append(fit.view, 1.0).reshape(3, 3)
    try:
        depth = np.linalg.inv(wall)[2]
    except np.linalg.LinAlgError:
        return None
    turn = depth[:2] / depth[2] / 1000
    unsure = float(np.sqrt(max(fit.unsure[6, 6], fit.unsure[7, 7]))) / abs(float(fit.view[0])) / 1000
    aim = 1000 * wall[:2, 2]
    return Stand((float(turn[0]), float(turn[1])), (float(aim[0]), float(aim[1])), unsure)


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
    whole = chart.locate(green)
    full = photos.agrees(raw, middle, whole) and photos.complete(raw, whole)
    focal, _, _, shot = lens(path)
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
        sides=brighter(raw, whole) if full else None,
        stand=stand(raw, whole) if full else None,
    )
