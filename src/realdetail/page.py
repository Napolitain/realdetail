"""Pictures of a chart photo for the report: a close-up, the whole photo, and the middle sheet."""

import base64
import io

import numpy as np

from realdetail import chart
from realdetail.raw import colours_of, green_of
from realdetail.shapes import Floats, View

PIECE = (-125, -62, 70, 46)  # mm from the middle of the sheet: left, top, width, height
DOTS = 6  # of the pictures on the page, for each mm
FINE = 6  # most pixels for each mm of the sheet that can be zoomed


def jpeg(light: Floats) -> str:
    """A picture for the page from light between 0 and 1."""
    from PIL import Image

    light = np.clip(light, 0, 1)
    seen = np.where(light <= 0.0031308, light * 12.92, 1.055 * np.maximum(light, 1e-6) ** (1 / 2.4) - 0.055)
    file = io.BytesIO()
    size = (PIECE[2] * DOTS, PIECE[3] * DOTS)
    picture = Image.fromarray(np.uint8(np.round(seen * 255))).resize(size, Image.Resampling.BICUBIC)
    picture.save(file, "JPEG", quality=88)
    return "data:image/jpeg;base64," + base64.b64encode(file.getvalue()).decode()


def piece(raw: Floats, place: Floats, scale: float) -> str:
    """The same part of the sheet at `place` from any camera, at the same size and brightness."""
    left, top, width, height = PIECE
    x, y = round(place[0] + left * scale), round(place[1] + top * scale)
    part = (slice(max(y, 0), y + round(height * scale)), slice(max(x, 0), x + round(width * scale)))
    image = colours_of(raw)
    if image is None:
        from realdetail.photos import filled_green

        whole = green_of(raw)
        # Start on an even pixel, so that the colours of the mosaic keep their places.
        part = tuple(slice(side.start // 2 * 2, side.stop) for side in part)
        image = filled_green(np.asarray(raw[part])) if whole is None else np.asarray(whole[part])
    else:
        image = np.asarray(image[part])
    return jpeg(image / np.percentile(image, 97, axis=(0, 1)) * 0.9)


def picture(light: Floats, wide: int, tall: int) -> str:
    from PIL import Image

    light = np.clip(light, 0, 1)
    seen = np.where(light <= 0.0031308, light * 12.92, 1.055 * np.maximum(light, 1e-6) ** (1 / 2.4) - 0.055)
    file = io.BytesIO()
    image = Image.fromarray(np.uint8(np.round(seen * 255)))
    if (wide, tall) != image.size:
        image = image.resize((wide, tall), Image.Resampling.LANCZOS)
    image.save(file, "WEBP", quality=80, method=2)
    return "data:image/webp;base64," + base64.b64encode(file.getvalue()).decode()


def view(raw: Floats, place: Floats, scale: float) -> View:
    """The whole photo, small, and the middle sheet in full detail, with their places in mm."""
    height, width = raw.shape
    image = colours_of(raw)
    if image is None:
        from realdetail.photos import filled_green

        whole = green_of(raw)
        image = filled_green(np.asarray(raw)) if whole is None else np.asarray(whole)
        image = image / np.percentile(image[::9, ::9], 97) * 0.6
    x, y = place
    aside, above = (chart.SHEET[0] / 2 + 6) * scale, (chart.SHEET[1] / 2 + 6) * scale
    left, right = max(round(x - aside), 0), min(round(x + aside), width)
    top, low = max(round(y - above), 0), min(round(y + above), height)
    # More than 6 pixels for each mm would only make the page larger.
    less = min(FINE / scale, 1)
    small = 1500 / width
    step = max(int(width / 3000), 1)
    return {
        "whole": picture(image[:height:step, :width:step], 1500, round(height * small)),
        "sheet": picture(image[top:low, left:right], round((right - left) * less), round((low - top) * less)),
        "wholeAt": [float(v) for v in (-x / scale, -y / scale, width / scale, height / scale)],
        "sheetAt": [
            float(v) for v in ((left - x) / scale, (top - y) / scale, (right - left) / scale, (low - top) / scale)
        ],
    }
