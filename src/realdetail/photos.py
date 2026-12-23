"""Measures a folder of chart photos from any cameras, all in the same way.

FOLDER has one folder for each camera, with RAW files and finished photos (HEIF, JPEG).
Nothing is taken from what a camera claims: the field of view is measured on the chart.
"""

import csv
import functools
import hashlib
import pickle
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import analysis as a
import chart
import extras
import numpy as np
import page
import phone
import quality
import sharpness
from scipy import ndimage

RAW = {".dng", ".arw"}
FINISHED = {".heic", ".heif", ".hif", ".jpg", ".jpeg"}
SMALL = 1.4  # pixels per mm of chart: below this, results are uncertain
COLUMNS = {
    "centre": "MTF50 centre",
    "corners": "MTF50 corners",
    "worst": "MTF50 worst corner",
    "peaked": "MTF50P centre",
    "finest": "MTF10 centre",
    "texture": "Texture MTF50",
    "overshoot": "Overshoot %",
    "grain": "Grain %",
    "fringes": "Fringes ‰",
    "distortion": "Distortion %",
    "dark": "Dark corners, stops",
}
REAL = {
    "real": "Real detail up to",
    "kept": "Texture kept %",
    "overshoot": "Halo strength %",
    "halo": "Halo width ‰",
    "false": "False colours %",
    "colour noise": "Colour noise %",
    "blotches": "Blotches x",
    "direction": "Sideways vs upright %",
    "sideways tilt": "Left vs right %",
    "upright tilt": "Top vs bottom %",
}
LINES = (500, 1000, 1500, 2000, 2500, 3000)  # LW/PH shown of the curves
CURVES = {"edges": "Edges", "dots": "Texture", "truth": "Really printed"}
VALUES = COLUMNS | REAL | {f"{name} {at}": f"{title} at {at} %" for name, title in CURVES.items() for at in LINES}


def finished(path):
    """A finished photo as light, laid out like a sensor so that RAW and it are measured alike."""
    from PIL import Image, ImageOps
    from pillow_heif import register_heif_opener

    register_heif_opener()
    with Image.open(path) as image:
        colours = np.asarray(ImageOps.exif_transpose(image).convert("RGB"))
    if colours.shape[0] > colours.shape[1]:
        colours = np.rot90(colours)
    steps = np.arange(256) / 255
    light = np.where(steps <= 0.04045, steps / 12.92, ((steps + 0.055) / 1.055) ** 2.4).astype(np.float32)[colours]
    photo = phone.mosaic(light, None, [0, 0, 0], 1.0, 0)
    photo.colours = light
    return photo


@functools.lru_cache(maxsize=1)
def drawing():
    """The printed sheet, 6 dots per mm."""
    page = chart.sheet() / 255
    size = tuple(round(side * 6) for side in chart.SHEET)
    from PIL import Image

    small = Image.fromarray((page * 255).astype(np.uint8)).resize(size, Image.Resampling.BOX)
    return np.asarray(small, np.float32) / 255


def texture(raw, found):
    """Contrast of random texture, and the share that was really printed, as curves, or None.

    Compares the photo of the middle sheet with what was printed, so noise and invented
    detail do not count as texture.
    """
    corner, scale, along = sharpness.layout(raw, found)
    x, y = corner["centre"]
    reach = round(170 * scale)
    top, left = max(round(y) - reach, 0) // 2 * 2, max(round(x) - reach, 0) // 2 * 2
    part = (slice(top, round(y) + reach), slice(left, round(x) + reach))
    whole = getattr(raw, "green", None)
    green = filled_green(raw[part]) if whole is None else np.asarray(whole[part])
    x, y = x - left, y - top
    block = 64 if scale < 2.5 else 128
    window = np.hanning(block)[:, None] * np.hanning(block)
    rows, columns = np.mgrid[0:block, 0:block].astype(float) - (block - 1) / 2
    size = block / scale / 2 + 1
    wide, tall = chart.SHEET[0] / 2 - 10 - size, chart.SHEET[1] / 2 - 10 - size
    if tall < 0:
        return None
    # Average the drawing over the area of a pixel.
    printed = smooth_drawing(round(6 / scale, 2))
    cross, blocks = np.zeros((block, block), complex), 0
    plain, own = np.zeros((block, block)), np.zeros((block, block))
    for down in np.linspace(-tall, tall, 5):
        for side in np.linspace(-wide, wide, 7):
            middle = np.array([x, y]) + scale * (side * along + down * np.array([-along[1], along[0]]))
            column, row = np.round(middle - block / 2).astype(int)
            part = green[max(row, 0) : row + block, max(column, 0) : column + block]
            if part.shape != (block, block) or min(column, row) < 0:
                continue
            across, below = column + (block - 1) / 2 + columns - x, row + (block - 1) / 2 + rows - y
            truth = matched(part, printed, across / scale, below / scale, along, scale)
            if truth is None:
                continue
            one = np.fft.fft2((part / part.mean() - 1) * window)
            two = np.fft.fft2((truth / truth.mean() - 1) * window)
            cross += one * np.conj(two)
            plain += np.abs(two) ** 2
            own += np.abs(one) ** 2
            blocks += 1
    return None if blocks < 6 else quality.texture_curves(cross, plain, own, whole is None)


def matched(part, printed, across, below, along, scale):
    """The drawing as it lies under one piece of the photo, or None if it does not fit."""
    place = np.stack([
        (below * along[0] - across * along[1] + chart.SHEET[1] / 2) * 6 - 0.5,
        (across * along[0] + below * along[1] + chart.SHEET[0] / 2) * 6 - 0.5,
    ])

    def moved(step):
        change = np.array([step[1] * along[0] - step[0] * along[1], step[0] * along[0] + step[1] * along[1]])
        return place + change[:, None, None] * 6 / scale

    def drawn():
        return ndimage.map_coordinates(printed, place, order=1, mode="nearest")

    # First to a whole pixel, then to a fraction of one.
    window = np.hanning(len(part))[:, None] * np.hanning(len(part))
    truth = drawn()
    one, two = (np.fft.fft2((image - image.mean()) * window) for image in (part, truth))
    fit = np.fft.ifft2(np.conj(one) * two).real
    row, column = np.unravel_index(fit.argmax(), fit.shape)
    half = len(part) // 2
    place = moved(((column + half) % len(part) - half, (row + half) % len(part) - half))
    try:
        for _ in range(4):
            truth = drawn()
            step = a.shift_between(part + 0.05, truth * float(part.max()) + 0.05)
            if not np.hypot(*step) < 4:
                return None
            place = moved(step)
    except np.linalg.LinAlgError:
        return None
    truth = drawn()
    alike = np.corrcoef(ndimage.gaussian_filter(part, 1.5).ravel(), ndimage.gaussian_filter(truth, 1.5).ravel())[0, 1]
    return truth if alike > 0.8 else None


def filled_green(raw):
    """Green for every pixel: the missing half is the average of its four neighbours."""
    rows, columns = np.indices(raw.shape)
    known = (rows + columns) % 2 == 1
    around = ndimage.convolve(np.where(known, raw, 0), np.array([[0, 1, 0], [1, 0, 1], [0, 1, 0]]) / 4)
    return np.where(known, raw, around)


@functools.lru_cache(maxsize=4)
def smooth_drawing(size):
    return ndimage.uniform_filter(drawing(), max(round(size), 1))


def measure(path):
    """All metrics of one photo that need only that photo."""
    path = Path(path)
    kind = "RAW" if path.suffix.lower() in RAW else "finished"
    try:
        raw = phone.load(path, 35)[0] if kind == "RAW" else finished(path)
    except Exception as problem:  # noqa: BLE001 (one bad file must not stop the others)
        return {"path": path, "problem": str(problem)}
    green = a.planes(raw)[1]
    middle = chart.locate_middle(green)
    if not middle:
        return {"path": path, "problem": "the middle sheet was not found"}
    height, width = raw.shape
    lines = 2 * height
    corner, scale, _ = sharpness.layout(raw, middle)
    edges = []
    centre = sharpness.measure(raw, middle, 1, edges).get("centre")
    if not centre:
        return {"path": path, "problem": "the squares on the middle sheet are not clear enough"}
    fine = [edge["fine"] for edge in edges if edge["fine"]]
    dots = texture(raw, middle)
    curve = np.median([edge["curve"] for edge in edges], axis=0)
    values = {
        "centre": min(a.level(centre) / width, 0.5) * lines,
        "peaked": min(float(np.median([edge["peaked"] for edge in edges])), 0.5) * lines,
        "finest": min(float(np.median(fine)), 0.5) * lines if fine else 0.5 * lines,
        "texture": quality.falls_below(dots[0]) * lines if dots else None,
        "overshoot": 100 * float(np.median([edge["overshoot"] for edge in edges])),
        "real": quality.falls_below(dots[1]) * lines if dots else None,
        "kept": quality.kept(curve, dots[0]) if dots else None,
        "direction": 200 * (centre[0] - centre[1]) / (centre[0] + centre[1]),
        "false": quality.false_colours(raw, middle),
    }
    if values["overshoot"] > 3:
        values["halo"] = float(np.median([edge["halo"] for edge in edges])) / height * 1000
    for name, seen in zip(CURVES, (curve, *(dots or (None, None))), strict=True):
        for at in LINES:
            if seen is not None and at <= height * 1.03:
                values[f"{name} {at}"] = 100 * float(np.interp(at / lines, sharpness.GRID, seen))
    whole = chart.locate(green)
    if len(whole) == 5 and chart.share(whole, green) > 0.45 and complete(raw, whole):
        sides = sharpness.measure(raw, whole, 1)
        corners = [min(a.level(sides[n]) / width, 0.5) * lines for n in a.ALL_CORNERS if n in sides]
        if len(corners) == 4:
            values |= {"corners": float(np.median(corners)), "worst": min(corners)}
            values["sideways tilt"], values["upright tilt"] = quality.tilt(sides)
            values["worst place"] = min(a.ALL_CORNERS, key=lambda n: a.level(sides[n]))
        bent = extras.distortion(raw, whole)
        values["distortion"] = bent["percent"] if bent else None
        values["dark"] = extras.dark_corners(raw, whole)
        values["fringes"] = max(a.color_fringes(raw, chart.windows(whole, green.shape)).values()) / height * 1000
    return {
        "path": path,
        "kind": kind,
        "megapixels": height * width / 1e6,
        "scale": scale,
        "crop": page.piece(raw, corner["centre"], scale),
        "seen": float(np.hypot(height, width)) / scale,
        "values": values,
    }


def complete(raw, whole):
    """Whether all squares of the outer sheets are in the photo, not cut off by its border."""
    corner, scale, _ = sharpness.layout(raw, whole)
    height, width = raw.shape
    aside, above = (95 + 28) * scale, 28 * scale
    places = [corner[name] for name in a.ALL_CORNERS]
    return all(aside < x < width - aside and above < y < height - above for x, y in places)


def noise_of(one, two):
    """Noise from two photos of the same view."""
    images = [phone.load(p, 35)[0] if p.suffix.lower() in RAW else finished(p) for p in (one, two)]
    if images[0].shape != images[1].shape:
        return None
    found = chart.locate_middle(a.planes(images[0])[1])
    return quality.noise(*images, found) if found else None


def series(path, folder):
    """Folders between the camera and the photo, such as jpeg-pro-mode, without numbers."""
    return " ".join(part for part in path.relative_to(folder).parts[1:-1] if not part[0].isdigit())


def grouped(results, distance):
    """Photos with the same camera, kind, size and measured field of view."""
    groups = defaultdict(list)
    for item in sorted(results, key=lambda r: str(r["path"])):
        focal = phone.DIAGONAL * distance / item["seen"]
        for key in groups:
            same = key[:3] == (item["camera"], item["kind"], round(item["megapixels"])) and key[4] == item["series"]
            if same and abs(focal / key[3] - 1) < 0.05:
                groups[key].append(item)
                break
        else:
            key = (item["camera"], item["kind"], round(item["megapixels"]), focal, item["series"])
            groups[key].append(item)
    return groups


def known(job, *paths):
    """The result of `job` on these photos, kept beside them until a photo or this program changes."""
    paths = [Path(path) for path in paths]
    program = hashlib.sha256(b"".join(p.read_bytes() for p in sorted(Path(__file__).parent.glob("*.py"))))
    for path in paths:
        about = path.stat()
        program.update(f"{path} {about.st_size} {about.st_mtime_ns} ".encode())
    kept = paths[0].parent / ".measured" / f"{job.__name__}-{program.hexdigest()[:24]}"
    if kept.exists():
        return pickle.loads(kept.read_bytes())
    result = job(*paths)
    kept.parent.mkdir(exist_ok=True)
    part = kept.with_suffix(".part")
    part.write_bytes(pickle.dumps(result))
    part.replace(kept)
    return result


def workers(files):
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


def report(folder, distance):
    """Measures everything in `folder`, and writes report.html, report.md and all-values.csv there."""
    files = [p for p in sorted(folder.rglob("*")) if p.suffix.lower() in RAW | FINISHED]
    with ProcessPoolExecutor(max_workers=workers(files)) as pool:
        results = list(pool.map(functools.partial(known, measure), files))
        for item in results:
            item["camera"] = item["path"].relative_to(folder).parts[0]
            item["series"] = series(item["path"], folder)
        good = [item for item in results if "values" in item]
        groups = sorted(grouped(good, distance).items(), key=lambda g: (g[0][1], g[0][3] // 4, g[0][0], g[0][2]))
        pairs = {key: pool.submit(known, noise_of, *(i["path"] for i in items[-2:])) for key, items in groups if len(items) > 1}
        grains = {key: job.result() for key, job in pairs.items()}
    rows = [row(key, items, grains.get(key)) for key, items in groups]
    problems = [item for item in results if "problem" in item]
    page.write(folder, [r | {"doubt": doubtful(r)} for r in rows], problems, COLUMNS | REAL)
    text = "\n".join(document(rows, problems, folder))
    (folder / "report.md").write_text(text)
    with (folder / "all-values.csv").open("w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["camera", "series", "kind", "megapixels", "focal", "photos", "spread %", "px/mm", *VALUES.values()])
        for r in rows:
            start = [r["camera"], r["series"], r["kind"], r["megapixels"], r["focal"], r["photos"], r["spread"], r["scale"]]
            writer.writerow([*start, *(r["values"].get(name) for name in VALUES)])
    return text


def row(key, items, grain):
    camera, kind, megapixels, focal, series_name = key
    values = {}
    for name in VALUES:
        known = [item["values"][name] for item in items if item["values"].get(name) is not None]
        # Corners must have been measured in most of the photos.
        values[name] = float(np.median(known)) if len(known) * 2 > len(items) else None
    values |= {name: grain[name] if grain else None for name in ("grain", "blotches", "colour noise")}
    centres = [item["values"]["centre"] for item in items]
    return {
        "camera": camera,
        "series": series_name,
        "kind": kind,
        "megapixels": megapixels,
        "focal": round(focal),
        "photos": len(items),
        "spread": round(100 * (max(centres) / min(centres) - 1), 1),
        "scale": round(float(np.median([item["scale"] for item in items])), 2),
        "smoothed": bool(grain and grain["smoothed"]),
        "crop": min(items, key=lambda item: abs(item["values"]["centre"] - np.median(centres)))["crop"],
        "values": values,
    }


DIGITS = {"grain": 2, "fringes": 2, "distortion": 1, "dark": 1, "halo": 1, "false": 1}
DIGITS |= {"colour noise": 2, "blotches": 1}


def cell(r, name):
    value = r["values"].get(name)
    mark = "*" if name == "grain" and r["smoothed"] else ""
    return "-" if value is None else f"{value:.{DIGITS.get(name, 0)}f}{mark}"


def doubtful(r):
    return r["scale"] < SMALL or r["photos"] < 2 or r["spread"] > 15


def label(r):
    doubt = " (?)" if doubtful(r) else ""
    return f"{r['focal']} | {r['camera']} {r['series']}{doubt}"


def table(rows, columns, last=()):
    """A markdown table; `last` has further titles and the keys of their values."""
    lines = [f"| mm | Camera | {' | '.join([*columns.values(), *(title for title, _ in last)])} |"]
    lines.append("|---" * (len(columns) + len(last) + 2) + "|")
    for r in rows:
        cells = [cell(r, name) for name in columns] + [str(r[key]) for _, key in last]
        lines.append(f"| {label(r)} | {' | '.join(cells)} |")
    return [*lines, ""]


def curves(rows):
    lines = [f"| mm | Camera | Contrast of | {' | '.join(map(str, LINES))} |", "|---" * (len(LINES) + 3) + "|"]
    for r in rows:
        for name, title in CURVES.items():
            lines.append(f"| {label(r)} | {title} | {' | '.join(cell(r, f'{name} {at}') for at in LINES)} |")
    return [*lines, ""]


def processing(rows):
    """What changes from RAW to the finished photo, where a camera has both for one lens."""
    names = ("centre", "corners", "texture", "real", "grain", "colour noise", "blotches")
    lines = []
    for r in rows:
        same = [o for o in rows if o["kind"] == "RAW" and o["camera"] == r["camera"]]
        same = [o for o in same if abs(o["focal"] / r["focal"] - 1) < 0.05]
        if r["kind"] == "RAW" or not same:
            continue
        raw = min(same, key=lambda o: abs(o["megapixels"] - r["megapixels"]))
        cells = []
        for name in names:
            before, after = raw["values"].get(name), r["values"].get(name)
            cells.append(f"x{after / before:.2f}" if before and after else "-")
        lines.append(f"| {label(r)} | {' | '.join(cells)} |")
    if not lines:
        return []
    titles = " | ".join((COLUMNS | REAL)[name] for name in names)
    return [f"| mm | Camera | {titles} |", "|---" * (len(names) + 2) + "|", *lines, ""]


def document(rows, problems, folder):
    lines = ["# Camera comparison", "", "Sharpness is in LW/PH (line widths per picture height): higher is better.", ""]
    for kind, title in (
        ("RAW", "RAW: lens and sensor"),
        ("finished", "Finished photos (HEIF or JPEG): everything the camera does"),
    ):
        chosen = [r for r in rows if r["kind"] == kind]
        if chosen:
            lines += [f"## {title}", ""]
            lines += table(chosen, COLUMNS, (("MP", "megapixels"), ("Photos", "photos"), ("Spread %", "spread")))
            lines += ["### Real or fake detail, halos, colours, noise and lens faults", "", *table(chosen, REAL)]
            lines += [f"### Whole curves: contrast in % at {LINES[0]} to {LINES[-1]} LW/PH", "", *curves(chosen)]
    changes = processing(rows)
    if changes:
        lines += ["## What processing does: finished photo compared with RAW", "", *changes]
    lines += [
        "- mm: 35 mm equivalent, measured from how much of the wall is visible.",
        "- MTF50P: like MTF50, but less flattered by sharpening.",
        "- Texture: random printed dots compared with what was printed.",
        "- Real detail up to: at finer sizes, less than half of what the photo shows was really printed.",
        "  The rest is noise or invented. RAW files of a colour mosaic read lower than developed ones.",
        "- Texture kept: contrast of random dots compared with edges. Software that smooths away detail, or",
        "  sharpens only edges, gives less than the RAW file of the same lens. Printing costs a little too.",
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
        "- (?): uncertain, because the chart was small, there was one photo, or the photos differ by over 15%.",
        "- Finished photos have unknown contrast curves, so their numbers are less exact than those of RAW files.",
    ]
    if problems:
        lines += ["", "Not measured:"]
        lines += [f"- {item['path'].relative_to(folder)}: {item['problem']}" for item in problems]
    return [*lines, ""]
