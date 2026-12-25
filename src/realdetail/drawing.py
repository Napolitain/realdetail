"""The original drawing for the page, which places it on a wall like a photo.

Measuring does not use this file, so changing it keeps the remembered measurements.
"""

import base64
import io
from typing import TypedDict

from PIL import Image

from realdetail import chart


class Drawing(TypedDict):
    """One sheet, and where the five of them hang."""

    src: str
    sheet: tuple[int, int]  # mm
    wall: tuple[int, int]  # mm between the outer sheets
    board: tuple[int, int]


def picture() -> bytes:
    """One sheet without loss, 300 dpi: the random dots are not drawn any finer than that."""
    file = io.BytesIO()
    Image.fromarray(chart.sheet()).save(file, "WEBP", lossless=True, method=4)
    return file.getvalue()


def drawing(src: str | None = None) -> Drawing:
    """The drawing for the page, with the picture inside unless it has an address."""
    src = src or "data:image/webp;base64," + base64.b64encode(picture()).decode()
    return {"src": src, "sheet": chart.SHEET, "wall": chart.SPAN, "board": chart.BOARD_SPAN}
