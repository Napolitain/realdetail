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

ALL_CORNERS = ["top left", "top right", "bottom left", "bottom right"]


def band(image, fine, coarse):
    return ndimage.gaussian_filter(image, fine) - ndimage.gaussian_filter(image, coarse)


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


def level(sides):
    """One sharpness from the sideways and the up and down one."""
    return float(np.sqrt(sides[0] * sides[1]))


def sharpened(peaks, zoom):
    """Tells software sharpening: it lifts contrast above that of large shapes."""
    extra = max(float(np.median(peaks)) - 1, 0)
    text = f"software raised the contrast of edges by {extra * 100:.0f}%"
    return measured(f"Sharpened RAW at {zoom} mm", text, extra, 0.08, 0.25)


def lens(focused, others, limits, fringes, zoom, centre=False):
    """Judges lens and sensor at one zoom, from the MTF50 of chart photos.

    `focused` holds photos at the widest aperture, each focused again; `others` maps
    narrower apertures to their photos; `limits` maps every aperture to what a perfect
    lens would reach. Returns results and a table of {aperture: {place: MTF50}}.
    """
    widest, narrowest = min(limits, key=float), max(limits, key=float)
    everything = [*focused, *(photo for photos in others.values() for photo in photos)]
    if any("centre" not in photo for photo in everything):
        return [unknown(f"Sharpness at {zoom} mm", "the squares on the middle sheet are not clear enough")], {}
    uneven = float(np.median([abs(np.log2(p["centre"][0] / p["centre"][1])) for p in everything]))
    if uneven > 0.5:
        text = "photos are blurred in one direction: the camera or the wall moved, or the tripod is not steady"
        return [unknown(f"Sharpness at {zoom} mm", text)], {}

    # The best focused photo shows what the lens can do.
    centres = [level(photo["centre"]) for photo in focused]
    photos = {widest: [focused[int(np.argmax(centres))]]} | others
    table = {}
    for aperture, taken in photos.items():
        names = set.intersection(*(set(photo) for photo in taken))
        table[aperture] = {n: round(float(np.mean([level(p[n]) for p in taken])), 1) for n in sorted(names)}
    outcomes = []

    best = max(table, key=lambda aperture: table[aperture]["centre"])
    reached = {aperture: table[aperture]["centre"] / limits[aperture] for aperture in table}
    text = (
        f"the centre is sharpest at f/{best}: {table[best]['centre']:.0f} line pairs per mm, "
        f"{reached[best] * 100:.0f}% of what physics allows"
    )
    if others:
        text += f"; f/{widest}: {table[widest]['centre']:.0f}"
    else:
        text = text.replace("is sharpest at", "reaches, at")
    title = f"Sharpness at {zoom} mm"
    if max(reached.values()) > 1.1:
        return [unknown(title, "sharper than physically possible, so the measurement went wrong")], {}
    outcomes.append(measured(title, text, 1 - max(reached.values()), 0.4, 0.6, best=table[best]["centre"]))

    if others:
        loss = max(1 - table[widest]["centre"] / table[best]["centre"], 0)
        text = f"the centre is {loss * 100:.0f}% softer at f/{widest} than at f/{best}"
        outcomes.append(measured(f"Wide open at {zoom} mm", text, loss, 0.4, 0.65))

    corner = [name for name in table[narrowest] if name != "centre"]
    if centre:
        pass  # The other sheets are outside the photo.
    elif len(corner) < 4 or any(len(values) < 5 for values in table.values()):
        # A corner too soft to measure at all is itself a finding, unless all are.
        lost = {name for values in table.values() for name in ALL_CORNERS if name not in values}
        text = f"no clear edges in the {', '.join(sorted(lost))}: very soft, or the sheet is badly lit or curled"
        outcomes.append(unknown(f"Corners at {zoom} mm", text))
    else:
        gaps = []
        for aperture, values in table.items():
            worst = min(corner, key=values.get)
            gaps.append((1 - values[worst] / float(np.median([values[n] for n in corner])), worst, aperture))
        gap, worst, aperture = max(gaps)
        text = f"the {worst} is the softest corner, {gap * 100:.0f}% below the usual corner at f/{aperture}"
        outcomes.append(measured(f"Corners at {zoom} mm", text, gap, 0.2, 0.4))
        values = table[narrowest]
        drop = max(1 - float(np.median([values[n] for n in corner])) / values["centre"], 0)
        text = f"the usual corner is {drop * 100:.0f}% softer than the centre at f/{narrowest}"
        outcomes.append(measured(f"All corners at {zoom} mm", text, drop, 0.45, 0.7))

    missed = 1 - min(centres) / max(centres)
    text = f"of {len(centres)} photos, the worst focused is {missed * 100:.0f}% softer than the best"
    outcomes.append(measured(f"Autofocus at {zoom} mm", text, missed, 0.2, 0.45))
    if fringes:
        far = max(fringes.values())
        text = f"colours are up to {far:.1f} pixels apart in the corners, before correction"
        outcomes.append(measured(f"Colour fringes at {zoom} mm", text, far, 5, 10, **fringes))
    return outcomes, table
