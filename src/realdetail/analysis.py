"""Measurements on undeveloped (RAW) photos. Pixel values are above black, from 0 to 1.

The limits are practical starting points, not Sony's service limits.
"""

import numpy as np
from scipy import ndimage

OK, LOOK, FAULT, UNKNOWN = "ok", "look", "problem", "unknown"


def result(status, title, text, sure="sure", **numbers):
    return {"status": status, "title": title, "text": text, "sure": sure, "numbers": numbers}


def measured(title, text, value, look, fault, **numbers):
    """Grades a value where more is worse. Close to a limit it is less sure."""
    value = float(value)
    status = FAULT if value >= fault else LOOK if value >= look else OK
    near = any(0.7 * limit < value < 1.4 * limit for limit in (look, fault))
    return result(status, title, text, "probably" if near else "sure", value=value, look=look, **numbers)


def unknown(title, text):
    return result(UNKNOWN, title, text, "cannot tell")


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
    text = f"{count} bright and {warm} slightly bright pixels stay in the same place"
    return measured("Stuck bright pixels", text, count, 50, 1000, warm=warm, places=spots)


def light_leak(frames):
    """Slow changes in brightness across the average long dark photo."""
    mean = np.mean(frames, axis=0, dtype=np.float32)
    # Medians of rows of small averages ignore hot pixels.
    small = ndimage.median_filter(blocks(mean, 32), 5)
    spread = float(np.percentile(small, 99.8) - np.median(small)) * 100
    y, x = np.unravel_index(small.argmax(), small.shape)
    where = f"{'top' if y < small.shape[0] / 2 else 'bottom'} {'left' if x < small.shape[1] / 2 else 'right'}"
    text = f"the brightest area ({where}) is {spread:.3f}% of full brightness above the middle value"
    return measured("Light leaks and glow", text, spread, 0.15, 1.0), small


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
    return measured("Lines and bands", text, value, 0.05, 0.3, **worst)


def blocks_1d(frame, axis):
    """Averages small groups along a line, so its median is finer than one step."""
    lines = frame if axis == 1 else frame.T
    width = lines.shape[1] // 16 * 16
    grouped = lines[:, :width].reshape(lines.shape[0], -1, 16).mean(2)
    return grouped if axis == 1 else grouped.T


def noise(frames, iso):
    """Random noise of a dark photo, and the range of brightness it leaves."""
    value = float((frames[0] - frames[1])[::3, ::3].std() / np.sqrt(2))
    stops = float(np.log2(1 / value))
    text = f"{stops:.1f} stops between noise and full brightness, for a single pixel"
    # Without published limits this only serves to compare checks of one camera.
    return result(OK, f"Dynamic range at ISO {iso}", text, value=stops, noise=value)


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
    return measured("Dead dark pixels", f"{total} found", total, 10, 500, places=spots[:10])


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
    darkest = max((spot[2] for spot in spots), default=0)
    if spots:
        text += f", the darkest by {darkest}%"
    outcome = measured("Dust on the sensor", text, count, 1, 30, darkest=darkest, places=spots[:20])
    outcome["sure"] = "sure"  # Seen in the same place in two different photos.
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
    return measured("Even corners", text, spread, 10, 25, **kept)


def aperture_accuracy(wide, narrow, expected):
    """Compares the light at two apertures, after allowing for shutter speeds."""
    stops = float(np.log2(corners(blocks(wide, 8))[0] / corners(blocks(narrow, 8))[0]))
    error = abs(stops - expected)
    text = f"the change in light is off by {error:.2f} stops"
    return measured("Aperture and shutter agree", text, error, 0.5, 1.0)


def shutter(frames, reference):
    """Repeatability and evenness of a fast shutter speed."""
    levels = [corners(blocks(frame, 8))[0] for frame in frames]
    change = (max(levels) - min(levels)) / float(np.mean(levels)) * 100
    ratio = blocks(np.mean(frames, axis=0, dtype=np.float32), 32) / blocks(reference, 32)
    rows = np.median(ratio, axis=1)
    slope = float(rows.max() - rows.min()) / float(np.median(rows)) * 100
    text = f"repeated photos differ by {change:.1f}%; top to bottom varies by {slope:.1f}%"
    # Both limits as one scale, so that the worse one decides.
    outcome = measured("Fast shutter speed", text, max(change / 6, slope / 12), 1, 3, change=change, slope=slope)
    if outcome["status"] != OK:
        outcome["sure"] = "probably"  # Flickering lamps look the same.
    return outcome


# The printed chart


def band(image, fine, coarse):
    return ndimage.gaussian_filter(image, fine) - ndimage.gaussian_filter(image, coarse)


def sharpness(first, second):
    """Fine detail relative to coarse detail, leaving out noise. Also how well the two
    photos of one place match, which is low if the camera moved."""
    fine, coarse = [], []
    for frame in (first, second):
        plane = frame / float(frame.mean())
        for bands, low, high in ((fine, 0.7, 1.6), (coarse, 5, 10)):
            part = band(plane, low, high)[12:-12, 12:-12]
            bands.append(part - part.mean())
    shared = float((fine[0] * fine[1]).mean())
    own = float(np.sqrt((fine[0] ** 2).mean() * (fine[1] ** 2).mean()))
    rough = float((coarse[0] * coarse[1]).mean())
    if own <= 0 or rough <= 0:
        return 0.0, 0.0
    return float(np.sqrt(max(shared, 0) / rough)), shared / own


def shift_between(first, second):
    """How far `second` is moved from `first`, in pixels (x, y), to a fraction of one."""
    a = band(first / float(first.mean()), 1.5, 6)
    b = band(second / float(second.mean()), 1.5, 6)
    moved = np.zeros(2)
    for _ in range(4):
        back = ndimage.shift(b, -moved[::-1], order=1, mode="nearest")
        gy, gx = (g[12:-12, 12:-12].ravel() for g in np.gradient(back))
        difference = (a - back)[12:-12, 12:-12].ravel()
        normal = np.array([[gx @ gx, gx @ gy], [gx @ gy, gy @ gy]])
        moved += np.linalg.solve(normal, [gx @ difference, gy @ difference])
    return moved


def color_fringes(raw, windows):
    """Largest distance between the colours in each corner, in pixels of the photo."""
    red, green, _, blue = planes(raw)
    far = {}
    for name, window in windows.items():
        if name != "centre":
            # Each colour sits on its own pixels, half a step from the green ones.
            r = shift_between(green[window], red[window]) - (0.5, 0)
            b = shift_between(green[window], blue[window]) - (0, -0.5)
            far[name] = 2 * float(max(np.hypot(*r), np.hypot(*b), np.hypot(*(r - b))))
    return far


def lens(shots, windows, raw, zoom):
    """Judges a lens at one zoom from pairs of chart photos, given as {aperture: pair}."""
    table, match = {}, []
    for aperture, pair in shots.items():
        measures = {name: sharpness(pair[0][w], pair[1][w]) for name, w in windows.items()}
        table[str(aperture)] = {name: round(value, 4) for name, (value, _) in measures.items()}
        match += [same for _, same in measures.values()]
    title = f"Corners at {zoom} mm"
    # At a wide aperture a corner may truly have no detail, but not in the centre.
    steady = [sharpness(pair[0][windows["centre"]], pair[1][windows["centre"]])[1] for pair in shots.values()]
    if min(steady) < 0.3:
        return [unknown(title, "the photos are not clear enough, or the camera moved")]
    corner = [name for name in windows if name != "centre"]
    gaps = []
    for aperture, values in table.items():
        usual = float(np.median([values[name] for name in corner]))
        worst = min(corner, key=values.get)
        gaps.append((1 - values[worst] / usual if usual else 0.0, worst, aperture))
    gap, worst, aperture = max(gaps)
    text = f"the {worst} is the softest corner, {gap * 100:.0f}% below the usual corner at f/{aperture}"
    outcomes = [measured(title, text, gap, 0.25, 0.5, sharpness=table)]

    narrow = table[max(table, key=float)]
    wide = table[min(table, key=float)]
    loss = 1 - wide["centre"] / narrow["centre"]
    text = f"the centre has {max(loss, 0) * 100:.0f}% less fine detail wide open than at f/{max(table, key=float)}"
    outcomes.append(measured(f"Centre at {zoom} mm", text, max(loss, 0), 0.4, 0.65))
    far = color_fringes(raw, windows)
    text = f"colours are up to {max(far.values()):.1f} pixels apart in the corners, before correction"
    outcomes.append(measured(f"Colour fringes at {zoom} mm", text, max(far.values()), 5, 10, **far))
    return outcomes
