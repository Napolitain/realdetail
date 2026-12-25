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
  is right within a factor of about three for one camera, and better for the median of several. Changes
  seen by one camera are right within some percent.
"""

import functools
import json
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import cast

import numpy as np

from realdetail import chart, light, sessions, settings
from realdetail.cameras import DIAGONAL, huge, known_cameras, lux_of, pool, series, typed_light, workers
from realdetail.fair import ANGLED, AWAY, Placement
from realdetail.light import CLIPPED, lux, middle
from realdetail.photos import FINISHED, RAW
from realdetail.remember import known
from realdetail.shapes import Point
from realdetail.stance import Seen, look

DIM = 0.05  # brightness of white paper
MISREAD = 1.5  # times the distance that a file may suggest
SLOW = 1 / 20  # seconds; slower photos were blurred by small shakes
TURNED = 1.0  # degrees between a camera and the others
LENS = 1.0  # degrees that a lens can add if only the middle sheet is in view
CROPPED = 0.25  # of the distance: this far off, a photo was cropped instead of taken from nearer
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
class Lit:
    """One light, and who took photos in it. Photos of different groups are never compared."""

    group: str
    lux: int | None
    typed: float | None  # what light.json says
    sure: bool
    cameras: list[str]


@dataclass
class Placed:
    """One session: what a camera took from being put in place until it was moved."""

    camera: str
    start: str
    end: str
    photos: list[str]
    lux: int | None
    light: int  # its place in the list of lights
    group: str
    why: str  # it is not the same session as the one before


@dataclass
class Setup:
    """How a test was set up, as far as its photos tell."""

    distance: float
    distance_seen: list[float]
    times: list[str]
    lights: list[Lit]
    sessions: list[Placed]
    photos: dict[str, Placement]
    lenses: dict[str, float]  # how many times too bright each lens says it is
    steps: list[Step]
    doubts: list[str]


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


def steps(seen: Sequence[Seen], folder: Path, distance: float, size: float, lights: Mapping[Path, str]) -> list[Step]:
    """Photos of the same camera, series, light, format and zoom together."""
    groups: dict[tuple[str, str, str, str, int], list[list[Seen]]] = defaultdict(list)
    for one in sorted(seen, key=lambda one: one.width):
        camera = one.path.relative_to(folder).parts[0]
        alike = groups[camera, series(one.path, folder), lights[one.path], one.kind, round(one.megapixels)]
        if alike and one.width / alike[-1][0].width < 1.05:
            alike[-1].append(one)
        else:
            alike.append([one])
    return [
        step(camera, name, group, distance, size)
        for (camera, name, _, _, _), several in sorted(groups.items())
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


def misread(one: Seen, distance: float, size: float) -> bool:
    """Whether something else was taken for the middle sheet: the photo seems far wider than its file says."""
    return one.focal * one.width * size / DIAGONAL > MISREAD * distance


def placed(
    named: Sequence[tuple[str, Seen]],
    folder: Path,
    typed: Mapping[str, float | str],
    known_errors: Mapping[str, float],
    fixed: Collection[str],
    merged: Collection[str] = (),
) -> tuple[list[Placed], list[Lit]]:
    """The sessions of all cameras, and the different lights they were taken in. Those in `merged` do not
    decide how bright a light was, unless there are no others."""
    apart: dict[tuple[str, str], list[Seen]] = defaultdict(list)
    for camera, one in named:
        said = lux_of(one.path.relative_to(folder), typed)
        apart[camera, light.named(said) if isinstance(said, str) else ""].append(one)
    found = [
        (camera, session, chosen)
        for (camera, chosen), some in apart.items()
        for session in sessions.sessions(some, camera in fixed)
    ]
    levels = [light.level(camera, session.photos, known_errors) for camera, session, _ in found]
    # What the person chose comes first, and the photos decide about the rest.
    numbers = light.alike([None if chosen else level for (_, _, chosen), level in zip(found, levels, strict=True)])
    keys = [(chosen, number) for (_, _, chosen), number in zip(found, numbers, strict=True)]
    lights = []
    names = {}
    order = sorted(set(keys))
    for number in order:
        some = [at for at, other in enumerate(keys) if other == number]
        some = [at for at in some if found[at][0] not in merged] or some
        about = light.typical((found[at][0], levels[at]) for at in some)
        paths = [one.path.relative_to(folder) for at in some for one in found[at][1].photos]
        said = middle(value for path in paths if not isinstance(value := lux_of(path, typed), str))
        names[number], sure = (number[0], True) if number[0] else light.group(about, said)
        cameras = sorted({found[at][0] for at in some})
        lights.append(Lit(names[number], None if about is None else round(about), said, sure, cameras))
    places = [
        Placed(
            camera=camera,
            start=session.photos[0].time,
            end=session.photos[-1].time,
            photos=[str(one.path.relative_to(folder)) for one in session.photos],
            lux=None if level is None else round(level),
            light=order.index(number),
            group=names[number],
            why=session.why,
        )
        for (camera, session, _), level, number in zip(found, levels, keys, strict=True)
    ]
    return places, lights


def placements(
    places: Sequence[Placed], seen: Sequence[Seen], folder: Path, distance: float, size: float
) -> dict[str, Placement]:
    """How well each photo was placed. A photo that does not tell its angle gets that of its session."""
    by_path = {str(one.path.relative_to(folder)): one for one in seen}
    found = {}
    for place in places:
        photos = [by_path[path] for path in place.photos]
        rows = [step("", "", [one], distance, size) for one in photos]
        angles = [
            None if row.sideways is None or row.upright is None else max(abs(row.sideways), abs(row.upright))
            for row in rows
        ]
        far = distances([("", one) for one in photos], size).get("")
        away = None if far is None else abs(far / distance - 1)
        for path, angle in zip(place.photos, angles, strict=True):
            found[path] = Placement(
                group=place.group,
                lux=place.lux,
                angle=middle(angles) if angle is None else angle,
                away=None if away is None or away > CROPPED else round(away, 3),
            )
    return found


def light_doubts(lights: Sequence[Lit], known_errors: Mapping[str, float]) -> list[str]:
    """What is unsure about the light."""
    found = []
    for one in lights:
        if not one.sure:
            found.append(f"{one.group}: in no group, so it is compared with nothing else. Write the lux in light.json")
        elif one.typed is not None and one.lux is not None and not 1 / 3 < one.typed / one.lux < 3:
            found.append(f"light.json says {one.typed:g} lux, but it looks like {one.lux} lux")
        if len(one.cameras) < light.ENOUGH_CAMERAS and not known_errors:
            found.append(f"{one.group}: only from {' and '.join(one.cameras)}, so it can be wrong by a factor of 3")
    return found


def work_out(
    seen: Sequence[Seen],
    folder: Path,
    distance: float,
    size: float,
    typed: Mapping[str, float | str],
    known_errors: Mapping[str, float] | None = None,
    fixed: Collection[str] = (),
    merged: Collection[str] = (),
) -> Setup:
    """The whole setup, from what each photo tells. `known_errors` of lenses come from an earlier test.
    Cameras in `merged` repeat others with photos made of several, so they do not count for typical values."""
    errors = known_errors or {}
    wrong = [one for one in seen if misread(one, distance, size)]
    seen = [one for one in seen if not misread(one, distance, size)]
    named = [(one.path.relative_to(folder).parts[0], one) for one in seen]
    places, lights = placed(named, folder, typed, errors, fixed, merged)
    single = [(camera, one) for camera, one in named if camera not in merged] or named
    groups = {folder / path: place.group for place in places for path in place.photos}
    lit_by = {folder / path: place.light for place in places for path in place.photos}
    rows = steps(seen, folder, distance, size, groups)
    counted = [row for row in rows if row.camera not in merged]
    angled = [
        (row.sideways, row.upright) for row in counted or rows if row.sideways is not None and row.upright is not None
    ]
    usual = (middle(at[0] for at in angled) or 0.0, middle(at[1] for at in angled) or 0.0)
    far = distances(single, size)
    typical = middle(far.values())
    problems = light_doubts(lights, errors)
    if typical is not None and abs(typical / distance - 1) > AWAY:
        problems.append(f"the distance is given as {distance:g} mm, but looks like {typical:.0f} mm")
    problems += [
        f"{camera}: its files suggest {value:.0f} mm, but those of all cameras {typical:.0f} mm"
        for camera, value in far.items()
        if typical is not None and abs(value / typical - 1) > AWAY
    ]
    about = [light_changes([(c, one) for c, one in named if lit_by[one.path] == at]) for at in range(len(lights))]
    about.append(formats(counted))
    problems += [f"{camera}: {why}" for some in about for camera, all_of in some.items() for why in all_of]
    problems += together(counted, usual)
    if wrong:
        some = ", ".join(sorted({f"{one.path.relative_to(folder).parts[0]} at {one.focal:g} mm" for one in wrong}))
        problems.append(f"{some}: the middle sheet is not all in view, so these photos are left out here")
    usable = [lit for lit in lights if lit.lux is not None]
    learnt = {}
    # Only one light with several cameras tells how far each of them is off.
    if len(usable) == 1 and usable[0].lux is not None and len(usable[0].cameras) >= light.ENOUGH_CAMERAS:
        learnt = light.corrections(single, usable[0].lux)
    return Setup(
        distance=distance,
        distance_seen=[round(at) for at in spread(far.values())],
        times=sorted(one.time for one in seen if one.time)[:: max(sum(bool(one.time) for one in seen) - 1, 1)],
        lights=lights,
        sessions=places,
        photos=placements(places, seen, folder, distance, size),
        lenses=learnt,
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


def sensitivity(iso: float) -> str:
    """The ISO, which some old cameras do not write where others do."""
    return f"{iso:g}" if iso else "N/A"


def speed(seconds: float) -> str:
    return f"1/{1 / seconds:.0f}" if 0 < seconds < 0.4 else f"{seconds:g}"


def document(setup: Setup) -> str:
    """setup.md."""
    lines = ["# Setup of this test, worked out from its photos", ""]
    for one in setup.lights:
        about = "unknown" if one.lux is None else f"about {one.lux} lux"
        said = f"; light.json says {one.typed:g}" if one.typed is not None else ""
        lines.append(f"- Light: {about}, from {len(one.cameras)} cameras{said}. Group: {one.group}.")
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
        "## Sessions",
        "",
        "From when a camera was put in place until it was moved, or the light changed.",
        "",
        "| Camera | From | To | Photos | Lux | Group | New because |",
        "|---" * 7 + "|",
    ]
    for place in setup.sessions:
        about = "-" if place.lux is None else str(place.lux)
        cells = [place.camera, place.start, place.end, len(place.photos), about, place.group, place.why or "-"]
        lines.append(f"| {' | '.join(map(str, cells))} |")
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
            shown(row.iso, sensitivity),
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
    alone = [path for path in files if huge(path)]
    large = [path for path in files if path not in alone and path.suffix.lower() in FINISHED and workers([path]) < 4]
    found: list[Seen | None] = []
    for some, count in ((alone, 1), (large, 2), ([path for path in files if path not in [*alone, *large]], 5)):
        if some:
            with pool(count) as several:
                found += several.map(functools.partial(known, "setup", look), some)
    return [one for one in found if one is not None]


def lens_errors(earlier: Path | None) -> dict[str, float]:
    """How far the lenses were off in an earlier test, from its setup.json."""
    if earlier is None:
        return {}
    kept = cast("dict[str, dict[str, float]]", json.loads((earlier / "setup.json").read_text()))
    return kept.get("lenses", {})


def write(folder: Path, distance: float, paper: str, earlier: Path | None = None) -> Setup | None:
    """Writes setup.md and setup.json for a folder of photos, or nothing if no photo shows the chart.

    The light seen by a single camera is much more exact with an `earlier` test of several cameras.
    """
    size = chart.PAPERS[paper].size
    typed = typed_light(folder)
    files = [path for path in sorted(folder.rglob("*")) if path.suffix.lower() in RAW | FINISHED]
    seen = read(files)
    if not seen:
        return None
    cameras = known_cameras(folder)
    fixed = [name for name, about in cameras.items() if isinstance(about.get("lenses"), list)]
    merged = [name for name, about in cameras.items() if about.get("merged", 0) > 0]
    setup = work_out(seen, folder, distance, size, typed, lens_errors(earlier), fixed, merged)
    (folder / "setup.md").write_text(document(setup))
    (folder / "setup.json").write_text(json.dumps(asdict(setup), indent=4) + "\n")
    return setup
