"""How bright the wall was, from the exposure of the photos, and which tests can be compared.

Makers rate ISO differently, so one camera can be wrong by a factor of three, but always in the same way.
The median of several cameras is much better. `corrections` keeps how far each lens is from that median,
so that a later test with a single camera can use it.
"""

import itertools
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence

import numpy as np

from realdetail.stance import Seen

PAPER = 0.85  # part of the light that white paper gives back
# Luminance in cd/m2 = this x brightness x aperture2 / (seconds x ISO), from the ISO 12232 definitions:
# RAW files are full at 78 / ISO lux seconds, and finished photos show 10 / ISO as 18% grey.
BRIGHT = {"RAW": 78 / 0.65, "finished": 10 / 0.65 / 0.18}
CLIPPED = 0.95  # brightness of white paper
GROUPS = ((5, 10), (50, 150), (1000, 100_000))  # lux; only photos of one group are compared
APART = 2.5  # times more light than the next darker session: another light
ENOUGH_CAMERAS = 3  # for a median that can correct single cameras


def lux(one: Seen) -> float | None:
    """The light on the wall, or None if the exposure is unknown or the paper is clipped."""
    shot = one.shot
    if not (shot["seconds"] and shot["aperture"] and shot["iso"]) or not 0 < one.light < CLIPPED:
        return None
    luminance = BRIGHT[one.kind] * one.light * shot["aperture"] ** 2 / (shot["seconds"] * shot["iso"])
    return float(np.pi * luminance / PAPER)


def middle(values: Iterable[float | None]) -> float | None:
    """The median of the known values."""
    found = [value for value in values if value is not None]
    return float(np.median(found)) if found else None


def lens(camera: str, one: Seen) -> str:
    """What always has the same error. The lenses of a phone differ in aperture."""
    return f"{camera} {one.kind} f/{one.shot['aperture']:g}"


def level(camera: str, photos: Sequence[Seen], known: Mapping[str, float]) -> float | None:
    """The light of one session. Corrected lenses count first, then RAW files, then all others,
    because the contrast curve of finished photos is unknown."""
    sure: dict[str, list[float]] = defaultdict(list)
    raw: dict[str, list[float]] = defaultdict(list)
    rest: dict[str, list[float]] = defaultdict(list)
    for one in photos:
        value, name = lux(one), lens(camera, one)
        if value is not None:
            some = sure if name in known else raw if one.kind == "RAW" else rest
            some[name].append(value / known.get(name, 1.0))
    # Each lens counts once, however many photos it took.
    return middle(middle(values) for values in (sure or raw or rest).values())


def alike(levels: Sequence[float | None]) -> list[int]:
    """Numbers the lights from dark to bright, one number for each session; unknown light is -1."""
    known = sorted(value for value in levels if value is not None)
    starts = [b for a, b in itertools.pairwise(known) if b / a > APART]
    return [-1 if value is None else sum(value >= start for start in starts) for value in levels]


def typical(levels: Iterable[tuple[str, float | None]]) -> float | None:
    """The median of the cameras, each of which counts once."""
    cameras: dict[str, list[float | None]] = defaultdict(list)
    for camera, value in levels:
        cameras[camera].append(value)
    return middle(middle(values) for values in cameras.values())


def corrections(photos: Iterable[tuple[str, Seen]], about: float) -> dict[str, float]:
    """How many times too bright each lens says it is, compared with the median of all cameras."""
    values: dict[str, list[float | None]] = defaultdict(list)
    for camera, one in photos:
        values[lens(camera, one)].append(lux(one))
    found = {name: middle(some) for name, some in values.items()}
    return {name: round(value / about, 3) for name, value in sorted(found.items()) if value is not None}


def named(text: str) -> str:
    """The group that the person means, such as "50-150"."""
    plain = "".join(text.lower().replace("lux", "").replace("\N{EN DASH}", "-").replace(",", "").split())
    for low, high in GROUPS:
        if plain == f"{low}-{high}":
            return f"{low}-{high} lux"
    raise ValueError(f"light.json: {text} is none of {', '.join(f'{low}-{high} lux' for low, high in GROUPS)}")


def within(value: float) -> str | None:
    """The name of the group that holds this light, or None between groups."""
    return next((f"{low}-{high} lux" for low, high in GROUPS if low <= value <= high), None)


def group(about: float | None, typed: float | None) -> tuple[str, bool]:
    """The group of a light, and whether that is sure. Between groups, what the person typed decides."""
    if about is not None and (name := within(about)) is not None:
        return name, True
    if typed is not None and (name := within(typed)) is not None:
        return name, True
    return ("unknown light" if about is None else f"about {float(f'{about:.1g}'):g} lux"), False
