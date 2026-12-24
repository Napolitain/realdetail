"""Works out from finished photos how a test was set up, so that it can be judged and repeated.

Writes setup.md and setup.json into the folder of a test: the light, the distance, where each camera
stood and how it pointed, its settings, and what may have been wrong. All of it comes from the photos,
so it also works for tests from before there were test plans.

How far each value can be trusted:

- Position and angle come from how much smaller the far side of the chart looks. With all five
  sheets in view, it agrees between zooms within some tenths of a degree. Sheets that hang some mm off
  add up to a degree, the same for all cameras. Zoomed photos show only the middle sheet, and are usually
  right within a degree, because each lens bends it differently. One phone lens was two degrees off.
- Distance comes from the focal length in the file and the part of the wall that is visible. Makers
  round focal lengths, so it is right within about 5%. `width` in the table has no such error.
- Light comes from the exposure and the brightness of the paper. Makers rate ISO differently, so lux
  is right within a factor of about three, but changes seen by one camera are right within some percent.
"""

import functools
import json
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import cast

import numpy as np

from realdetail import chart, settings
from realdetail.cameras import DIAGONAL, known, series, workers
from realdetail.photos import FINISHED, RAW
from realdetail.shapes import Point
from realdetail.stance import Seen, look

PAPER = 0.85  # part of the light that white paper gives back
# Luminance in cd/m2 = this x brightness x aperture2 / (seconds x ISO), from the ISO 12232 definitions:
# RAW files are full at 78 / ISO lux seconds, and finished photos show 10 / ISO as 18% grey.
BRIGHT = {"RAW": 78 / 0.65, "finished": 10 / 0.65 / 0.18}
CLIPPED, DIM = 0.95, 0.05  # brightness of white paper
SLOW = 1 / 20  # seconds; slower photos were blurred by small shakes
TURNED = 1.0  # degrees between a camera and the others
LENS = 1.0  # degrees that a lens can add if only the middle sheet is in view
ANGLED = 3.0  # degrees from straight in front
AWAY = 0.08  # of the distance, between a camera and the others
UNEVEN = 0.3  # stops between two sides of the chart
DRIFT = 0.15  # change of the light seen by one camera
ENOUGH = 5  # photos of one step


@dataclass
class Step:
    """All photos of one camera at one zoom, for the table. Angles are in degrees, lengths in mm."""

    camera: str
    series: str
    kind: str
    files: str
    megapixels: int
    bits: int
    zoom: float
    width: int
    photos: int
    seconds: list[float]
    aperture: float
    iso: list[int]
    paper: float
    lux: float | None
    roll: float
    sideways: float | None = None
    upright: float | None = None
    unsure: float | None = None
    right: int | None = None
    below: int | None = None


@dataclass
class Setup:
    """How a test was set up, as far as its photos tell."""

    distance: float
    distance_seen: list[float]
    lux: list[float]
    times: list[str]
    steps: list[Step]
    doubts: list[str]


def lux(one: Seen) -> float | None:
    """The light on the wall, or None if the exposure is unknown or the paper is clipped."""
    shot = one.shot
    if not (shot["seconds"] and shot["aperture"] and shot["iso"]) or not 0 < one.light < CLIPPED:
        return None
    luminance = BRIGHT[one.kind] * one.light * shot["aperture"] ** 2 / (shot["seconds"] * shot["iso"])
    return float(np.pi * luminance / PAPER)


def distances(seen: Iterable[tuple[str, Seen]], size: float) -> dict[str, float]:
    """The distance in mm that the files of each camera suggest.

    Some files name the focal length of the lens although the photo was cropped, which looks nearer.
    So only the widest photo counts for each focal length that a camera names.
    """
    widest: dict[str, dict[int, float]] = defaultdict(dict)
    for camera, one in seen:
        if one.focal:
            far = one.focal * one.width * size / DIAGONAL
            widest[camera][round(one.focal)] = max(far, widest[camera].get(round(one.focal), 0))
    return {camera: float(np.median(list(by.values()))) for camera, by in widest.items()}


def middle(values: Iterable[float | None]) -> float | None:
    """The median of the known values."""
    found = [value for value in values if value is not None]
    return float(np.median(found)) if found else None


def step(camera: str, name: str, group: Sequence[Seen], distance: float, size: float) -> Step:
    """One line of the table. `distance` is in mm, and `size` how large the paper is, 1 for A4."""
    first = group[0]
    width = float(np.median([one.width for one in group])) * size
    times, isos = [one.shot["seconds"] for one in group], [one.shot["iso"] for one in group]
    row = Step(
        camera=camera,
        series=name,
        kind=first.kind,
        files=" ".join(sorted({one.path.suffix.lower().lstrip(".") for one in group})),
        megapixels=round(first.megapixels),
        bits=min(one.bits for one in group),
        zoom=round(DIAGONAL * distance / width, 1),
        width=round(width),
        photos=len(group),
        seconds=[min(times), max(times)],
        aperture=first.shot["aperture"],
        iso=[min(isos), max(isos)],
        paper=round(float(np.median([one.light for one in group])), 3),
        lux=middle(lux(one) for one in group),
        roll=round(float(np.median([one.roll for one in group])), 2),
    )
    stands = [one.stand for one in group if one.stand is not None]
    if stands:
        far = distance / size
        turn = np.median([one.turn for one in stands], axis=0) * far
        aim = np.median([one.aim for one in stands], axis=0)
        place = (aim - turn * far * (1 + float(turn @ aim) / far)) * size
        row.sideways, row.upright = (round(float(angle), 2) for angle in np.degrees(np.arcsin(np.clip(turn, -1, 1))))
        row.unsure = round(float(np.degrees(np.median([one.unsure for one in stands]) * far)), 2)
        if all(one.sides is None for one in group):
            row.unsure = max(row.unsure, LENS)
        row.right, row.below = round(float(place[0])), round(float(place[1]))
    return row


def steps(seen: Sequence[Seen], folder: Path, distance: float, size: float) -> list[Step]:
    """Photos of the same camera, series, format and zoom together."""
    groups: dict[tuple[str, str, str, int], list[list[Seen]]] = defaultdict(list)
    for one in sorted(seen, key=lambda one: one.width):
        camera = one.path.relative_to(folder).parts[0]
        alike = groups[camera, series(one.path, folder), one.kind, round(one.megapixels)]
        if alike and one.width / alike[-1][0].width < 1.05:
            alike[-1].append(one)
        else:
            alike.append([one])
    return [
        step(camera, name, group, distance, size)
        for (camera, name, _, _), several in sorted(groups.items())
        for group in several
    ]


def doubts(row: Step, usual: tuple[float, float]) -> list[str]:
    """What may have been wrong with one step. `usual` is the angle of the other cameras."""
    found = []
    if row.paper >= CLIPPED:
        found.append("white paper is clipped, so edges and light are wrong")
    elif row.paper < DIM:
        found.append("very dark, so noise costs detail")
    if row.seconds[1] > SLOW:
        found.append(f"slower than {speed(SLOW)} s, so small shakes can blur it")
    if row.sideways is not None and row.upright is not None:
        if max(abs(row.sideways), abs(row.upright)) > ANGLED:
            found.append(f"over {ANGLED:g} degrees from straight in front")
        elif max(abs(row.sideways - usual[0]), abs(row.upright - usual[1])) > max(TURNED, 2 * (row.unsure or 0)):
            found.append("turned compared with the other cameras")
    return found


def together(rows: Sequence[Step], usual: tuple[float, float]) -> list[str]:
    """The doubts of all steps, those with the same doubt on one line."""
    zooms: dict[tuple[str, str], list[float]] = defaultdict(list)
    for row in rows:
        for why in doubts(row, usual):
            zooms[f"{row.camera} {row.series}".strip(), why].append(row.zoom)
    found = [f"{name} at {', '.join(f'{at:g}' for at in sorted(at))} mm: {why}" for (name, why), at in zooms.items()]
    few = [row.photos for row in rows if row.photos < ENOUGH]
    if few:
        found.append(f"{len(few)} of {len(rows)} steps have fewer than {ENOUGH} photos, some only {min(few)}")
    return found


def formats(rows: Sequence[Step]) -> dict[str, list[str]]:
    """For each camera, which better file formats are missing."""
    found = {}
    for camera in dict.fromkeys(row.camera for row in rows):
        mine = [row for row in rows if row.camera == camera]
        best = max((row.bits for row in mine if set(row.files.split()) - {"jpg", "jpeg"}), default=0)
        kinds = [kind for kind, used in (("raw", any(row.kind == "RAW" for row in mine)), ("heif", best > 0)) if used]
        if better := settings.advice(kinds or ["jpeg"], best):
            found[camera] = [better]
    return found


def light_changes(seen: Sequence[tuple[str, Seen]]) -> dict[str, list[str]]:
    """Cameras that saw the light change, or fall unevenly. Each lens is only compared with itself."""
    same: dict[tuple[str, str, float], list[float]] = defaultdict(list)
    uneven: dict[str, list[Point]] = defaultdict(list)
    for camera, one in seen:
        value = lux(one)
        if value is not None and one.kind == "RAW":
            same[camera, one.kind, one.shot["aperture"]].append(value)
        if one.sides is not None:
            uneven[camera].append(one.sides)
    found: dict[str, list[str]] = defaultdict(list)
    for (camera, _, aperture), values in same.items():
        if max(values) / min(values) - 1 > DRIFT:
            found[camera].append(f"light or exposure at f/{aperture:g} varies by {max(values) / min(values) - 1:.0%}")
    for camera, sides in uneven.items():
        for side, names in zip(np.median(sides, axis=0), (("left", "right"), ("top", "bottom")), strict=True):
            if abs(side) > UNEVEN:
                found[camera].append(f"the {names[int(side < 0)]} is {abs(float(side)):.1f} stops brighter")
    return found


def lights_of(seen: Sequence[tuple[str, Seen]], kind: str) -> dict[str, float]:
    """The lux that each camera suggests with one kind of file."""
    values = {name: middle(lux(one) for camera, one in seen if camera == name and one.kind == kind) for name, _ in seen}
    return {name: value for name, value in values.items() if value is not None}


def work_out(seen: Sequence[Seen], folder: Path, distance: float, size: float, typed: dict[str, float]) -> Setup:
    """The whole setup, from what each photo tells."""
    named = [(one.path.relative_to(folder).parts[0], one) for one in seen]
    rows = steps(seen, folder, distance, size)
    angled = [(row.sideways, row.upright) for row in rows if row.sideways is not None and row.upright is not None]
    usual = (middle(at[0] for at in angled) or 0.0, middle(at[1] for at in angled) or 0.0)
    far = distances(named, size)
    # The contrast curve of finished photos is unknown, so they count only without any RAW file.
    lights = lights_of(named, "RAW") or lights_of(named, "finished")
    problems = together(rows, usual)
    about = [light_changes(named), formats(rows)]
    problems = [f"{camera}: {why}" for some in about for camera, all_of in some.items() for why in all_of] + problems
    typical = middle(far.values())
    problems = [
        f"{camera}: its files suggest {value:.0f} mm, but those of all cameras {typical:.0f} mm"
        for camera, value in far.items()
        if typical is not None and abs(value / typical - 1) > AWAY
    ] + problems
    seen_light = middle(lights.values())
    if typical is not None and abs(typical / distance - 1) > AWAY:
        problems.insert(0, f"the distance is given as {distance:g} mm, but looks like {typical:.0f} mm")
    if seen_light is not None and "" in typed and not 1 / 3 < typed[""] / seen_light < 3:
        problems.insert(0, f"light.json says {typed['']:g} lux, but it looks like {seen_light:.0f} lux")
    return Setup(
        distance=distance,
        distance_seen=[round(at) for at in spread(far.values())],
        lux=[round(at, 1) for at in spread(lights.values())],
        times=sorted(one.time for one in seen if one.time)[:: max(sum(bool(one.time) for one in seen) - 1, 1)],
        steps=rows,
        doubts=problems,
    )


def spread(values: Iterable[float]) -> list[float]:
    """Median, lowest and highest, or nothing."""
    found = list(values)
    return [float(np.median(found)), min(found), max(found)] if found else []


def shown(values: Sequence[float], form: Callable[[float], str]) -> str:
    """One value, or the lowest and highest."""
    return " to ".join(dict.fromkeys(form(value) for value in values))


def speed(seconds: float) -> str:
    return f"1/{1 / seconds:.0f}" if 0 < seconds < 0.4 else f"{seconds:g}"


def document(setup: Setup, typed: dict[str, float]) -> str:
    """setup.md."""
    lines = ["# Setup of this test, worked out from its photos", ""]
    if setup.lux:
        said = f", and light.json says {typed['']:g}" if "" in typed else ""
        lines.append("- Light: about {:.0f} lux; single cameras say {:.0f} to {:.0f}{}.".format(*setup.lux, said))
    if setup.distance_seen:
        lines.append(
            "- Distance: {:.0f} mm was given. The files suggest {:.0f} mm; single cameras {:.0f} to {:.0f}.".format(
                setup.distance, *setup.distance_seen
            )
        )
    if setup.times:
        lines.append(f"- Taken: {' to '.join(setup.times)}, by the clocks of the cameras.")
    lines += [
        "",
        "## To repeat it",
        "",
        "Choose the zoom so that the photo shows as much of the wall as in `Wall`, from corner to corner, and",
        "stand where `Right` and `Below` say, seen from the middle of the chart. Angles: how far the camera is",
        "turned to the right and down, and how far the photo is rolled.",
        "",
        "| Camera | Files | MP | Bits | mm | Wall, mm | s | f/ | ISO | Paper | Lux | Angles, ° | Right, below, mm |",
        "|---" * 13 + "|",
    ]
    for row in setup.steps:
        turned = f"{row.sideways:+.1f} {row.upright:+.1f} ±{row.unsure:.1f}, " if row.sideways is not None else ""
        cells = [
            f"{row.camera} {row.series} x{row.photos}",
            row.files,
            row.megapixels,
            row.bits or "-",
            f"{row.zoom:g}",
            row.width,
            shown(row.seconds, speed),
            f"{row.aperture:g}",
            shown(row.iso, "{:g}".format),
            f"{row.paper:.0%}",
            "-" if row.lux is None else f"{row.lux:.0f}",
            f"{turned}{row.roll:+.1f}",
            "-" if row.right is None else f"{row.right:+} {row.below:+}",
        ]
        lines.append(f"| {' | '.join(map(str, cells))} |")
    lines += ["", "## What may have been wrong", "", *(f"- {why}" for why in setup.doubts or ["Nothing was noticed."])]
    lines += [
        "",
        "## What photos do not tell",
        "",
        "- Lux within better than a factor of about three, and distance within better than about 5%. Measure both.",
        "- Which lamps were on, and their colour. Write that down, and keep daylight out.",
        "- Whether a camera is turned or the sheets hang some mm off, below about a degree.",
        "- Settings that files do not name, such as filters, scene modes and lens corrections.",
    ]
    return "\n".join([*lines, ""])


def read(files: Sequence[Path]) -> list[Seen]:
    """What each photo tells. Large finished photos need 4 GB of memory each, so few are read at once."""
    large = [path for path in files if path.suffix.lower() in FINISHED and workers([path]) < 4]
    found: list[Seen | None] = []
    for some, count in ((large, 2), ([path for path in files if path not in large], 5)):
        if some:
            with ProcessPoolExecutor(max_workers=count) as pool:
                found += pool.map(functools.partial(known, "setup", look), some)
    return [one for one in found if one is not None]


def write(folder: Path, distance: float, paper: str) -> Setup | None:
    """Writes setup.md and setup.json for a folder of photos, or nothing if no photo shows the chart."""
    size = chart.PAPERS[paper].size
    lamps = folder / "light.json"
    typed = cast("dict[str, float]", json.loads(lamps.read_text())) if lamps.exists() else {}
    files = [path for path in sorted(folder.rglob("*")) if path.suffix.lower() in RAW | FINISHED]
    seen = read(files)
    if not seen:
        return None
    setup = work_out(seen, folder, distance, size, typed)
    (folder / "setup.md").write_text(document(setup, typed))
    (folder / "setup.json").write_text(json.dumps(asdict(setup), indent=4) + "\n")
    return setup
