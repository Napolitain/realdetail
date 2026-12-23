"""Sharpness of lens and sensor together, from slanted edges as in ISO 12233.

Values are MTF50: the finest lines, in line pairs per mm on the sensor, that keep half of
their contrast. Only green pixels are used, undeveloped and unsharpened.
"""

import numpy as np
from chart import EDGE, NAMES, SENSOR, SPAN, SQUARE, TILT
from scipy import ndimage

STEP = 0.25  # pixels between points of the combined edge
GRID = np.linspace(0, 0.5, 65)  # cycles per pixel, for whole curves
GREEN = 0.00055  # mm, wavelength


def edge_mtf50(values, along, across, details=None):
    """MTF50 in cycles per pixel of one edge, or None if it cannot be measured.

    Each pixel has a position along and across the expected edge, in pixels. `details`
    gets the highest contrast, above 1 if software sharpened the edge, and MTF10.
    """
    if len(across) < 100:
        return None  # Too small in the photo.
    reach = float(np.abs(across).max())
    centre = np.zeros(1)
    # Follow the edge, also when the lens bends it slightly. The second pass starts
    # from the first, with the middle of the window on the edge.
    for degree in (1, 2, 2):
        offset = across - np.polyval(centre, along)
        points = []
        for part in np.array_split(np.argsort(along), 12):
            near = np.abs(offset[part]) < reach * 0.7
            profile = binned(values[part][near], offset[part][near], 1.0)
            if profile is None:
                return None
            places, levels = profile
            slope = np.gradient(levels) * np.hanning(len(levels))
            if abs(slope.sum()) < 0.02:
                return None
            shift = float((slope * places).sum() / slope.sum())
            middle = float(along[part].mean())
            points.append((middle, np.polyval(centre, middle) + shift))
        centre = np.polyfit(*np.transpose(points), degree)
    offset = across - np.polyval(centre, along)
    near = np.abs(offset) < reach * 0.7
    step = STEP
    profile = binned(values[near], offset[near], step)
    if profile is None:
        # Short edges of a small chart do not reach every quarter of a pixel.
        step = 2 * STEP
        profile = binned(values[near], offset[near], step)
    if profile is None:
        return None
    places, levels = profile
    spread = np.diff(levels)
    middle = (places[1:] + places[:-1]) / 2
    peak = middle[np.abs(np.convolve(spread, np.ones(5), "same")).argmax()]
    window = np.cos(np.clip((middle - peak) / (reach * 0.6), -1, 1) * np.pi / 2) ** 2
    spectrum = np.abs(np.fft.rfft(spread * window, 4096))
    cycles = np.fft.rfftfreq(4096, step)
    # Averaging into steps and taking differences blur a little: undo that.
    contrast = spectrum / spectrum[0] / np.maximum(np.sinc(cycles * step) ** 2, 0.1)
    below = int(np.argmax(contrast < 0.5))
    if not 0 < below or cycles[below] > 1.2:
        return None
    if details is not None:
        faint = int(np.argmax(contrast < 0.1))
        fine = float(cycles[faint]) if faint and cycles[faint] <= 1.2 else None
        top = int(np.argmax(contrast[:below]))
        half = top + int(np.argmax(contrast[top:] < contrast[top] / 2))
        # Beyond the edge, sharpened photos get a bright line before the plain paper.
        plain = float(np.median(np.concatenate([levels[-8:]])))
        smooth = ndimage.uniform_filter1d(levels, 3)
        over = max(float(smooth.max()) - plain, 0.0)
        details.append({
            "curve": np.interp(GRID, cycles, contrast),
            "halo": float((smooth > plain + over / 2)[places > peak].sum()) * step,
            "peak": float(contrast[top]),
            "fine": fine,
            "peaked": float(cycles[half]),
            "overshoot": over,
        })
    high, low = contrast[below - 1], contrast[below]
    return float(cycles[below - 1] + (high - 0.5) / (high - low) * (cycles[1] - cycles[0]))


def binned(values, places, step):
    """Averages values into steps of position; None if some steps are empty."""
    if len(places) < 20:
        return None
    index = np.floor((places - places.min()) / step).astype(int)
    count = np.bincount(index)
    inner = slice(2, len(count) - 2)
    if len(count) < 9 or (count[inner] == 0).any():
        return None
    mean = np.bincount(index, values)[inner] / count[inner]
    return np.bincount(index, places)[inner] / count[inner], mean


def green_pixels(raw, x, y, reach):
    """Values and positions of the green pixels around a place."""
    top, left = max(int(y - reach), 0), max(int(x - reach), 0)
    part = raw[top : int(y + reach) + 1, left : int(x + reach) + 1]
    rows, columns = np.mgrid[top : top + part.shape[0], left : left + part.shape[1]]
    full = getattr(raw, "green", None)
    if full is not None:
        part = full[top : top + part.shape[0], left : left + part.shape[1]]
        return part.ravel().astype(float), columns.ravel().astype(float), rows.ravel().astype(float)
    green = (rows + columns) % 2 == 1
    return part[green].astype(float), columns[green].astype(float), rows[green].astype(float)


def centred(raw, x, y, reach):
    """The middle of the dark shape near a place, or None. Bent lines move shapes."""
    for _ in range(6):
        values, columns, rows = green_pixels(raw, x, y, reach)
        if len(values) < 100:
            return None
        inside = values < np.percentile(values, [10, 95]).mean()
        x, y = columns[inside].mean(), rows[inside].mean()
    return float(x), float(y)


def square(raw, x, y, scale, details=None):
    """MTF50 of the four sides of a printed square: (sideways, up and down) lists."""
    place = centred(raw, x, y, (SQUARE / 2 + 6) * scale)
    if place is None:
        return [], []
    values, columns, rows = green_pixels(raw, *place, (SQUARE / 2 + 6) * scale)
    if len(values) < 1000:
        return [], []
    dark, bright = np.percentile(values, [10, 95])
    if bright - dark < 0.05 or bright > 0.95:
        return [], []
    inside = values < (dark + bright) / 2
    columns, rows = columns - columns[inside].mean(), rows - rows[inside].mean()
    values = (values - dark) / (bright - dark)
    angle = np.radians(TILT)
    right, down = columns * np.cos(angle) + rows * np.sin(angle), rows * np.cos(angle) - columns * np.sin(angle)
    sides = ([], [])
    reach = EDGE * scale
    # Bending also changes its size and slant, differently along each direction.
    shapes = []
    for one, other in ((right, down), (down, right)):
        strip = inside & (np.abs(other) < 10 * scale) & (np.abs(one) < 25 * scale)
        if strip.sum() < 100:
            return [], []
        slant = float(np.polyfit(other[strip], one[strip], 1)[0])
        shapes.append((slant, float((one - slant * other)[strip].std() * 3**0.5)))
    for direction, (across, along) in enumerate(((right, down), (down, right))):
        for sign in (-1, 1):
            slant, half = shapes[direction]
            distance = ((across - slant * along) * sign - half) / np.hypot(1, slant)
            length = shapes[1 - direction][1] - 6 * scale
            near = (np.abs(distance) < reach) & (np.abs(along) < length)
            found = edge_mtf50(values[near], along[near], distance[near], details)
            if found:
                sides[direction].append(found)
    return sides


def layout(raw, found):
    """Places of the discs in photo pixels, pixels per mm, and the direction of the rows."""
    # `found` counts pixels of one colour, which are two photo pixels apart.
    corner = {name: 2 * np.array(found[name]) for name in NAMES if name in found}
    if len(corner) == 1:
        # Only the middle sheet: its two squares are 190 mm apart.
        scale = 2 * found["scale"]
        sides = [centred(raw, *(corner["centre"] + (way * 95 * scale, 0)), 28 * scale) for way in (-1, 1)]
        along = np.subtract(sides[1], sides[0]) if None not in sides else np.array([190 * scale, 0])
        return corner, float(np.hypot(*along)) / 190, along / np.hypot(*along)
    along = (corner["top right"] - corner["top left"] + corner["bottom right"] - corner["bottom left"]) / 2
    return corner, float(np.hypot(*along)) / SPAN[0], along / np.hypot(*along)


def measure(raw, found, sensor=SENSOR, details=None):
    """MTF50 at each sheet: {name: (sideways, up and down)} in line pairs per mm."""
    per_mm = raw.shape[1] / sensor
    corner, scale, along = layout(raw, found)
    results = {}
    for name in corner:
        edges = []
        sides = ([], [])
        for way in (-1, 1):
            x, y = corner[name] + way * 95 * scale * along
            for total, some in zip(sides, square(raw, x, y, scale, edges), strict=True):
                total += some
        if details is not None:
            details += [edge | {"place": name} for edge in edges]
        if min(map(len, sides)) >= 2:
            results[name] = tuple(float(np.median(side)) * per_mm for side in sides)
    return results


def limit(aperture, width, sensor=SENSOR):
    """MTF50 of a perfect lens on this sensor: only diffraction and the size of a pixel."""
    per_mm = width / sensor
    lines = np.linspace(1, 1200, 12000)
    x = np.minimum(lines * GREEN * float(aperture), 1)
    contrast = 2 / np.pi * (np.arccos(x) - x * np.sqrt(1 - x**2)) * np.abs(np.sinc(lines / per_mm))
    return float(lines[np.argmax(contrast < 0.5)])
