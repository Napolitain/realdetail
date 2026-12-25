"""Lays a drawing exactly over a piece of a photo."""

import numpy as np
from scipy import ndimage

from realdetail import chart, faults
from realdetail.shapes import Floats, Point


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
