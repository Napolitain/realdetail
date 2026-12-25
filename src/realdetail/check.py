"""Tells from one photo, before a series starts, whether distance, angle, aim and light are right.

It is taken at the longest zoom of the plan. There, pointing a little wrong shows most, and the
middle sheet alone gives the angle.
"""

import json
import math
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from realdetail import conditions
from realdetail.cameras import DIAGONAL
from realdetail.conditions import AWAY, CLIPPED, DRIFT
from realdetail.stance import Seen

BESIDE = 50  # mm that the camera may stand beside the disc, or above or below it
POINTED = 1.0  # degrees that it may point beside the disc
ROLLED = 2.0  # degrees: from here on, the slanted edges of the chart can come out straight
ZOOMED = 0.12  # how far the focal length in a file may be from the plan, to trust it for the distance
NOMINAL = 0.05  # how far a focal length that a maker names may be from the truth, besides rounding to whole mm
MEASURED = 0.01  # the same for a lens that was measured at a taped distance, at the same digital zoom
ENLARGED = 0.04  # and at another digital zoom: between their buttons, phones were up to 4% off
SAME = 0.01  # between two names of one lens, or of one digital zoom
FACTOR = 3  # between lux from exposure and the truth: one lamp gave 24 to 261 with the lenses of five cameras
OTHER = 4  # times more or less light is another test
MOVED = 0.01  # of the distance, compared with the first session
TURNED = 1.0  # degrees, compared with the first session


@dataclass
class Lens:
    """One real lens of a camera, measured once with a chart at a taped distance."""

    glass: float = 0.0  # its true focal length in mm, as the files name it
    shows: float = 0.0  # 35 mm equivalent that the chart showed
    digital: float = 0.0  # digital zoom that the file of that photo named


@dataclass
class Spot:
    """Where a camera stands, and the light. Lengths in mm, angles in degrees."""

    width: float  # mm of wall from corner to corner of the photo
    zoom: float  # that this is at the distance of the plan
    distance: float | None  # from the focal length in the file
    lux: float | None
    paper: float  # brightness of white paper
    roll: float
    sideways: float | None = None
    upright: float | None = None
    unsure: float | None = None
    right: float | None = None
    below: float | None = None
    vague: float = NOMINAL  # how far the distance may be from the truth, as a part of it


def measured(one: Seen, lenses: Sequence[Lens], zoom: float) -> tuple[float, float] | None:
    """The 35 mm equivalent of a photo from its measured lens, and how far it may be off as a part of it, or
    None if that is not known.

    Only the change of the digital zoom counts, because some phones count it from their main camera and not
    from each lens. One phone does either, depending on the mode, and a file can leave a crop out. So the
    result has to be near `zoom`, the 35 mm equivalent that is expected.
    """
    if not (one.glass and one.digital):
        return None
    mine = [lens for lens in lenses if abs(one.glass / lens.glass - 1) < SAME]
    lens = min(mine, key=lambda lens: abs(math.log(one.digital / lens.digital)), default=None)
    if lens is None:
        return None
    change = one.digital / lens.digital
    found = lens.shows * change
    if abs(found / zoom - 1) >= ZOOMED:
        return None
    return found, MEASURED if abs(change - 1) < SAME else ENLARGED


def spot(one: Seen, light: Seen, zoom: float, distance: float, size: float, lenses: Sequence[Lens] = ()) -> Spot:
    """Where the camera stood for one photo. `light` is the same photo, as RAW if there is one."""
    row = conditions.step("", "", [one], distance, size)
    # A cropped photo often names the focal length of the whole lens, which says nothing here.
    known = measured(one, lenses, zoom)
    focal, vague = known or (one.focal, NOMINAL + 0.5 / zoom)
    trusted = focal > 0 and abs(focal / zoom - 1) < ZOOMED
    return Spot(
        width=one.width * size,
        zoom=row.zoom,
        distance=focal * one.width * size / DIAGONAL if trusted else None,
        lux=conditions.lux(light),
        paper=one.light,
        roll=one_digit(one.roll),
        sideways=row.sideways,
        upright=row.upright,
        unsure=row.unsure,
        right=row.right,
        below=row.below,
        vague=vague,
    )


def one_digit(value: float) -> float:
    return round(value, 1) + 0.0


def announced(here: Spot, distance: float, zoom: float) -> list[str]:
    """What the photo says about the setup, for the person."""
    if here.distance is None:
        lines = [f"distance: not known, because the file does not name a focal length near {zoom:g} mm"]
    else:
        lines = [f"distance: about {here.distance:.0f} mm, within {here.vague:.0%} (the plan says {distance:g} mm)"]
    if here.sideways is None or here.upright is None or here.unsure is None:
        lines.append("angle: not known, because too little of the middle sheet is clear")
    else:
        lines.append(
            f"angle: {here.sideways:+.1f} degrees sideways and {here.upright:+.1f} up or down, "
            f"±{max(here.unsure, 0.1):.1f}; rolled by {here.roll:+.1f}"
        )
    if here.right is not None and here.below is not None:
        across, down = "right" if here.right > 0 else "left", "below" if here.below > 0 else "above"
        lines.append(f"place: {abs(here.right) / 10:.0f} cm {across} and {abs(here.below) / 10:.0f} cm {down} the disc")
    if here.lux is None:
        lines.append("light: not known, because the exposure is not in the file or the paper is too bright")
    else:
        lines.append(f"light: about {here.lux:.0f} lux, within a factor of {FACTOR}")
    return lines


def leeway(here: Spot, distance: float) -> float:
    """How many mm a camera may stand beside the disc. Its place is not known better than its angle."""
    return max(BESIDE, distance * math.tan(math.radians(here.unsure or 0)))


def beside(here: Spot, distance: float) -> tuple[float, float] | None:
    """Degrees that the camera points beside the disc, to the right and below, or None if not known."""
    if here.right is None or here.below is None or here.sideways is None or here.upright is None:
        return None
    pairs = ((here.right, here.sideways), (here.below, here.upright))
    across, down = (math.degrees(math.atan2(off, distance)) + angle for off, angle in pairs)
    return across, down


def move(here: Spot, distance: float) -> str:
    """How to put the camera straight in front of the disc, or nothing if it is.

    The place comes first: turning a camera that stands aside only makes it look at the disc at an angle.
    """
    points = beside(here, distance)
    if points is None or here.right is None or here.below is None:
        return ""
    limit = leeway(here, distance)
    sides = ((here.right, "left", "right"), (here.below, "up", "down"))
    ways = [f"{abs(off) / 10:.0f} cm {back if off > 0 else on}" for off, back, on in sides if abs(off) > limit]
    if ways:
        return f"it is not in front of the disc: move the camera {' and '.join(ways)}, and point it at the disc again"
    turns = [
        f"{abs(off):.1f} degrees {back if off > 0 else on}"
        for off, back, on in zip(points, ("left", "up"), ("right", "down"), strict=True)
        if abs(off) > POINTED
    ]
    return f"it does not point at the disc: turn the camera {' and '.join(turns)}, without moving it" if turns else ""


def allowed(here: Spot, limit: float) -> float:
    """How far off the distance may be before the camera has to move, as a part of it. A difference that the
    focal length in the file can explain is no reason to move it."""
    return max(limit, here.vague)


def wrong(here: Spot, distance: float, zoom: float, lux: float | None) -> list[str]:
    """What should be put right before the series."""
    found = []
    if here.distance is None and abs(here.zoom / zoom - 1) > ZOOMED:
        seen = f"the photo looks like {here.zoom:.0f} mm instead of {zoom:g} mm"
        found.append(f"{seen}: set the zoom, or the distance if the zoom is right")
    if here.distance is not None and abs(here.distance / distance - 1) > allowed(here, AWAY):
        found.append(f"the camera is about {here.distance:.0f} mm away instead of {distance:g} mm")
    if way := move(here, here.distance or distance):
        found.append(way)
    if abs(here.roll) > ROLLED:
        found.append(f"it is rolled by {here.roll:+.1f} degrees: level it")
    if here.paper >= CLIPPED:
        found.append("white paper is too bright: lower the exposure")
    if lux is not None and here.lux is not None and not 1 / OTHER <= here.lux / lux <= OTHER:
        found.append(f"the light looks like {here.lux:.0f} lux instead of {lux:g}")
    return found


def compared(now: Spot, first: Spot) -> list[str]:
    """What differs from the first check of the same camera at the same zoom. This is much more exact
    than the values themselves, because the errors of a camera stay the same."""
    found = []
    if abs(now.width / first.width - 1) > MOVED:
        change = now.width / first.width - 1
        found.append(f"{abs(change):.1%} {'further away' if change > 0 else 'closer'}")
    for name, new, old in (("sideways", now.sideways, first.sideways), ("up or down", now.upright, first.upright)):
        if new is not None and old is not None and abs(new - old) > TURNED:
            found.append(f"turned by {new - old:+.1f} degrees {name}")
    if now.lux is not None and first.lux is not None and abs(now.lux / first.lux - 1) > DRIFT:
        found.append(f"{now.lux / first.lux - 1:+.0%} light")
    return found


def remembered(file: Path, name: str, now: Spot) -> list[str]:
    """What differs from the first check under this name, which is kept in a file."""
    known = json.loads(file.read_text()) if file.exists() else {}
    if name in known:
        return compared(now, Spot(**known[name]))
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(known | {name: asdict(now)}, indent=4) + "\n")
    return []
