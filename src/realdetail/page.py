"""Turns the values of `check.py photos` into one page with charts, readable without a network.

FOLDER/names.json may give {"folder of a camera": "its name"}, in the order of the colours;
cameras without photos yet are listed as still to come. FOLDER/notes.md may hold remarks,
one on each line starting with "- ".
"""

import base64
import io
import json
from pathlib import Path

import chart
import numpy as np

PIECE = (-125, -62, 70, 46)  # mm from the middle of the sheet: left, top, width, height
DOTS = 6  # of the pictures on the page, for each mm


def jpeg(light):
    """A picture for the page from light between 0 and 1."""
    from PIL import Image

    light = np.clip(light, 0, 1)
    seen = np.where(light <= 0.0031308, light * 12.92, 1.055 * np.maximum(light, 1e-6) ** (1 / 2.4) - 0.055)
    file = io.BytesIO()
    size = (PIECE[2] * DOTS, PIECE[3] * DOTS)
    picture = Image.fromarray(np.uint8(np.round(seen * 255))).resize(size, Image.Resampling.BICUBIC)
    picture.save(file, "JPEG", quality=88)
    return "data:image/jpeg;base64," + base64.b64encode(file.getvalue()).decode()


def piece(raw, place, scale):
    """The same part of the middle sheet from any camera, at the same size and brightness."""
    left, top, width, height = PIECE
    x, y = round(place[0] + left * scale), round(place[1] + top * scale)
    part = (slice(max(y, 0), y + round(height * scale)), slice(max(x, 0), x + round(width * scale)))
    image = getattr(raw, "colours", None)
    if image is None:
        from photos import filled_green

        whole = getattr(raw, "green", None)
        # Start on an even pixel, so that the colours of the mosaic keep their places.
        part = tuple(slice(side.start // 2 * 2, side.stop) for side in part)
        image = filled_green(np.asarray(raw[part])) if whole is None else np.asarray(whole[part])
    else:
        image = np.asarray(image[part])
    return jpeg(image / np.percentile(image, 97, axis=(0, 1)) * 0.9)


def printed():
    """The same part as it was printed."""
    left, top, width, height = (round(side * DOTS) for side in PIECE)
    sheet = chart.sheet(DOTS * 4).astype(np.float32) / 255
    rows, columns = (side // 4 * 4 for side in sheet.shape)
    sheet = sheet[:rows, :columns].reshape(rows // 4, 4, columns // 4, 4).mean((1, 3))
    y, x = sheet.shape[0] // 2 + top, sheet.shape[1] // 2 + left
    return jpeg(sheet[y : y + height, x : x + width] * 0.9)


def write(folder, rows, problems, titles):
    """Writes report.html."""
    folder = Path(folder)
    file = folder / "names.json"
    names = json.loads(file.read_text()) if file.exists() else {}
    for r in rows:
        names.setdefault(r["camera"], r["camera"].replace("-", " "))
    file = folder / "notes.md"
    notes = [line[2:] for line in file.read_text().splitlines() if line[:2] == "- "] if file.exists() else []
    data = {
        "names": list(names.items()),
        "rows": rows,
        "notes": notes,
        "problems": [f"{names.get(p['camera'], p['camera'])}, {p['path'].name}: {p['problem']}" for p in problems],
        "titles": titles,
        "printed": printed(),
    }
    text = json.dumps(data, ensure_ascii=False, default=float).replace("<", "\\u003c")
    template = Path(__file__).with_name("page.html").read_text()
    (folder / "report.html").write_text(template.replace("/*DATA*/null", text))
