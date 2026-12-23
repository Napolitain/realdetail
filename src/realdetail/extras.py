"""More measurements from the same chart photos, and two cameras side by side."""

import numpy as np
from chart import DISC, NAMES, SPAN
from scipy import ndimage, optimize
from sharpness import centred, green_pixels, layout

FAIR = 8e6  # pixels: grain is given as if every photo had this many
PAPER = 0.4  # brightness of white paper that grain is given for


def distortion(raw, found):
    """How much further in a corner of the photo lies than without bending, in %, and how
    sure that is. Negative: lines bend outwards (barrel).

    The three shapes on one sheet are exactly 95 mm apart, but sheets are hung by hand, so
    each may be a little moved and turned.
    """
    corner, scale, along = layout(raw, found)
    height, width = raw.shape
    points, sheet, offsets = [], [], []
    for number, name in enumerate(NAMES):
        for side in (-95, 0, 95):
            reach = 28 if side else DISC + 5
            place = centred(raw, *(corner[name] + side * scale * along), reach * scale)
            if place is None:
                continue
            points.append(place)
            sheet.append(number)
            offsets.append(side)
    if len(points) < 12:
        return None
    seen = (np.array(points) - (width / 2, height / 2)) / (width / 2)
    sheet, offsets = np.array(sheet), np.array(offsets, float)
    hung = np.array([(-1, -1), (1, -1), (-1, 1), (1, 1), (0, 0)]) * np.array(SPAN) / 2
    far = (seen**2).sum(1)

    def differences(values):
        view, bend, moved, turned = values[:8], values[8], values[9:19].reshape(5, 2), values[19:]
        flat = seen * (1 + bend * far)[:, None]
        depth = 1 + (flat @ view[6:8])
        wall = np.stack([flat @ view[0:2] + view[2], flat @ view[3:5] + view[5]], 1) / depth[:, None] * 1000
        angle = np.radians(turned[sheet])
        real = hung[sheet] + moved[sheet]
        real = real + offsets[:, None] * np.stack([np.cos(angle), np.sin(angle)], 1)
        # Expected errors: 0.3 mm for a shape on its sheet, 5 mm and 1 degree in hanging.
        return np.concatenate([((wall - real) / 0.3).ravel(), moved.ravel() / 5, turned])

    begin = np.zeros(24)
    begin[0] = begin[4] = width / 2 / scale / 1000
    best = optimize.least_squares(differences, begin, x_scale="jac")
    spread = float(np.sqrt(np.linalg.pinv(best.jac.T @ best.jac)[8, 8]))
    edge = 1 + (height / width) ** 2
    bend = float(best.x[8])
    return {"percent": 100 * (1 / (1 + bend * edge) - 1), "unsure": 100 * spread * edge}


def paper(raw, place, scale):
    """The green pixels of the white ring around a disc."""
    values, columns, rows = green_pixels(raw, *place, 24 * scale)
    distance = np.hypot(columns - place[0], rows - place[1])
    return values[(distance > 18 * scale) & (distance < 23 * scale)]


def dark_corners(raw, found):
    """How much darker the paper is in the corner sheets than in the middle, in stops."""
    corner, scale, _ = layout(raw, found)
    light = {name: float(np.median(paper(raw, corner[name], scale))) for name in NAMES}
    return float(np.log2(light["centre"] / np.mean([light[name] for name in NAMES[:4]])))


def grain(first, second, found, seconds):
    """Noise of white paper, from what differs between two photos of it.

    Returns the grain in % of the brightness, for equally bright photos of equal size; how
    much light is collected per second, in stops; and whether neighbours are alike, which
    shows that software smoothed the noise.
    """
    corner, scale, _ = layout(first, found)
    x, y = corner["centre"]
    one, two = (paper(raw, (x, y), scale) for raw in (first, second))
    level = float((one.mean() + two.mean()) / 2)
    change = one / one.mean() - two / two.mean()
    # Outliers, such as something moving, must not count.
    noise = float(np.median(np.abs(change - np.median(change)))) * 1.4826 / 2**0.5
    whole = noise * np.sqrt(FAIR / first.size)
    reach = round(12 * scale)
    # Left of the ring's centre line there is a plain piece of paper, 5 mm wide.
    top, left = round(y) - reach // 4, round(x - 23 * scale)
    window = (slice(top // 2 * 2, None), slice(left // 2 * 2, None))
    size = (reach // 2 // 2 * 2, round(5 * scale) // 2 * 2)
    pieces = [raw[window][: size[0], : size[1]][0::2, 1::2] for raw in (first, second)]
    part = pieces[0] / pieces[0].mean() - pieces[1] / pieces[1].mean()
    part = part - ndimage.uniform_filter(part, 9)
    alike = float((part[:, 1:] * part[:, :-1]).mean() / part.var())
    return {
        "grain": 100 * whole * float(np.sqrt(level / PAPER)),
        "light": float(np.log2(1 / whole**2 / seconds)),
        "smoothed": alike > 0.15,
    }


def collect(photos, found, seconds, edges, fringes):
    """Everything beyond MTF50, from photos taken with the same settings."""
    height = photos[0].shape[0]
    fine = [edge["fine"] for edge in edges if edge["place"] == "centre" and edge["fine"]]
    whole = "top left" in found
    bent = distortion(photos[0], found) if whole else None
    extra = {
        # Lines finer than two pixels cannot be recorded, however good the lens.
        "finest": min(float(np.median(fine)), 0.5) * height * 2 if fine else None,
        "distortion": bent["percent"] if bent else None,
        "distortion unsure": bent["unsure"] if bent else None,
        "dark corners": dark_corners(photos[0], found) if whole else None,
        "fringes": max(fringes.values()) / height * 1000 if fringes else None,
        "sharpened": max(float(np.median([edge["peak"] for edge in edges])) - 1, 0),
    }
    extra |= grain(photos[-2], photos[-1], found, seconds)
    return {key: round(v, 3) if isinstance(v, float) else v for key, v in extra.items()}


def lines(extra):
    """The further measurements in words, for one zoom."""
    said = []
    if extra.get("finest"):
        said.append(f"Finest visible detail in the centre: {extra['finest']:.0f} LW/PH.")
    if extra.get("distortion") is not None:
        way = "barrel" if extra["distortion"] < 0 else "pincushion"
        said.append(
            f"Distortion before correction: {abs(extra['distortion']):.1f}% ({way}), "
            f"give or take {2 * extra['distortion unsure']:.1f}."
        )
    if extra["dark corners"] is not None:
        said.append(f"Corner sheets are {extra['dark corners']:.1f} stops darker, including uneven light on the wall.")
    said.append(f"Grain of white paper: {extra['grain']:.2f}%, for photos of equal size and brightness.")
    if extra["smoothed"]:
        said.append("Software smoothed the noise in these RAW files, so the grain is flattered.")
    return [f"- {text}" for text in said]


def numbers(data, zoom):
    """The values to compare for one camera."""
    entry = data["sharpness"][zoom]
    extra, table, tall = entry["extra"], entry["measured"], entry["height"] * 2  # Line widths: two for each line pair.
    best = max(table, key=lambda aperture: table[aperture]["centre"])
    corners = [value for name, value in table[best].items() if name != "centre"]
    middle, corner = table[best]["centre"] * tall, float(np.median(corners)) * tall if len(corners) == 4 else None
    missed = next((i["numbers"]["value"] for i in data["steps"][f"lens-{zoom}"] if i["title"][:9] == "Autofocus"), None)
    return {
        "best": best,
        "centre": middle,
        "corner": corner,
        "finest": extra["finest"],
        "drop": 100 * max(1 - corner / middle, 0) if corner else None,
        "uneven": 100 * (1 - min(corners) / float(np.median(corners))) if corner else None,
        "fringes": extra["fringes"],
        "missed": None if missed is None else 100 * missed,
        "distortion": None if extra["distortion"] is None else abs(extra["distortion"]),
        "dark": None if extra["dark corners"] is None else max(extra["dark corners"], 0),
        "grain": extra["grain"],
        "light": extra["light"],
    }


# Name, key, unit, decimals, whether higher is better, and the smallest difference that counts:
# as a share of the value if it starts with x.
ROWS = [
    ("Detail in the centre (MTF50)", "centre", "LW/PH", 0, True, "x0.05"),
    ("Detail in the corners (MTF50)", "corner", "LW/PH", 0, True, "x0.05"),
    ("Finest visible detail (MTF10)", "finest", "LW/PH", 0, True, "x0.05"),
    ("Corners softer than the centre", "drop", "%", 0, False, "5"),
    ("Softest corner below the others", "uneven", "%", 0, False, "5"),
    ("Colour fringes, share of the height", "fringes", "per 1000", 2, False, "0.2"),
    ("Worst focus of three", "missed", "% softer", 0, False, "5"),
    ("Distortion", "distortion", "%", 1, False, "0.5"),
    ("Dark corners", "dark", "stops", 1, False, "0.2"),
    ("Grain", "grain", "%", 2, False, "x0.1"),
]


def compare(first, second, zoom_first, zoom_second):
    """Two checks side by side, as Markdown."""
    pair = [numbers(first, zoom_first), numbers(second, zoom_second)]
    names = [first["lens"], second["lens"]]
    if names[0] == names[1]:
        names = [f"{names[0]} (first)", f"{names[1]} (second)"]
    text = [f"# {names[0]} and {names[1]}", ""]
    text += [f"| | {names[0]}, {zoom_first} mm | {names[1]}, {zoom_second} mm | Better |", "|---|---|---|---|"]
    wins = [0, 0]
    for title, key, unit, decimals, higher, enough in ROWS:
        values = [numbers[key] for numbers in pair]
        cells = ["not measured" if v is None else f"{round(v, decimals) + 0:.{decimals}f} {unit}" for v in values]
        better = "-"
        if None not in values:
            gap = abs(values[0] - values[1])
            least = float(enough[1:]) * max(values) if enough.startswith("x") else float(enough)
            winner = values.index(max(values) if higher else min(values))
            better = names[winner] if gap > least else "equal"
            wins[winner] += gap > least
        text.append(f"| {title} | {' | '.join(cells)} | {better} |")
    text += ["", f"Better in: {names[0]} {wins[0]}, {names[1]} {wins[1]}, of {len(ROWS)}.", ""]
    stops = pair[0]["light"] - pair[1]["light"]
    more = names[0] if stops > 0 else names[1]
    text.append(f"- In the same light, {more} collects {2 ** abs(stops):.1f} times as much light per second.")
    text.append(f"- Detail is at the sharpest aperture: f/{pair[0]['best']} and f/{pair[1]['best']}.")
    text.append("- LW/PH: line widths per picture height, the usual unit in reviews. Higher is better there, lower everywhere else.")
    text.append("- All from RAW files: finished JPEG photos are corrected, sharpened and smoothed by software.")
    text.append("- Dark corners and light per second only compare if wall and light were the same.")
    for name, data, zoom in zip(names, (first, second), (zoom_first, zoom_second), strict=True):
        extra = data["sharpness"][zoom]["extra"]
        if extra["sharpened"] > 0.08:
            text.append(f"- **{name} sharpened its RAW files**, so its detail is flattered.")
        if extra["smoothed"]:
            text.append(f"- **{name} smoothed the noise in its RAW files**, so grain and light are flattered.")
    return "\n".join(text) + "\n"
