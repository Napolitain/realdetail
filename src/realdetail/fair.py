"""Chooses which photos count: those taken from the best place, never those that look best.

A camera that stood aside or nearer than the others can look sharper or softer than it is. So the angle
and the distance alone decide, before anyone looks at the detail. Badly placed photos count only if a
camera has no others.
"""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

ANGLED = 3.0  # degrees from straight in front
AWAY = 0.08  # of the distance
ALIKE = 1 / 3  # of these limits, which is 1 degree: photos this close to the best one count too


@dataclass
class Placement:
    """The light on the wall, and how well a camera was placed for one photo."""

    group: str  # of light
    lux: float | None = None
    angle: float | None = None  # degrees from straight in front
    away: float | None = None  # part of the distance that it was too near or far


def error(place: Placement) -> float:
    """How badly a camera was placed: 0 is right, and over 1 is too far off for a fair comparison.

    An unknown angle is no better than the limit. An unknown distance says nothing.
    """
    angle = ANGLED if place.angle is None else place.angle
    return max(angle / ANGLED, (place.away or 0.0) / AWAY)


def best(errors: Sequence[float]) -> list[int]:
    """Which ones count: the best placed, and all that are nearly as good."""
    return [at for at, value in enumerate(errors) if value <= min(errors) + ALIKE + 1e-9]


def typical(errors: Sequence[float]) -> float:
    return round(float(np.median(errors)), 3)
