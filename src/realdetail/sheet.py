"""Where a camera stood, from how much smaller the far side of the chart looks.

If all five sheets are in view, they tell. They hang some mm off, which looks like a turned camera by up
to a degree, but in the same way for every camera and zoom.

In zoomed photos only the middle sheet is left. Every dot on it is known, so pieces of the photo are laid
over the drawing. It is six times smaller, so what a lens bends counts more: on one tripod, the lenses
of a phone differed by about a degree, and one by two.
"""

from typing import NamedTuple

import numpy as np
from scipy import optimize

from realdetail import chart, faults, match, photos, sharpness
from realdetail.raw import green_of
from realdetail.shapes import Floats, Found, Point

ACROSS, DOWN = 7, 5  # pieces of the sheet to compare
FEWEST = 12
NEAR = 20  # mm between the places to look for a disc
CLEAR = 2.5  # pixels for each mm, from where on the middle sheet alone is enough
STEEP = 1e-4  # makes the numbers of the fit similar in size
USUAL = 0.05  # mm that a piece may be off, by printing and paper


class Stand(NamedTuple):
    """Where a camera stood, in parts of its distance. Multiply by the distance for mm."""

    turn: Point  # change of the distance for each mm to the right and down: the angle
    aim: Point  # mm from the middle of the chart to where the camera pointed
    unsure: float  # of `turn`


def pieces(raw: Floats, middle: Found) -> tuple[Floats, Floats]:
    """Places in the photo, in mm from its middle, and what is printed there, in mm on the sheet."""
    corner, scale, along = sharpness.layout(raw, middle)
    centre, down = corner["centre"], np.array([-along[1], along[0]])
    block = 64 if scale < 2.5 else 128 if scale < 9 else 192
    size = block / scale / 2 + 1
    wide, tall = chart.SHEET[0] / 2 - 8 - size, chart.SHEET[1] / 2 - 8 - size
    seen: list[Floats] = []
    drawn: list[Floats] = []
    if tall < 20:
        return np.array(seen), np.array(drawn)
    height, width = raw.shape
    full = green_of(raw)
    printed = photos.smooth_drawing(photos.dots_in_pixel(scale))
    rows, columns = np.mgrid[0:block, 0:block].astype(float)
    for y in np.linspace(-tall, tall, DOWN):
        for x in np.linspace(-wide, wide, ACROSS):
            left, top = np.round(centre + scale * (x * along + y * down) - block / 2).astype(int) // 2 * 2
            if min(left, top) < 0 or left + block > width or top + block > height:
                continue
            part = raw[top : top + block, left : left + block]
            part = (
                match.filled_green(part) if full is None else np.asarray(full[top : top + block, left : left + block])
            )
            fit = match.matched(
                part, printed, (left + columns - centre[0]) / scale, (top + rows - centre[1]) / scale, along, scale
            )
            if fit is None:
                continue
            place = np.array([left, top]) + (block - 1) / 2
            onto = (place - centre + fit[1]) / scale
            seen.append((place - np.array([width, height]) / 2) / scale)
            drawn.append(np.array([onto @ along, onto @ down]))
    return np.array(seen), np.array(drawn)


def flat(values: Floats, seen: Floats) -> Floats:
    """Places on the wall of places in the photo, for the eight numbers of a perspective."""
    depth = 1 + seen @ values[6:8] * STEEP
    return np.stack([seen @ values[0:2] + values[2], seen @ values[3:5] + values[5]], 1) / depth[:, None]


def outer(raw: Floats, middle: Found) -> Found | None:
    """All five sheets, each looked for near its place as the middle one says, or None."""
    corner, scale, along = sharpness.layout(raw, middle)
    centre, down = corner["centre"], np.array([-along[1], along[0]])
    for across, below in (chart.SPAN, chart.BOARD_SPAN):
        places = {"centre": middle.places["centre"]}
        for name, x, y in zip(chart.NAMES, (-1, 1, -1, 1), (-1, -1, 1, 1), strict=False):
            place = disc(raw, centre + scale * (x * across / 2 * along + y * below / 2 * down), scale)
            if place is not None:
                places[name] = place
        whole = Found(places)
        if len(places) == 5 and chart.span(whole) == (across, below) and photos.agrees(raw, middle, whole):
            return whole
    return None


def disc(raw: Floats, near: Floats, scale: float) -> Point | None:
    """The disc near a place, in pixels of one colour, or None. A turned camera moves it by some cm, and
    the dots around it can catch the search, so that starts from several places."""
    steps = (0, -NEAR, NEAR)
    starts = sorted(((x, y) for x in steps for y in steps), key=lambda at: abs(at[0]) + abs(at[1]))
    return next((found for at in starts if (found := disc_at(raw, near + scale * np.array(at), scale))), None)


def disc_at(raw: Floats, start: Floats, scale: float) -> Point | None:
    """The middle of a black disc in white paper, if the search from one place ends there."""
    place = start
    for _ in range(4):
        found = sharpness.centred(raw, float(place[0]), float(place[1]), 20 * scale)
        if found is None:
            return None
        place = np.array(found)
    values, columns, rows = sharpness.green_pixels(raw, float(place[0]), float(place[1]), 24 * scale)
    far = np.hypot(columns - place[0], rows - place[1]) / scale
    black, white = values[far < chart.DISC * 0.7], values[(far > 18) & (far < 23)]
    if not len(black) or not len(white) or np.percentile(black, 90) > 0.5 * np.percentile(white, 10):
        return None
    return float(place[0]) / 2, float(place[1]) / 2


def stand(raw: Floats, middle: Found, whole: Found | None) -> Stand | None:
    """Position and direction of the camera, from `whole` or else the middle sheet, or None if unclear."""
    if whole is not None:
        return from_all(raw, whole)
    return from_middle(raw, middle) if sharpness.layout(raw, middle)[1] >= CLEAR else None


def from_all(raw: Floats, whole: Found) -> Stand | None:
    """The same from all five sheets, which allows for sheets that hang a little off."""
    fit = faults.perspective(raw, whole)
    if fit is None:
        return None
    wall = np.append(fit.view, 1.0).reshape(3, 3)
    spread = float(np.sqrt(max(fit.unsure[6, 6], fit.unsure[7, 7])))
    # The fit counts in m on the wall and in half widths of the photo.
    return told(wall, 1000.0, spread / abs(float(fit.view[0])) / 1000)


def told(wall: Floats, unit: float, unsure: float) -> Stand | None:
    """What a perspective says about the camera; `unit` is the mm on the wall that it counts in."""
    try:
        depth = np.linalg.inv(wall)[2]
    except np.linalg.LinAlgError:
        return None
    turn, aim = depth[:2] / depth[2] / unit, wall[:2, 2] * unit
    return Stand((float(turn[0]), float(turn[1])), (float(aim[0]), float(aim[1])), unsure)


def from_middle(raw: Floats, middle: Found) -> Stand | None:
    """Position and direction from the middle sheet, or None if too little of it can be read."""
    seen, drawn = pieces(raw, middle)
    if len(seen) < FEWEST:
        return None
    best = optimize.least_squares(
        lambda values: (flat(values, seen) - drawn).ravel(), [1, 0, 0, 0, 1, 0, 0, 0], loss="soft_l1", f_scale=USUAL
    )
    wall = np.append(best.x, 1.0).reshape(3, 3)
    wall[2, :2] *= STEEP
    try:
        spread = np.linalg.inv(best.jac.T @ best.jac)
    except np.linalg.LinAlgError:
        return None
    off = (flat(best.x, seen) - drawn).ravel()
    unsure = float(np.sqrt(max(spread[6, 6], spread[7, 7]) * (off @ off) / (len(off) - 8))) * STEEP
    return told(wall, 1.0, unsure)
