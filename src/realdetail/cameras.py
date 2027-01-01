"""Compares cameras: one folder of chart photos for each gives report.html, report.md and all-values.csv.

FOLDER/names.json may describe the cameras, in the order of their colours:
{"folder of a camera": {"name": "...", "lenses": [24, 85], "changes lenses": true}}
{"folder of a phone": {"lenses": [35, 85], "megapixels": {"85": 200}}}
`lenses` are the real focal lengths of a phone, whose other photos are cropped, or "zoom" for a
camera with one real lens. On a camera that "changes lenses", each lens that its files name is measured on its own, and
chosen from a menu on the page. `megapixels` are those of the sensor behind a lens, if no photo of the test
has them all. A folder of photos that were merged from several, such as a Pixel Shift burst, is a camera of
its own with `"merged": 16`: it is marked on the page, and does not count for the light, the distance or the
headline. Cameras without photos are listed as still to come.
FOLDER/notes.md may hold remarks, one on each line starting with "- ". FOLDER/light.json may give
the light on the wall in lux, for everything or for some folders: {"": 80, "a
camera/jpeg-outside": 20000}. The name of a group instead of a number, such as "50-150 lux", decides
the group of light, whatever the photos say.

Changing this file keeps the remembered measurements, because photos.py does the measuring and does not import it.
"""

import csv
import functools
import json
import re
from collections import defaultdict
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import NamedTuple, cast

import numpy as np

from realdetail import chart, drawing, limits, page, photos, sharpness
from realdetail.fair import ALIKE, Placement, best, error
from realdetail.fair import typical as typical_error
from realdetail.photos import COLUMNS, CURVES, FINISHED, LINES, RAW, REAL, SECOND, SMALL, VALUES
from realdetail.raw import lens
from realdetail.remember import known
from realdetail.shapes import (
    Item,
    Known,
    Line,
    Measured,
    Noise,
    Pictured,
    Report,
    Row,
    Scored,
    Shot,
    Taken,
    Unmeasured,
    Values,
)

ROUND = re.compile(r"\d.*|round-\d+")  # folders that say when or at what zoom a photo was taken, not how
STABLE = 0.05  # rounds of a test may differ this much
DIAGONAL = limits.DIAGONAL
# A zoom means what it means on a phone: the diagonal of its 4:3 photo is that of a full-frame one. All photos are
# compared as 3:2, so the height is that of such a 4:3 photo after its top and bottom were cut off.
SHAPE = 3 / 2
ROUNDED = 0.005  # part of the height: so close to 3:2, whole pixels decide, and nothing is cut
HEIGHT = DIAGONAL * 4 / 5 / SHAPE  # mm
TALL = "mm of wall in height"
OWN = 0.08  # how far the zoom of a photo may be from that of a real lens, to be taken as its own
HUGE = 1.5e8  # pixels
LARGEST = 250_000_000  # pixels that are read without a warning; Pillow refuses files with twice as many
SAME = 1.0  # %, how far the two ways to measure the scale of a photo may be apart
# What gets finer in LW/PH if a photo shows more wall, and what gets coarser.
FINER = ("centre", "peaked", "finest", "texture", "real", "corners", "worst", "letters", "soft 30", "soft 10")
COARSER = ("halo", "fringes")


class Camera(Known, total=False):
    """One camera in names.json, with the sensors that its files do not tell."""

    megapixels: dict[str, float]
    merged: int  # photos behind each file, such as 16 with Pixel Shift; left out for ordinary photos


class Marked(Line):
    """One line of the page, and how many photos are behind each of its files, or 0."""

    merged: int


class Sensor(NamedTuple):
    """What a sensor holds behind one real lens."""

    rows: float
    tall: float  # mm of wall that they show


class Key(NamedTuple):
    """What photos of one row have in common."""

    cam: str
    kind: str
    megapixels: int
    focal: float
    series: str
    light: str


class Failure(NamedTuple):
    """A photo without values, its camera, and what went wrong."""

    camera: str
    path: Path
    problem: str


def series(path: Path, folder: Path) -> str:
    """Folders between the camera and the photo, such as jpeg-pro-mode, without numbers."""
    return " ".join(part for part in path.relative_to(folder).parts[1:-1] if not ROUND.fullmatch(part))


def focal_length(written: float, seen: float, lenses: Sequence[float] = ()) -> float:
    """What the file says if the photo agrees; some files leave out the camera's own zoom.

    `seen` depends on the exact distance, so it can be some percent wrong. Then it is the
    real lens in `lenses` that is almost the same, if there is one.
    """
    if abs(written / seen - 1) < 0.12:
        return written
    return next((mm for mm in lenses if abs(mm / seen - 1) < 0.04), seen)


def typed_light(folder: Path) -> dict[str, float | str]:
    """What the person wrote in light.json: lux, or the name of a group of light."""
    file = folder / "light.json"
    return cast("dict[str, float | str]", json.loads(file.read_text())) if file.exists() else {}


def lux_of[T](path: Path, light: Mapping[str, T]) -> T | None:
    """The light of the longest folder in `light` that holds the photo, or None."""
    fits = [folder for folder in light if not folder or path.is_relative_to(folder)]
    return light[max(fits, key=len)] if fits else None


def grouped(results: list[Item], distance: float) -> dict[Key, list[Item]]:
    """Photos with the same camera, lens, kind, size and focal length."""
    groups: dict[Key, list[Item]] = defaultdict(list)
    for item in sorted(results, key=lambda r: str(r["path"])):
        focal = focal_length(item["stated"], DIAGONAL * distance / item["seen"], item["lenses"])
        for key in groups:
            same = key[:3] == (item["cam"], item["kind"], round(item["megapixels"])) and key[4:] == (
                item["series"],
                item["place"].group,
            )
            if same and abs(focal / key[3] - 1) < 0.05:
                groups[key].append(item)
                break
        else:
            new = Key(item["cam"], item["kind"], round(item["megapixels"]), focal, item["series"], item["place"].group)
            groups[new].append(item)
    return groups


def allow_large() -> None:
    """Lets Pillow read merged photos, which it takes for an attack on the memory. Every process needs this."""
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = LARGEST


def pool(count: int) -> ProcessPoolExecutor:
    """Processes that measure photos of any size."""
    return ProcessPoolExecutor(max_workers=count, initializer=allow_large)


def huge(path: Path) -> bool:
    """Whether a photo needs so much memory that it must be measured alone: merged ones have over 200 megapixels."""
    if path.suffix.lower() in RAW:
        return path.stat().st_size > HUGE * 3
    from PIL import Image
    from pillow_heif import register_heif_opener

    register_heif_opener()
    allow_large()
    try:
        with Image.open(path) as image:
            return image.width * image.height > HUGE
    except OSError, Image.DecompressionBombError:
        return False


def workers(files: list[Path]) -> int:
    """How many photos to measure at once: large ones need several GB of memory each."""
    from PIL import Image
    from pillow_heif import register_heif_opener

    register_heif_opener()
    for path in files:
        try:
            if path.suffix.lower() in FINISHED:
                with Image.open(path) as image:
                    large = image.width * image.height > 3e7
            else:
                large = path.suffix.lower() == ".arw"
        except OSError:
            continue
        if large:
            return 2
    return 4


def report(folder: Path, distance: float, places: Mapping[str, Placement] | None = None) -> str:
    """Measures everything in `folder`, and writes report.html, report.md and all-values.csv there.

    `places` has the light and the place of each photo. Photos in different groups of light are never
    compared: they get rows of their own, and the page shows one group at a time.
    """
    names = known_cameras(folder)
    typed = typed_light(folder)
    files = [p for p in sorted(folder.rglob("*")) if p.suffix.lower() in RAW | FINISHED]
    if alone := [path for path in files if huge(path)]:
        with pool(1) as alone_in:
            list(alone_in.map(functools.partial(known, "measure", photos.measure), alone))
    # What was measured alone is remembered from here on.
    with pool(workers(files)) as several:
        measured = several.map(functools.partial(known, "measure", photos.measure), files)
        results = [trusted(result, folder, places) for result in measured]
        good = [
            described(result, folder, names, typed, places or {})
            for result in results
            if not isinstance(result, Unmeasured)
        ]
        groups = sorted(grouped(good, distance).items(), key=lambda g: (g[0][1], g[0][3] // 4, g[0][0], g[0][2]))
        fair = {key: [items[at] for at in best([error(item["place"]) for item in items])] for key, items in groups}
        noise: Callable[..., Noise | None] = functools.partial(known, "noise_of", photos.noise_of)
        pairs = {
            key: several.submit(noise, *(i["path"] for i in items[-2:]))
            for key, items in fair.items()
            if len(items) > 1 and items[-1]["values"]
        }
        grains = {key: job.result() for key, job in pairs.items()}
    rows = [row(key, fair[key], grains.get(key), distance) for key, _ in groups]
    behind = sensors(fair, names)
    for r, items in zip(rows, fair.values(), strict=True):
        r["values"]["sensor pixels"] = used(behind.get(lens_of(items[0])), r["tall"])
    for r, (_, items) in zip(rows, groups, strict=True):
        r["left"] = len(items) - r["photos"]
    problems = [failure for result in results if (failure := failed(result, folder)) is not None]
    for r in rows:
        merged = names.get(r["camera"], Camera()).get("merged", 0) > 0
        r["doubt"], r["limit"] = doubtful(r, merged), [n for n in SHARPNESS if at_limit(r, n)]
        r["aside"] = any(better_placed(other, r) for other in rows)
    write(folder, rows, problems, COLUMNS | REAL | second(rows) | limits.TITLES, names, distance)
    rows = [r for r in rows if r["values"]["centre"] is not None or r["values"]["real"] is not None]
    lights = sorted({r["light"] for r in rows}, key=lambda name: -sum(r["light"] == name for r in rows))
    texts = [document([r for r in rows if r["light"] == name], problems, folder, name) for name in lights]
    text = "\n".join(line for lines in texts or [document([], problems, folder, "")] for line in lines)
    (folder / "report.md").write_text(text)
    with (folder / "all-values.csv").open("w", newline="") as file:
        writer = csv.writer(file)
        columns = {n: t for n, t in VALUES.items() if n not in SECOND or n in second(rows)} | limits.TITLES
        start = [
            "camera",
            "lens",
            "series",
            "light",
            "kind",
            "megapixels",
            "focal",
            "tall",
            "photos",
            "spread",
            "scale",
        ]
        writer.writerow(
            [*start[:-4], TALL, "photos", "spread %", "px/mm", "seconds", "aperture", "iso", *columns.values()]
        )
        for r in rows:
            plain: dict[str, object] = dict(r)
            writer.writerow(
                [
                    *(plain[name] for name in start),
                    *exposure(r["shot"]),
                    *(r["values"].get(name) for name in columns),
                ]
            )
    return text


def exposure(shot: Shot) -> list[float | str]:
    """Seconds, aperture and ISO, which some old cameras do not write where others do."""
    return [shot["seconds"], shot["aperture"], shot["iso"] or "N/A"]


def trusted(
    result: Measured | Unmeasured, folder: Path, places: Mapping[str, Placement] | None
) -> Measured | Unmeasured:
    """The result, unless its scale is uncertain, or something else was taken for the middle sheet."""
    if not isinstance(result, Unmeasured) and abs(result["apart"] or 0) > SAME:
        return Unmeasured(result["path"], "how much of the wall it shows is uncertain: dots and squares disagree")
    if isinstance(result, Unmeasured) or places is None or str(result["path"].relative_to(folder)) in places:
        return result
    return Unmeasured(result["path"], "the middle sheet is not all in view")


def better_placed(other: Row, r: Row) -> bool:
    """Whether another row shows the same lens at the same zoom, and was placed clearly better."""
    same = all(other[name] == r[name] for name in ("cam", "kind", "light")) and (
        other["shot"]["aperture"] == r["shot"]["aperture"]
    )
    measured = other["values"].get("real") is not None or r["values"].get("real") is None
    return same and measured and abs(other["focal"] / r["focal"] - 1) < 0.05 and r["off"] > other["off"] + ALIKE


def unstable(items: Sequence[Taken], score: str) -> bool:
    """Whether the rounds of a test differ by more than STABLE: the camera changes its mind."""
    rounds: dict[str, list[float]] = defaultdict(list)
    for item in items:
        number = next((part for part in item["path"].parts if part.startswith("round-")), "")
        if value := item["values"].get(score) or 0.0:
            rounds[number].append(value)
    typical = [float(np.median(values)) for values in rounds.values()]
    return len(typical) > 1 and max(typical) / min(typical) - 1 > STABLE


def described(
    result: Measured,
    folder: Path,
    names: dict[str, Camera],
    typed: Mapping[str, float | str],
    places: Mapping[str, Placement],
) -> Item:
    """A measured photo, with what its file and its folders say."""
    path = result["path"]
    camera = path.relative_to(folder).parts[0]
    stated, glass, reach, shot = lens(path)
    about = names.get(camera, {})
    lenses = about.get("lenses")
    inside = path.relative_to(folder)
    place = places.get(str(inside)) or Placement("unknown light")
    said = lux_of(inside, typed)
    return {
        **result,
        "camera": camera,
        "series": series(path, folder),
        "stated": stated,
        "lens": glass,
        "reach": reach,
        "shot": shot,
        "lux": float(said) if isinstance(said, (int, float)) else place.lux,
        "place": place,
        "lenses": lenses if isinstance(lenses, list) else [],
        # On a camera that changes lenses, every lens is compared on its own.
        "cam": f"{camera} {glass or 'unknown lens'}" if about.get("changes lenses", False) else camera,
    }


def failed(result: Measured | Unmeasured, folder: Path) -> Failure | None:
    """What went wrong with a photo, or None."""
    path, problem = result if isinstance(result, Unmeasured) else (result["path"], result.get("problem"))
    return Failure(path.relative_to(folder).parts[0], path, problem) if problem is not None else None


def corner_views(items: Sequence[Pictured]) -> list[str] | None:
    """Close-ups of the outer sheets, only from a photo where all four were found.

    Elsewhere the calculated places miss the sheets, and show the wall or things in the room.
    """
    return next((item["corners"] for item in items if "corners" in item and "corners" in item["values"]), None)


def score_of(items: Sequence[Item]) -> str:
    """Small sheets, as in ultra-wide photos, give only real detail."""
    return "real" if all(item["values"].get("real") or 0.0 for item in items if item["values"]) else "centre"


def typical_of(items: Sequence[Item]) -> Item:
    """The photo in the middle."""
    score = score_of(items)
    scores = [value for item in items if (value := item["values"].get(score) or 0.0)] or [1.0]
    return min(items, key=lambda item: abs((item["values"].get(score) or 0) - np.median(scores)))


def as_wide(item: Item) -> tuple[Item, float]:
    """A photo that is taller than 3:2 without its top and bottom, and the part of its height that is left.

    LW/PH counts lines from top to bottom, so a taller photo has more of them from the same lens. Nothing is
    enlarged or measured again: the lines on each mm of wall stay the same.
    """
    wide = float(np.sqrt(item["seen"] ** 2 - item["tall"] ** 2))
    part = wide / SHAPE / item["tall"]
    if part > 1 - ROUNDED:
        return item, 1.0
    lines, values = item["lines"] * part, counted(item["values"], part)
    for name, seen in item.get("curves", {}).items():
        for at in LINES:
            if f"{name} {at}" in values:
                fits = at <= lines / 2 * 1.03
                values[f"{name} {at}"] = 100 * float(np.interp(at / lines, sharpness.GRID, seen)) if fits else None
    return Item(**{**item, "values": values, "tall": item["tall"] * part, "lines": round(lines)}), part


def counted(values: Values, part: float) -> Values:
    """The values of a photo over a part of its height."""
    change = dict.fromkeys(FINER, part) | dict.fromkeys(COARSER, 1 / part)
    return {name: None if v is None else v * change.get(name, 1) for name, v in values.items()}


def on_same_wall(items: list[Item]) -> tuple[list[Item], float]:
    """The photos with all values counted over the same mm of wall, and these mm: a zoom ring never stops
    twice at the same place."""
    tall = float(np.median([item["tall"] for item in items]))
    same = []
    for item in items:
        same.append(Item(**{**item, "values": counted(item["values"], tall / item["tall"])}))
    return same, tall


def second(rows: list[Row]) -> dict[str, str]:
    """The titles of the values of chart 2, if any photo shows it."""
    return SECOND if any(r["values"].get(name) is not None for r in rows for name in SECOND) else {}


def lens_of(item: Item) -> tuple[str, float]:
    """One real lens of a camera. Its true focal length stays the same with digital zoom."""
    return item["camera"], round(limits.true_focal(item["path"]), 1)


def sensors(groups: Mapping[Key, Sequence[Item]], names: Mapping[str, Camera]) -> dict[tuple[str, float], Sensor]:
    """The sensor behind every real lens in `lenses`, from the photos at its own zoom."""
    found: dict[tuple[str, float], list[Sensor]] = defaultdict(list)
    for key, items in groups.items():
        for item in items:
            mm = next((mm for mm in item["lenses"] if abs(key.focal / mm - 1) < OWN), None)
            if mm is not None and lens_of(item)[1]:
                stated = names.get(item["camera"], Camera()).get("megapixels", {}).get(f"{mm:g}")
                rows = limits.sensor_rows(item["lines"], item["megapixels"], stated)
                found[lens_of(item)].append(Sensor(rows, item["tall"]))
    # Many phones save more pixels in some modes than in others.
    return {
        name: Sensor(max(one.rows for one in some), float(np.median([one.tall for one in some])))
        for name, some in found.items()
    }


def used(sensor: Sensor | None, tall: float) -> float | None:
    """The rows of a sensor that see as much of the wall as a photo shows."""
    return None if sensor is None else sensor.rows * tall / sensor.tall


def row(key: Key, items: list[Item], grain: Noise | None, distance: float) -> Row:
    cam, kind, megapixels, focal, series_name, light = key
    whole = {item["path"]: item for item in items}
    items, tall = on_same_wall([as_wide(item)[0] for item in items])
    full = whole[typical_of(items)["path"]]
    part = as_wide(full)[1]
    angles = [item["place"].angle for item in items if item["place"].angle is not None]
    values: Values = {}
    for name in VALUES:
        known = [value for item in items if (value := item["values"].get(name)) is not None]
        # Corners must have been measured in most of the photos.
        values[name] = float(np.median(known)) if len(known) * 2 > len(items) else None
    if all(values[name] is None for name in SECOND):
        values = {name: value for name, value in values.items() if name not in SECOND}
    # Grain is for equal size of the whole picture, and colour noise for spots of a part of its height.
    values["grain"] = grain["grain"] / float(np.sqrt(part)) if grain else None
    values["blotches"] = grain["blotches"] if grain else None
    values["colour noise"] = grain["colour_noise"] / part if grain else None
    most = limits.limits(full, DIAGONAL * distance / full["seen"])
    values |= {name: None if v is None else v * part for name, v in most.items()}
    score = score_of(items)
    scores = [value for item in items if (value := item["values"].get(score) or 0.0)] or [1.0]
    typical = typical_of(items)
    curves = [item["curves"] for item in items if "curves" in item]
    names = [name for name in CURVES if curves and all(name in one for one in curves)]
    return {
        "cam": cam,
        "camera": items[0]["camera"],
        "lens": next((item["lens"] for item in items if item["lens"]), ""),
        "reach": next((item["reach"] for item in items if item["reach"]), []),
        "series": series_name,
        "kind": kind,
        "megapixels": megapixels,
        "focal": round(focal),
        "tall": round(tall, 1),
        "zoom": round(HEIGHT * distance / tall, 2),
        "apart": max((abs(item["apart"]) for item in items if item["apart"] is not None), default=None),
        "photos": len(items),
        "spread": round(100 * (max(scores) / min(scores) - 1), 1),
        "range": [min(scores), max(scores)] if score == "real" else None,
        "unstable": unstable(items, score),
        "scale": round(float(np.median([item["scale"] for item in items])), 2),
        "smoothed": bool(grain and grain["smoothed"]),
        "crop": typical["crop"],
        "corners": corner_views([typical, *items]),
        "shot": typical["shot"],
        "lux": typical["lux"],
        "light": light,
        "angle": round(float(np.median(angles)), 1) if angles else None,
        "off": typical_error([error(item["place"]) for item in items]),
        "left": 0,
        "aside": False,
        "view": typical["view"],
        "hung": typical.get("hung"),
        "lines": typical["lines"],
        "curves": {name: np.median([one[name] for one in curves], axis=0).round(4).tolist() for name in names},
        "values": values,
    }


SHARPNESS = ("centre", "corners", "worst", "peaked", "finest", "texture", "real")
DIGITS = {"grain": 2, "fringes": 2, "distortion": 1, "dark": 1, "halo": 1, "false": 1}
DIGITS |= {"colour noise": 2, "blotches": 1}


def at_limit(r: Scored, name: str) -> bool:
    """Whether a sharpness is the most that the pixels can hold, so that the true value is higher or unknown."""
    value = r["values"].get(name)
    return name in SHARPNESS and value is not None and value >= 0.995 * r["lines"] / 2


def cell(r: Row, name: str) -> str:
    value = r["values"].get(name)
    mark = "*" if name == "grain" and r["smoothed"] else "+" if at_limit(r, name) else ""
    return "-" if value is None else f"{value:.{DIGITS.get(name, 0)}f}{mark}"


def doubtful(r: Row, merged: bool = False) -> bool:
    # A merged photo is made of many, so a single one is not left to chance.
    return r["scale"] < SMALL or (r["photos"] < 2 and not merged) or r["spread"] > 15 or r["unstable"]


def label(r: Row) -> str:
    doubt = " (?)" if r.get("doubt", False) else ""
    return f"{r['focal']} | {r['cam']} {r['series']}{doubt}"


def table(rows: list[Row], columns: dict[str, str], last: Sequence[tuple[str, str]] = ()) -> list[str]:
    """A markdown table; `last` has further titles and the keys of their values."""
    lines = [f"| mm | Camera | {' | '.join([*columns.values(), *(title for title, _ in last)])} |"]
    lines.append("|---" * (len(columns) + len(last) + 2) + "|")
    for r in rows:
        plain: dict[str, object] = dict(r)
        cells = [cell(r, name) for name in columns] + [str(plain[key]) for _, key in last]
        lines.append(f"| {label(r)} | {' | '.join(cells)} |")
    return [*lines, ""]


def curves(rows: list[Row]) -> list[str]:
    lines = [f"| mm | Camera | Contrast of | {' | '.join(map(str, LINES))} |", "|---" * (len(LINES) + 3) + "|"]
    for r in rows:
        for name, title in CURVES.items():
            lines.append(f"| {label(r)} | {title} | {' | '.join(cell(r, f'{name} {at}') for at in LINES)} |")
    return [*lines, ""]


def processing(rows: list[Row]) -> list[str]:
    """What changes from RAW to the finished photo, where a camera has both for one lens."""
    names = ("centre", "corners", "texture", "real", "grain", "colour noise", "blotches")
    lines = []
    for r in rows:
        same = [o for o in rows if o["kind"] == "RAW" and o["cam"] == r["cam"]]
        same = [o for o in same if abs(o["focal"] / r["focal"] - 1) < 0.05]
        if r["kind"] == "RAW" or not same:
            continue
        raw = min(same, key=lambda o: abs(o["megapixels"] - r["megapixels"]))
        cells = []
        for name in names:
            before, after = raw["values"].get(name), r["values"].get(name)
            if before is not None and name in FINER:
                before *= r["tall"] / raw["tall"]
            cells.append(
                f"x{after / before:.2f}" if before is not None and after is not None and before * after else "-"
            )
        lines.append(f"| {label(r)} | {' | '.join(cells)} |")
    if not lines:
        return []
    titles = " | ".join((COLUMNS | REAL | SECOND)[name] for name in names)
    return [f"| mm | Camera | {titles} |", "|---" * (len(names) + 2) + "|", *lines, ""]


def document(rows: list[Row], problems: list[Failure], folder: Path, light: str) -> list[str]:
    lines = [
        f"# Camera comparison: {light}" if light else "# Camera comparison",
        "",
        "Sharpness is in LW/PH (line widths per picture height): higher is better. Compare only photos that show",
        "the same height of wall, or multiply by one height and divide by the other. report.html does so itself.",
        "All photos count as 3:2: one that is taller, as on phones, counts without its top and bottom.",
        "",
    ]
    for kind, title in (
        ("RAW", "RAW: lens and sensor"),
        ("finished", "Finished photos (HEIF or JPEG): everything the camera does"),
    ):
        chosen = [r for r in rows if r["kind"] == kind]
        if chosen:
            lines += [f"## {title}", ""]
            lines += table(
                chosen,
                COLUMNS,
                (("Wall, mm high", "tall"), ("MP", "megapixels"), ("Photos", "photos"), ("Spread %", "spread")),
            )
            lines += ["### Real or fake detail, halos, colours, noise and lens faults", "", *table(chosen, REAL)]
            if second(chosen):
                lines += ["### Fine letters and soft dots of chart 2", "", *table(chosen, second(chosen))]
            lines += [f"### Whole curves: contrast in % at {LINES[0]} to {LINES[-1]} LW/PH", "", *curves(chosen)]
    changes = processing(rows)
    if changes:
        lines += ["## What processing does: finished photo compared with RAW", "", *changes]
    lines += [
        "- mm: 35 mm equivalent, as the camera calls it: only a name, which can be some percent off. Wall is measured.",
        "- +: the most that the pixels of the photo can hold. The true value is not known.",
        "- MTF50P: like MTF50, but less flattered by sharpening.",
        "- Texture: random printed dots compared with what was printed.",
        "- Real detail up to: at finer sizes, less than half of what the photo shows was really printed.",
        "  The rest is noise or invented. RAW files of a colour mosaic read lower than developed ones.",
        "- Texture kept: contrast of random dots compared with edges. Software that smooths away detail, or",
        "  sharpens only edges, gives less than the RAW file of the same lens. Printing costs a little too.",
        "- Letters readable: lines as fine as the strokes of the smallest letters that can be told apart.",
        "- At 30% and 10% contrast: grey dots on grey. Kept: their contrast in % of that of black dots beside them.",
        "  An honest lens and sensor give 93 to 100. Much less means that faint detail was smoothed away.",
        "- Halo strength and width: bright lines that sharpening draws around edges; 0 is honest.",
        "  Width is in thousandths of the picture height, only when the strength is over 3%.",
        "- False colours: colour in the black and white dots, in finished photos only.",
        "- Sideways vs upright: the difference in sharpness in the centre. Over 15% can be shake or a lens fault.",
        "- Left vs right, top vs bottom: positive means that the first is sharper. A camera that is not exactly",
        "  straight in front of the wall also causes this.",
        "- No sharpness can be higher than the number of pixels in the height. MTF10 often reaches it.",
        "- Grain: noise of the plain wall, for equal size and brightness. *: smoothed by software.",
        "- Blotches: 1 is fine grain; higher means that noise was smeared into larger spots.",
        "- Corners are those of the chart, not always of the photo. Dark corners include uneven light on the wall.",
        "- Only the photos with the best angle and distance of a series count, however sharp the others are.",
        "- (?): uncertain, because the chart was small, there was one photo, or the photos differ by over 15%.",
        "- Finished photos have unknown contrast curves, so their numbers are less exact than those of RAW files.",
    ]
    if problems:
        lines += ["", "Not measured:"]
        lines += [f"- {item.path.relative_to(folder)}: {item.problem}" for item in problems]
    return [*lines, ""]


class Page(Report):
    """The data in report.html, with what the page itself draws."""

    drawing: drawing.Drawing


def printed() -> str:
    """The same part as it was printed."""
    left, top, width, height = (round(side * page.DOTS) for side in page.PIECE)
    sheet = chart.sheet(page.DOTS * 4).astype(np.float32) / 255
    rows, columns = (side // 4 * 4 for side in sheet.shape)
    sheet = sheet[:rows, :columns].reshape(rows // 4, 4, columns // 4, 4).mean((1, 3))
    y, x = sheet.shape[0] // 2 + top, sheet.shape[1] // 2 + left
    return page.jpeg(sheet[y : y + height, x : x + width] * 0.9)


def known_cameras(folder: Path) -> dict[str, Camera]:
    file = folder / "names.json"
    return cast("dict[str, Camera]", json.loads(file.read_text())) if file.exists() else {}


def lines_of(rows: list[Row], names: dict[str, Camera]) -> Iterator[Marked]:
    """One line of the page for each camera, or for each lens of a camera that changes lenses."""
    for camera in dict.fromkeys([*names, *(r["camera"] for r in rows)]):
        about = names.get(camera, {"name": camera.replace("-", " ")})
        mine = [r for r in rows if r["camera"] == camera]
        for name in dict.fromkeys(r["cam"] for r in mine) or [camera]:
            glass = (
                next((r["lens"] for r in mine if r["cam"] == name), "") if about.get("changes lenses", False) else ""
            )
            yield {
                "id": name,
                "name": about["name"],
                "lenses": about.get("lenses", "zoom"),
                "lens": glass,
                "merged": about.get("merged", 0),
            }


def write(
    folder: Path,
    rows: list[Row],
    problems: list[Failure],
    titles: dict[str, str],
    names: dict[str, Camera],
    distance: float,
) -> None:
    """Writes report.html."""
    file = folder / "notes.md"
    notes = [line[2:] for line in file.read_text().splitlines() if line[:2] == "- "] if file.exists() else []
    data: Page = {
        "cameras": list(lines_of(rows, names)),
        "grid": sharpness.GRID.tolist(),
        "rows": rows,
        "wall": HEIGHT * distance,
        "notes": notes,
        "problems": [f"{names.get(p.camera, {}).get('name', p.camera)}, {p.path.name}: {p.problem}" for p in problems],
        "titles": titles,
        "printed": printed(),
        "drawing": drawing.drawing(),
    }
    text = json.dumps(data, ensure_ascii=False, default=float).replace("<", "\\u003c")
    template = Path(__file__).with_name("page.html").read_text()
    (folder / "report.html").write_text(template.replace("/*DATA*/null", text))
