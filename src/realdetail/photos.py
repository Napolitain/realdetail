"""Measures a folder of chart photos from any cameras, all in the same way.

FOLDER has one folder for each camera, with RAW files and finished photos (HEIF, JPEG).
Nothing is taken from what a camera claims: the field of view is measured on the chart.
"""

import csv
import functools
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import analysis as a
import chart
import extras
import numpy as np
import phone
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


def finished(path):
    """A finished photo as light, laid out like a sensor so that RAW and it are measured alike."""
    from PIL import Image, ImageOps
    from pillow_heif import register_heif_opener

    register_heif_opener()
    with Image.open(path) as image:
        colours = np.asarray(ImageOps.exif_transpose(image).convert("RGB"), np.float32) / 255
    if colours.shape[0] > colours.shape[1]:
        colours = np.rot90(colours)
    light = np.where(colours <= 0.04045, colours / 12.92, ((colours + 0.055) / 1.055) ** 2.4)
    return phone.mosaic(light, None, [0, 0, 0], 1.0, 0)


@functools.lru_cache(maxsize=1)
def drawing():
    """The printed sheet, 6 dots per mm."""
    page = chart.sheet() / 255
    size = tuple(round(side * 6) for side in chart.SHEET)
    from PIL import Image

    small = Image.fromarray((page * 255).astype(np.uint8)).resize(size, Image.Resampling.BOX)
    return np.asarray(small, np.float32) / 255


def texture(raw, found):
    """Finest random texture that keeps half its contrast, in cycles per pixel, or None.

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
    cross, plain, blocks = np.zeros((block, block), complex), np.zeros((block, block)), 0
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
            blocks += 1
    return None if blocks < 6 else half_contrast(cross, plain, block, whole is None)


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


def half_contrast(cross, plain, block, filled):
    """Where the photo's contrast falls to half of the drawing's, in cycles per pixel."""
    sideways, upward = np.meshgrid(np.fft.fftfreq(block), np.fft.fftfreq(block))
    cycles = np.hypot(sideways, upward)
    # Half of the green values are averages of their neighbours, which blurs exactly this much.
    if filled:
        cross = cross / (0.5 + (np.cos(2 * np.pi * sideways) + np.cos(2 * np.pi * upward)) / 4 + 1e-3)
    steps = np.arange(1.5, 30) / 64
    keep = [np.abs(cycles - step) <= 1 / 128 for step in steps]
    # The drawing was already averaged over a pixel: that part of the blur is put back.
    curve = np.array([cross[k].real.sum() / plain[k].sum() for k in keep]) * np.sinc(steps)
    curve /= curve[:3].mean()
    low = np.flatnonzero(curve < 0.5)
    if not len(low):
        return float(steps[-1])
    i = low[0]
    return float(steps[i - 1] + (curve[i - 1] - 0.5) / (curve[i - 1] - curve[i]) * (steps[i] - steps[i - 1]))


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
    _, scale, _ = sharpness.layout(raw, middle)
    edges = []
    centre = sharpness.measure(raw, middle, 1, edges).get("centre")
    if not centre:
        return {"path": path, "problem": "the squares on the middle sheet are not clear enough"}
    fine = [edge["fine"] for edge in edges if edge["fine"]]
    rough = texture(raw, middle)
    values = {
        "centre": min(a.level(centre) / width, 0.5) * lines,
        "peaked": min(float(np.median([edge["peaked"] for edge in edges])), 0.5) * lines,
        "finest": min(float(np.median(fine)), 0.5) * lines if fine else 0.5 * lines,
        "texture": rough * lines if rough else None,
        "overshoot": 100 * float(np.median([edge["overshoot"] for edge in edges])),
    }
    whole = chart.locate(green)
    if len(whole) == 5 and chart.share(whole, green) > 0.45:
        sides = sharpness.measure(raw, whole, 1)
        corners = [min(a.level(sides[n]) / width, 0.5) * lines for n in a.ALL_CORNERS if n in sides]
        if len(corners) == 4:
            values |= {"corners": float(np.median(corners)), "worst": min(corners)}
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
        "seen": float(np.hypot(height, width)) / scale,
        "values": values,
    }


def grain_of(one, two):
    """Grain from two photos of the same view."""
    images = [phone.load(p, 35)[0] if p.suffix.lower() in RAW else finished(p) for p in (one, two)]
    if images[0].shape != images[1].shape:
        return None
    found = chart.locate_middle(a.planes(images[0])[1])
    return extras.grain(*images, found, 1.0)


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


def report(folder, distance):
    """Measures everything in `folder`, and writes report.md and all-values.csv there."""
    files = [p for p in sorted(folder.rglob("*")) if p.suffix.lower() in RAW | FINISHED]
    with ProcessPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(measure, files))
        for item in results:
            item["camera"] = item["path"].relative_to(folder).parts[0]
            item["series"] = series(item["path"], folder)
        good = [item for item in results if "values" in item]
        groups = sorted(grouped(good, distance).items(), key=lambda g: (g[0][1], g[0][3] // 4, g[0][0], g[0][2]))
        pairs = {key: pool.submit(grain_of, *(i["path"] for i in items[-2:])) for key, items in groups if len(items) > 1}
        grains = {key: job.result() for key, job in pairs.items()}
    rows = [row(key, items, grains.get(key)) for key, items in groups]
    text = "\n".join(document(rows, [item for item in results if "problem" in item], folder))
    (folder / "report.md").write_text(text)
    with (folder / "all-values.csv").open("w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["camera", "series", "kind", "megapixels", "focal", "photos", "spread %", "px/mm", *COLUMNS])
        for r in rows:
            start = [r["camera"], r["series"], r["kind"], r["megapixels"], r["focal"], r["photos"], r["spread"], r["scale"]]
            writer.writerow([*start, *(r["values"].get(name) for name in COLUMNS)])
    return text


def row(key, items, grain):
    camera, kind, megapixels, focal, series_name = key
    values = {}
    for name in COLUMNS:
        known = [item["values"][name] for item in items if item["values"].get(name) is not None]
        # Corners must have been measured in most of the photos.
        values[name] = float(np.median(known)) if len(known) * 2 > len(items) else None
    values["grain"] = grain["grain"] if grain else None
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
        "values": values,
    }


def document(rows, problems, folder):
    digits = {"overshoot": 0, "grain": 2, "fringes": 2, "distortion": 1, "dark": 1}
    lines = ["# Camera comparison", "", "Sharpness is in LW/PH (line widths per picture height): higher is better.", ""]
    for kind, title in (
        ("RAW", "RAW: lens and sensor"),
        ("finished", "Finished photos (HEIF or JPEG): everything the camera does"),
    ):
        chosen = [r for r in rows if r["kind"] == kind]
        if not chosen:
            continue
        lines += [f"## {title}", "", f"| mm | Camera | MP | {' | '.join(COLUMNS.values())} | Photos | Spread |"]
        lines.append("|---" * (len(COLUMNS) + 5) + "|")
        for r in chosen:
            cells = []
            for name in COLUMNS:
                value = r["values"][name]
                mark = "*" if name == "grain" and r["smoothed"] else ""
                cells.append("-" if value is None else f"{value:.{digits.get(name, 0)}f}{mark}")
            doubt = " (?)" if r["scale"] < SMALL or r["photos"] < 2 or r["spread"] > 15 else ""
            lines.append(
                f"| {r['focal']} | {r['camera']} {r['series']}{doubt} | {r['megapixels']} | {' | '.join(cells)} "
                f"| {r['photos']} | {r['spread']}% |"
            )
        lines.append("")
    lines += [
        "- mm: 35 mm equivalent, measured from how much of the wall is visible.",
        "- MTF50P: like MTF50, but less flattered by sharpening.",
        "- Overshoot: bright lines that sharpening draws around edges; 0 is honest.",
        "- Texture: random printed dots compared with what was printed. When it is low but MTF50 is high,",
        "  software keeps edges but wipes out texture.",
        "- No sharpness can be higher than the number of pixels in the height. MTF10 often reaches it.",
        "- Grain: noise of white paper, for equal size and brightness. *: smoothed by software.",
        "- Corners are those of the chart, not always of the photo. Dark corners include uneven light on the wall.",
        "- (?): uncertain, because the chart was small, there was one photo, or the photos differ by over 15%.",
        "- Finished photos have unknown contrast curves, so their numbers are less exact than those of RAW files.",
    ]
    if problems:
        lines += ["", "Not measured:"]
        lines += [f"- {item['path'].relative_to(folder)}: {item['problem']}" for item in problems]
    return [*lines, ""]
