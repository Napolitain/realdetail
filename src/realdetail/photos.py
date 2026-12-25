"""Measures one chart photo from any camera, all in the same way: RAW files and HEIF or JPEG photos.

The field of view is measured on the chart, not taken from what a camera claims.
"""

import functools
from pathlib import Path

import numpy as np
from numpy.typing import NDArray
from scipy import ndimage

from realdetail import chart, faults, ink, page, quality, sharpness
from realdetail.raw import Developed, Unreadable, colours_of, developed, green_of, load
from realdetail.shapes import Edge, Floats, Found, Measured, Noise, Point, Unmeasured, Values

RAW = {".dng", ".arw"}
HDR = {16, 18}  # contrast curves PQ and HLG, as HEIF files number them
HEIF = {".heic", ".heif", ".hif"}
FINISHED = HEIF | {".jpg", ".jpeg"}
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
MISPLACED = 0.06  # how far an outer sheet may seem to be from its place, as a part of its distance
ENLARGE = 3  # for photos where the squares have too few pixels
CURVES = {"edges": "Edges", "dots": "Texture", "truth": "Really printed"}
VALUES = COLUMNS | REAL | {f"{name} {at}": f"{title} at {at} %" for name, title in CURVES.items() for at in LINES}


def deep(path: Path) -> tuple[NDArray[np.integer], int] | None:
    """The colours of a HEIF photo with more than 8 bits, and their highest value, or None for other photos."""
    if path.suffix.lower() not in HEIF:
        return None
    import pillow_heif

    image = pillow_heif.open_heif(path, convert_hdr_to_8bit=False)
    bits = int(image.info.get("bit_depth") or 8)
    if (image.info.get("nclx_profile") or {}).get("transfer_characteristics") in HDR:
        raise Unreadable("this is an HDR photo (HLG or PQ), whose contrast cannot be compared: turn HDR photos off")
    if bits <= 8 or image.mode != "RGB;16":
        return None
    # The bits are at the upper end of 16.
    return np.asarray(image), (2**bits - 1) << (16 - bits)


def finished(path: Path) -> Developed:
    """A finished photo as light, laid out like a sensor so that RAW and it are measured alike."""
    from PIL import Image, ImageOps
    from pillow_heif import register_heif_opener

    fine = deep(path)
    if fine is not None:
        colours, highest = fine
    else:
        register_heif_opener()
        with Image.open(path) as image:
            colours, highest = np.asarray(ImageOps.exif_transpose(image).convert("RGB")), 255
    if colours.shape[0] > colours.shape[1]:
        colours = np.rot90(colours)
    steps = np.arange(highest + 1) / highest
    light = np.where(steps <= 0.04045, steps / 12.92, ((steps + 0.055) / 1.055) ** 2.4).astype(np.float32)[colours]
    photo = developed(light, [0, 0, 0], 1.0, 0)
    photo.colours = light
    return photo


@functools.lru_cache(maxsize=1)
def drawing() -> NDArray[np.uint8]:
    """The printed sheet with every dot that was sent to the printer, and with the ink that spreads around
    them. A coarser copy, or one without the ink, would hold less than a photo of a long zoom, which would
    then seem to show less than it does."""
    return ink.spread(chart.printed())


def texture(raw: Floats, found: Found) -> tuple[Floats, Floats, float] | None:
    """Contrast of random texture, and the share that was really printed, as curves, or None.
    The third value is how much larger the drawing is than the squares of the sheet say, such as 0.01 for 1%.

    Compares the photo of the middle sheet with what was printed, so noise and invented
    detail do not count as texture.
    """
    corner, scale, along = sharpness.layout(raw, found)
    x, y = corner["centre"]
    reach = round(170 * scale)
    top, left = max(round(y) - reach, 0) // 2 * 2, max(round(x) - reach, 0) // 2 * 2
    part = (slice(top, round(y) + reach), slice(left, round(x) + reach))
    whole = green_of(raw)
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
    printed = smooth_drawing(dots_in_pixel(scale))
    cross, blocks = np.zeros((block, block), complex), 0
    plain, own = np.zeros((block, block)), np.zeros((block, block))
    at: list[Point] = []
    moved: list[Floats] = []
    for down in np.linspace(-tall, tall, 5):
        for side in np.linspace(-wide, wide, 7):
            middle = np.array([x, y]) + scale * (side * along + down * np.array([-along[1], along[0]]))
            column, row = np.round(middle - block / 2).astype(int)
            part = green[max(row, 0) : row + block, max(column, 0) : column + block]
            if part.shape != (block, block) or min(column, row) < 0:
                continue
            across, below = column + (block - 1) / 2 + columns - x, row + (block - 1) / 2 + rows - y
            fit = matched(part, printed, across / scale, below / scale, along, scale)
            if fit is None:
                continue
            truth = fit[0]
            one = np.fft.fft2((part / part.mean() - 1) * window)
            two = np.fft.fft2((truth / truth.mean() - 1) * window)
            cross += one * np.conj(two)
            plain += np.abs(two) ** 2
            own += np.abs(one) ** 2
            blocks += 1
            at.append((column + (block - 1) / 2 - x, row + (block - 1) / 2 - y))
            moved.append(fit[1])
    return None if blocks < 6 else (*quality.texture_curves(cross, plain, own, whole is None), larger(at, moved))


def larger(at: list[Point], moved: list[Floats]) -> float:
    """How much further apart the pieces of the drawing are than expected, as a part of their distance."""
    places, steps = (np.array(points) - np.mean(points, axis=0) for points in (at, moved))
    return float((places * steps).sum() / (places**2).sum())


def matched(
    part: Floats, printed: Floats, across: Floats, below: Floats, along: Floats, scale: float
) -> tuple[Floats, Floats] | None:
    """The drawing as it lies under one piece of the photo, and how many pixels it was moved to the
    right and down to fit, or None if it does not fit."""
    place = np.stack(
        [
            (below * along[0] - across * along[1] + chart.SHEET[1] / 2) * chart.FINE - 0.5,
            (across * along[0] + below * along[1] + chart.SHEET[0] / 2) * chart.FINE - 0.5,
        ]
    )

    total = np.zeros(2)

    def moved(step: Floats) -> Floats:
        change = np.array([step[1] * along[0] - step[0] * along[1], step[0] * along[0] + step[1] * along[1]])
        return place + change[:, None, None] * chart.FINE / scale

    def drawn() -> Floats:
        return ndimage.map_coordinates(printed, place, order=1, mode="nearest")

    # First to a whole pixel, then to a fraction of one.
    window = np.hanning(len(part))[:, None] * np.hanning(len(part))
    truth = drawn()
    one, two = (np.fft.fft2((image - image.mean()) * window) for image in (part, truth))
    fit = np.fft.ifft2(np.conj(one) * two).real
    row, column = np.unravel_index(fit.argmax(), fit.shape)
    half = len(part) // 2
    total += np.array([(column + half) % len(part) - half, (row + half) % len(part) - half])
    place = moved(total)
    try:
        for _ in range(4):
            truth = drawn()
            step = faults.shift_between(part + 0.05, truth * float(part.max()) + 0.05)
            if not np.hypot(*step) < 4:
                return None
            place = moved(step)
            total += step
    except np.linalg.LinAlgError:
        return None
    truth = drawn()
    alike = np.corrcoef(ndimage.gaussian_filter(part, 1.5).ravel(), ndimage.gaussian_filter(truth, 1.5).ravel())[0, 1]
    return (truth, total) if alike > 0.8 else None


def filled_green(raw: Floats) -> Floats:
    """Green for every pixel: the missing half is the average of its four neighbours."""
    rows, columns = np.indices(raw.shape)
    known = (rows + columns) % 2 == 1
    around = ndimage.convolve(np.where(known, raw, 0), np.array([[0, 1, 0], [1, 0, 1], [0, 1, 0]]) / 4)
    return np.where(known, raw, around)


def dots_in_pixel(scale: float) -> int:
    """How many printed dots lie side by side in one pixel of a photo with `scale` pixels per mm."""
    return max(round(chart.FINE / scale), 1)


@functools.lru_cache(maxsize=1)  # 140 MB each
def smooth_drawing(size: int) -> Floats:
    """The drawing, averaged over the area of a pixel that is `size` dots wide."""
    return ndimage.uniform_filter(drawing(), size, output=np.float32) / 255


def from_far(raw: Floats, middle: Found) -> tuple[float, Floats, float] | None:
    """Real detail in LW/PH, its curve, and how much larger the drawing is than expected.

    None if it cannot be measured. For photos where the sheets are small: the dots are enlarged to compare
    them with the drawing. This adds no detail. Edges and texture need more pixels, and would come out too high.
    """
    colours = colours_of(raw)
    if colours is None or middle.scale is None:
        return None
    # `middle` counts pixels of one colour, which are two photo pixels apart.
    x, y = (2 * at for at in middle.places["centre"])
    reach = 200 * 2 * middle.scale
    top, left = max(round(y - reach), 0), max(round(x - reach), 0)
    part = colours[top : round(y + reach), left : round(x + reach)]
    larger = ndimage.zoom(part, (ENLARGE, ENLARGE, 1), order=3, mode="nearest", grid_mode=True).clip(0, 1)
    larger = larger[: len(larger) // 2 * 2, : larger.shape[1] // 2 * 2]
    photo = developed(larger, [0, 0, 0], 1.0, 0)
    photo.colours = larger
    across, down = (((at - start + 0.5) * ENLARGE - 0.5) / 2 for at, start in ((x, left), (y, top)))
    dots = texture(photo, Found({"centre": (across, down)}, middle.scale * ENLARGE))
    if not dots:
        return None
    # Back to the pixels of the photo itself.
    curve = np.interp(sharpness.GRID / ENLARGE, sharpness.GRID, dots[1])
    return min(quality.falls_below(dots[1]) * ENLARGE, 0.5) * 2 * len(raw), curve, dots[2]


def measure(path: Path) -> Measured | Unmeasured:
    """All metrics of one photo that need only that photo."""
    kind = "RAW" if path.suffix.lower() in RAW else "finished"
    try:
        raw = load(path) if kind == "RAW" else finished(path)
    except Exception as problem:
        return Unmeasured(path, str(problem))
    green = faults.planes(raw)[1]
    middle = chart.locate_middle(green)
    if not middle:
        return Unmeasured(path, "the middle sheet was not found")
    height, width = raw.shape
    lines = 2 * height
    corner, scale, _ = sharpness.layout(raw, middle)
    edges: list[Edge] = []
    centre = sharpness.measure(raw, middle, 1, edges).get("centre")
    dots = texture(raw, middle) if centre else None
    far = from_far(raw, middle) if not centre and kind == "finished" else None
    # Hundreds of dots tell the scale more exactly than two squares do, and independently of them.
    apart = dots[2] if dots else far[2] if far else None
    scale /= 1 + (apart or 0)
    known_view: Measured = {
        "path": path,
        "kind": kind,
        "megapixels": height * width / 1e6,
        "scale": scale,
        "crop": page.piece(raw, corner["centre"], scale),
        "view": page.view(raw, corner["centre"], scale),
        "seen": float(np.hypot(height, width)) / scale,
        "tall": height / scale,
        "apart": None if apart is None else 100 * apart,
        "lines": lines,
        "values": {},
    }
    if not centre:
        if far:
            known_view["values"] = {"real": far[0]}
            known_view["curves"] = {"truth": far[1]}
        else:
            known_view["problem"] = "the squares on the middle sheet are not clear enough"
        return known_view
    curves: dict[str, Floats] = {"edges": np.median([edge["curve"] for edge in edges], axis=0)}
    if dots:
        curves |= {"dots": dots[0], "truth": dots[1]}
    values = in_centre(raw, middle, centre, edges, curves)
    whole = chart.locate(green)
    if agrees(raw, middle, whole) and chart.share(whole, green) > 0.45 and complete(raw, whole):
        corner_places, sheet_scale, _ = sharpness.layout(raw, whole)
        known_view["corners"] = [page.piece(raw, corner_places[n], sheet_scale) for n in faults.CORNERS]
        known_view["hung"] = "board" if chart.on_board(whole) else "wall"
        values |= in_corners(raw, whole, green.shape)
    known_view["values"], known_view["curves"] = values, curves
    return known_view


def in_centre(raw: Floats, middle: Found, centre: Point, edges: list[Edge], curves: dict[str, Floats]) -> Values:
    """All values of the middle sheet."""
    height, width = raw.shape
    lines = 2 * height
    dots, truth = curves.get("dots"), curves.get("truth")
    fine = [one["fine"] for one in edges if one["fine"] is not None]
    overshoot = 100 * float(np.median([one["overshoot"] for one in edges]))
    values: Values = {
        "centre": min(faults.level(centre) / width, 0.5) * lines,
        "peaked": min(float(np.median([one["peaked"] for one in edges])), 0.5) * lines,
        "finest": min(float(np.median(fine)), 0.5) * lines if fine else 0.5 * lines,
        "texture": None if dots is None else quality.falls_below(dots) * lines,
        "overshoot": overshoot,
        "real": None if truth is None else quality.falls_below(truth) * lines,
        "kept": None if dots is None else quality.kept(curves["edges"], dots),
        "direction": 200 * (centre[0] - centre[1]) / (centre[0] + centre[1]),
        "false": quality.false_colours(raw, middle),
    }
    if overshoot > 3:
        values["halo"] = float(np.median([one["halo"] for one in edges])) / height * 1000
    for name, seen in curves.items():
        for at in LINES:
            if at <= height * 1.03:
                values[f"{name} {at}"] = 100 * float(np.interp(at / lines, sharpness.GRID, seen))
    return values


def in_corners(raw: Floats, whole: Found, shape: tuple[int, ...]) -> Values:
    """All values that need the four outer sheets."""
    height, width = raw.shape
    values: Values = {}
    sides = sharpness.measure(raw, whole, 1)
    corners = [min(faults.level(sides[n]) / width, 0.5) * 2 * height for n in faults.CORNERS if n in sides]
    if len(corners) == 4:
        values |= {"corners": float(np.median(corners)), "worst": min(corners)}
        values["sideways tilt"], values["upright tilt"] = quality.tilt(sides)
    bent = faults.distortion(raw, whole)
    values["distortion"] = bent["percent"] if bent else None
    values["dark"] = faults.dark_corners(raw, whole)
    values["fringes"] = max(faults.color_fringes(raw, chart.windows(whole, shape)).values()) / height * 1000
    return values


def complete(raw: Floats, whole: Found) -> bool:
    """Whether all squares of the outer sheets are in the photo, not cut off by its border."""
    corner, scale, _ = sharpness.layout(raw, whole)
    height, width = raw.shape
    aside, above = (95 + 28) * scale, 28 * scale
    places = [corner[name] for name in faults.CORNERS]
    return all(aside < x < width - aside and above < y < height - above for x, y in places)


def agrees(raw: Floats, middle: Found, whole: Found) -> bool:
    """Whether the outer sheets lie where the middle one says. Elsewhere, a square beside the disc, or
    something in the room, was taken for one. Bending and a turned camera move them by a few percent."""
    if len(whole.places) < 5:
        return False
    corner, scale, along = sharpness.layout(raw, middle)
    down = np.array([-along[1], along[0]])
    across, below = (side / 2 for side in chart.span(whole))
    for name, (x, y) in zip(faults.CORNERS, ((-1, -1), (1, -1), (-1, 1), (1, 1)), strict=True):
        expected = corner["centre"] + scale * (x * across * along + y * below * down)
        if np.hypot(*(2 * np.array(whole.places[name]) - expected)) > MISPLACED * scale * np.hypot(across, below):
            return False
    return True


def noise_of(one: Path, two: Path) -> Noise | None:
    """Noise from two photos of the same view."""
    images = [load(p) if p.suffix.lower() in RAW else finished(p) for p in (one, two)]
    if images[0].shape != images[1].shape:
        return None
    found = chart.locate_middle(faults.planes(images[0])[1])
    return quality.noise(*images, found) if found else None
