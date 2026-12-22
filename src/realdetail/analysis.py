"""Measurements on undeveloped (RAW) photos. Pixel values are above black, from 0 to 1.

The limits are practical starting points, not Sony's service limits.
"""

import numpy as np
from scipy import ndimage

OK, LOOK, FAULT = "ok", "look", "problem"


def result(status, title, text, **numbers):
    return {"status": status, "title": title, "text": text, "numbers": numbers}


def grade(value, look, fault):
    return FAULT if value >= fault else LOOK if value >= look else OK


def planes(raw):
    """The four colour planes of a Bayer image."""
    height, width = raw.shape[0] // 2 * 2, raw.shape[1] // 2 * 2
    return [raw[y:height:2, x:width:2] for y in (0, 1) for x in (0, 1)]


def blocks(image, size):
    height, width = (side // size * size for side in image.shape)
    cut = image[:height, :width]
    return cut.reshape(height // size, size, width // size, size).mean((1, 3))


def places(mask, limit=10):
    """Largest groups in a mask, as (x, y, area)."""
    labels, count = ndimage.label(mask, np.ones((3, 3)))
    if not count:
        return 0, []
    areas = np.bincount(labels.ravel())[1:]
    centres = ndimage.center_of_mass(mask, labels, range(1, count + 1))
    order = np.argsort(-areas)[:limit]
    return count, [(int(centres[i][1]), int(centres[i][0]), int(areas[i])) for i in order]


# Lens cap on


def hot_pixels(frames):
    """Pixels bright in every long dark photo. Radiation and noise do not repeat."""
    steady = np.minimum.reduce(frames)
    level = float(np.median(steady))
    warm = int((steady > level + 0.05).sum())
    count, spots = places(steady > level + 0.25)
    status = grade(count, 50, 1000)
    text = f"{count} bright and {warm} slightly bright pixels stay in the same place"
    return result(status, "Stuck bright pixels", text, bright=count, warm=warm, places=spots)


def light_leak(frames):
    """Slow changes in brightness across the average long dark photo."""
    mean = np.mean(frames, axis=0, dtype=np.float32)
    # Medians of rows of small averages ignore hot pixels.
    small = ndimage.median_filter(blocks(mean, 32), 5)
    spread = float(np.percentile(small, 99.8) - np.median(small)) * 100
    y, x = np.unravel_index(small.argmax(), small.shape)
    where = f"{'top' if y < small.shape[0] / 2 else 'bottom'} {'left' if x < small.shape[1] / 2 else 'right'}"
    text = f"the brightest area ({where}) is {spread:.3f}% of full brightness above the middle value"
    return result(grade(spread, 0.15, 1.0), "Light leaks and glow", text, percent=spread), small


def banding(frames):
    """Lines that repeat in the same rows or columns of short dark photos."""
    worst = {}
    for axis, name in ((1, "rows"), (0, "columns")):
        lines = [np.median(blocks_1d(frame, axis), axis=axis) for frame in frames]
        flat = [line - ndimage.median_filter(line, 101) for line in lines]
        steady = np.minimum(np.abs(flat[0]), np.abs(flat[1])) * (np.sign(flat[0]) == np.sign(flat[1]))
        worst[name] = float(steady.max()) * 100
    value = max(worst.values())
    text = f"the strongest repeated line differs by {value:.3f}% of full brightness"
    return result(grade(value, 0.05, 0.3), "Lines and bands", text, **worst)


def blocks_1d(frame, axis):
    """Averages small groups along a line, so its median is finer than one step."""
    lines = frame if axis == 1 else frame.T
    width = lines.shape[1] // 16 * 16
    grouped = lines[:, :width].reshape(lines.shape[0], -1, 16).mean(2)
    return grouped if axis == 1 else grouped.T


def noise(frames):
    value = float((frames[0] - frames[1])[::3, ::3].std() / np.sqrt(2)) * 100
    text = f"{value:.4f}% of full brightness; compare it with later checks of this camera"
    return result(OK, "Noise in short dark photos", text, percent=value)


# An evenly lit, defocused wall


def dead_pixels(frames):
    """Pixels much darker than their neighbours of the same colour, in every photo."""
    spots, total = [], 0
    for index in range(4):
        dark = None
        for frame in frames:
            plane = planes(frame)[index]
            mask = plane < 0.6 * ndimage.uniform_filter(plane, 7)
            dark = mask if dark is None else dark & mask
        count, found = places(dark)
        total += count
        spots += [(2 * x + index % 2, 2 * y + index // 2, area) for x, y, area in found]
    return result(grade(total, 10, 500), "Dead dark pixels", f"{total} found", count=total, places=spots[:10])


def evened(frame):
    """Brightness relative to the surroundings, at a quarter of the size."""
    small = blocks(frame, 4)
    around = ndimage.uniform_filter(ndimage.uniform_filter(small, 81), 81)
    return ndimage.gaussian_filter(small / around, 1.5)


def dust(first, second):
    """Soft dark spots that stay in place although the camera was pointed elsewhere."""
    maps = [evened(first), evened(second)]
    limit = max(0.012, *(6 * 1.4826 * float(np.median(np.abs(m - np.median(m)))) for m in maps))
    mask = (maps[0] < 1 - limit) & (maps[1] < 1 - limit)
    mask = ndimage.binary_opening(mask, np.ones((3, 3)))
    count, spots = places(mask, 50)
    spots = [(x * 4, y * 4, round(100 * float(1 - np.maximum(*maps)[y, x]), 1)) for x, y, _ in spots]
    text = f"{count} spots (seen only at small apertures such as f/16)"
    outcome = result(grade(count, 1, 30), "Dust or marks on the sensor", text, count=count, places=spots[:20])
    return outcome, np.minimum(*maps), spots


def corners(image):
    """Brightness of the centre and the four corners."""
    height, width = image.shape
    h, w = height // 12, width // 12
    middle = image[height // 2 - h : height // 2 + h, width // 2 - w : width // 2 + w]
    parts = {
        "top left": image[:h, :w],
        "top right": image[:h, -w:],
        "bottom left": image[-h:, :w],
        "bottom right": image[-h:, -w:],
    }
    centre = float(np.median(middle))
    return centre, {name: float(np.median(part)) / centre for name, part in parts.items()}


def shading(wide, narrow):
    """Corner darkness at f/2.8 compared with f/16, which cancels uneven light."""
    _, open_corners = corners(blocks(wide, 8))
    _, closed_corners = corners(blocks(narrow, 8))
    kept = {name: open_corners[name] / closed_corners[name] for name in open_corners}
    spread = (max(kept.values()) - min(kept.values())) * 100
    text = f"the four corners differ by {spread:.1f} points ({min(kept, key=kept.get)} is darkest)"
    return result(grade(spread, 10, 25), "Even corners", text, spread=spread, **kept)


def aperture_accuracy(wide, narrow, expected):
    """Compares the light at two apertures, after allowing for shutter speeds."""
    measured = float(np.log2(corners(blocks(wide, 8))[0] / corners(blocks(narrow, 8))[0]))
    error = abs(measured - expected)
    text = f"the change in light is off by {error:.2f} stops"
    return result(grade(error, 0.5, 1.0), "Aperture and shutter agree", text, stops=error)


def shutter(frames, reference):
    """Repeatability and evenness of a fast shutter speed."""
    levels = [corners(blocks(frame, 8))[0] for frame in frames]
    change = (max(levels) - min(levels)) / float(np.mean(levels)) * 100
    ratio = blocks(np.mean(frames, axis=0, dtype=np.float32), 32) / blocks(reference, 32)
    rows = np.median(ratio, axis=1)
    slope = float(rows.max() - rows.min()) / float(np.median(rows)) * 100
    status = max(grade(change, 6, 20), grade(slope, 12, 35), key=[OK, LOOK, FAULT].index)
    text = f"repeated photos differ by {change:.1f}%; top to bottom varies by {slope:.1f}%"
    if status != OK:
        text += " (lamps flicker and cause this too: repeat in daylight before worrying)"
    return result(status, "Fast shutter speed", text, change=change, slope=slope)


# A detailed, flat subject on a steady support


def detail(first, second):
    """Fine detail shared by two photos of one place, which leaves out their noise."""
    bands = []
    for frame in (first, second):
        plane = frame / float(frame.mean())
        band = ndimage.gaussian_filter(plane, 0.8) - ndimage.gaussian_filter(plane, 2.0)
        bands.append(band[8:-8, 8:-8] - band[8:-8, 8:-8].mean())
    shared = float((bands[0] * bands[1]).mean())
    own = float(np.sqrt((bands[0] ** 2).mean() * (bands[1] ** 2).mean()))
    return np.sqrt(max(shared, 0)), shared / own if own else 0.0


def zones(raw):
    green = planes(raw)[1]
    height, width = green.shape
    h, w = height // 5, width // 5
    row, column = (height - h) // 2, (width - w) // 2
    starts = {
        "centre": (row, column),
        "top left": (0, 0),
        "top right": (0, width - w),
        "bottom left": (height - h, 0),
        "bottom right": (height - h, width - w),
    }
    return {name: green[y : y + h, x : x + w] for name, (y, x) in starts.items()}


def lens(wide, narrow):
    """Sharpness at f/2.8 relative to f/8, which cancels differences in the subject."""
    wide, narrow = [zones(f) for f in wide], [zones(f) for f in narrow]
    kept, unclear = {}, []
    for name in wide[0]:
        open_detail, _ = detail(wide[0][name], wide[1][name])
        closed_detail, match = detail(narrow[0][name], narrow[1][name])
        # Little shared detail means a plain subject or a camera that moved.
        if match < 0.3 or closed_detail == 0:
            unclear.append(name)
        else:
            kept[name] = open_detail / closed_detail
    if unclear:
        text = f"cannot tell: too little detail, or the camera moved ({', '.join(unclear)})"
        return result(LOOK, "Lens sharpness", text, retry=True, **kept)
    edges = {name: value for name, value in kept.items() if name != "centre"}
    worst = min(edges, key=edges.get)
    gap = 1 - edges[worst] / float(np.median(list(edges.values())))
    text = f"{worst} is the softest corner, {gap * 100:.0f}% below the usual corner"
    if gap >= 0.25:
        text += " (the camera may have been at an angle: repeat before worrying)"
    return result(grade(gap, 0.25, 0.5), "Lens sharpness", text, gap=gap, **kept)


def autofocus(shots):
    """Compares repeated autofocus photos of one subject."""
    values = []
    for shot in shots:
        centre = zones(shot)["centre"]
        values.append(detail(centre, centre)[0])
    loss = 1 - min(values) / max(values)
    text = f"the softest of {len(values)} photos has {loss * 100:.0f}% less detail than the sharpest"
    return result(grade(loss, 0.2, 0.5), "Autofocus repeats", text, loss=loss)
