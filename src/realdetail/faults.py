"""Bending, dark corners and colour fringes, from the five sheets of the chart."""

from typing import NamedTuple

import numpy as np
from scipy import ndimage, optimize

from realdetail.chart import DISC, NAMES, span
from realdetail.shapes import Bend, Floats, Found, Point
from realdetail.sharpness import centred, green_pixels, layout

CORNERS = NAMES[:4]


def planes(raw: Floats) -> list[Floats]:
    """The four colour planes of a Bayer image."""
    height, width = raw.shape[0] // 2 * 2, raw.shape[1] // 2 * 2
    return [raw[y:height:2, x:width:2] for y in (0, 1) for x in (0, 1)]


def band(image: Floats, fine: float, coarse: float) -> Floats:
    return ndimage.gaussian_filter(image, fine) - ndimage.gaussian_filter(image, coarse)


def shift_between(first: Floats, second: Floats) -> Floats:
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


def color_fringes(raw: Floats, windows: dict[str, tuple[slice, slice]]) -> dict[str, float]:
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


def level(sides: Point) -> float:
    """One sharpness from the sideways and the up and down one."""
    return float(np.sqrt(sides[0] * sides[1]))


class Fit(NamedTuple):
    """How the wall lies in a photo: eight numbers of the perspective from the photo, in half
    photo widths from its middle, to the wall in m; the bending; and how unsure all nine are."""

    view: Floats
    bend: float
    unsure: Floats  # covariance


def distortion(raw: Floats, found: Found) -> Bend | None:
    """How much further in a corner of the photo lies than without bending, in %, and how
    sure that is. Negative: lines bend outwards (barrel)."""
    fit = perspective(raw, found)
    if fit is None:
        return None
    height, width = raw.shape
    edge = 1 + (height / width) ** 2
    spread = float(np.sqrt(fit.unsure[8, 8]))
    return {"percent": 100 * (1 / (1 + fit.bend * edge) - 1), "unsure": 100 * spread * edge}


def perspective(raw: Floats, found: Found) -> Fit | None:
    """Fits perspective and bending to the shapes of the five sheets.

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
    hung = np.array([(-1, -1), (1, -1), (-1, 1), (1, 1), (0, 0)]) * np.array(span(found)) / 2
    far = (seen**2).sum(1)

    def differences(values: Floats) -> Floats:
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
    return Fit(best.x[:8], float(best.x[8]), np.linalg.pinv(best.jac.T @ best.jac)[:9, :9])


def paper(raw: Floats, place: Floats, scale: float) -> Floats:
    """The green pixels of the white ring around a disc."""
    values, columns, rows = green_pixels(raw, *place, 24 * scale)
    distance = np.hypot(columns - place[0], rows - place[1])
    return values[(distance > 18 * scale) & (distance < 23 * scale)]


def dark_corners(raw: Floats, found: Found) -> float:
    """How much darker the paper is in the corner sheets than in the middle, in stops."""
    corner, scale, _ = layout(raw, found)
    light = {name: float(np.median(paper(raw, corner[name], scale))) for name in NAMES}
    return float(np.log2(light["centre"] / np.mean([light[name] for name in NAMES[:4]])))
