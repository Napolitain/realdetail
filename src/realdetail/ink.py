"""The sheet as it is on paper: ink spreads, so everything black is a little larger than in the drawing.

A photo of a long zoom shows this. Compared with the bare drawing, it would seem to show less than it does.
Both values were measured on close-ups of two sheets of one printer, taken with a Sony A7R V at 28 pixels per mm.
Other printers and papers differ. Neither value may be fitted to the photos that are being compared.
"""

import numpy as np
from numpy.typing import NDArray
from scipy import ndimage

from realdetail import chart

SPREAD = 0.03  # mm that ink spreads over the edge of everything black
ROUNDED = 0.04  # mm, how much it rounds corners
STRIP, AROUND = 640, 16  # printed rows worked out at once, to save memory, and those needed beside them
FAR = 4.0  # dots from an edge where ink no longer matters


def spread(drawn: NDArray[np.uint8]) -> NDArray[np.uint8]:
    """A drawing with chart.FINE dots per mm, as it looks on paper."""
    paper = np.empty_like(drawn)
    for start in range(0, len(drawn), STRIP):
        first = max(start - AROUND, 0)
        black = drawn[first : start + STRIP + AROUND] < 128
        here = slice(start - first, start - first + STRIP)
        paper[start : start + STRIP] = 255 - np.round(255 * inked(black)[here]).astype(np.uint8)
    return paper


def inked(black: NDArray[np.bool_]) -> NDArray[np.float32]:
    """The part of every dot that is covered with ink."""
    if black.all() or not black.any():
        return black.astype(np.float32)
    # Dots from the nearest edge: positive on white, negative on black.
    away = ndimage.distance_transform_edt(~black).astype(np.float32)
    away -= ndimage.distance_transform_edt(black).astype(np.float32)
    away -= np.sign(away) / 2
    away = ndimage.gaussian_filter(away.clip(-FAR, FAR), ROUNDED * chart.FINE)
    return np.clip(SPREAD * chart.FINE - away + 0.5, 0, 1)
