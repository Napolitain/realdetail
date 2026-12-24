"""Finds the sessions of a camera: everything it took from being put in place until it was moved.

On one tripod, a lens rolls by less than 0.1 degrees between photos, and even careful people put a
phone back about half a degree differently. Each lens is only compared with itself, because the lenses
of a phone are mounted up to a degree differently. A new light also starts a session.
"""

import itertools
from collections.abc import Sequence
from datetime import datetime
from typing import NamedTuple

import numpy as np

from realdetail.light import lux
from realdetail.stance import Seen

ROLLED = 0.25  # degrees, of one lens
TURNED = 0.7  # degrees, of one lens at one zoom
NEARER = {True: 0.01, False: 0.03}  # of the distance, if zooms are fixed; a zoom ring is set by hand
LIT = 2.0  # times more or less light


class Session(NamedTuple):
    """Photos from one place, and why it is not the same session as the one before."""

    photos: list[Seen]
    why: str


def when(one: Seen) -> float:
    """The time of a photo in seconds, or 0 if the file does not say."""
    try:
        return datetime.strptime(one.time, "%Y:%m:%d %H:%M:%S").timestamp()
    except ValueError:
        return 0.0


def same_view(a: Seen, b: Seen) -> bool:
    """Whether two photos of one lens have the same zoom and format."""
    return (a.kind, round(a.focal), round(a.megapixels)) == (b.kind, round(b.focal), round(b.megapixels)) and abs(
        a.width / b.width - 1
    ) < 0.05


def changed(before: Sequence[Seen], now: Seen, fixed: bool) -> str:
    """What differs from the photos `before` with the same lens, or nothing."""
    if abs(now.roll - float(np.median([one.roll for one in before]))) > ROLLED:
        return "rolled"
    same = [one for one in before if same_view(one, now)]
    if not same:
        return ""
    if abs(now.width / float(np.median([one.width for one in same])) - 1) > NEARER[fixed]:
        return "another distance"
    # All five sheets and the middle one alone give slightly different angles.
    turns = [one.stand.turn for one in same if one.stand is not None and (one.sides is None) == (now.sides is None)]
    if now.stand is not None and turns:
        turn = np.degrees(np.abs(np.array(now.stand.turn) - np.median(turns, axis=0)) * distance_of(now))
        if turn.max() > TURNED:
            return "turned"
    lights = [value for one in same if (value := lux(one)) is not None]
    light = lux(now)
    if light is not None and lights and not 1 / LIT < light / float(np.median(lights)) < LIT:
        return "another light"
    return ""


def distance_of(one: Seen) -> float:
    """Roughly how far the camera is, in mm on an A4 chart, for turning the depth of the wall into an angle."""
    return one.focal * one.width / 43.27 if one.focal else 2210


def sessions(photos: Sequence[Seen], fixed: bool) -> list[Session]:
    """The photos of one camera, split where it was moved. `fixed`: its zooms are not set by hand."""
    found = [Session([], "")]
    for one in sorted(photos, key=lambda one: (when(one), one.path)):
        current = found[-1].photos
        lens = [at for at, other in enumerate(current) if other.shot["aperture"] == one.shot["aperture"]]
        why = changed([current[at] for at in lens], one, fixed) if lens else ""
        if why:
            # Photos of other lenses since then cannot tell, so it was moved in the longest pause.
            later = [*current[lens[-1] :], one]
            pauses = [when(b) - when(a) for a, b in itertools.pairwise(later)]
            cut = lens[-1] + 1 + max(range(len(pauses)), key=lambda at: (pauses[at], at))
            found.append(Session(current[cut:], why))
            del current[cut:]
        found[-1].photos.append(one)
    return [session for session in found if session.photos]
