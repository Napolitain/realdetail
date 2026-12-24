"""The printed test chart: making it, and finding it in a photo.

Five identical A4 sheets on a wall: one in the middle and four around it, with the
centres of the outer discs 1200 mm apart sideways and 800 mm up and down.
"""

import math
from pathlib import Path
from typing import NamedTuple

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage, signal

SHEET = (297, 210)  # mm
SPAN = (1200, 800)  # mm between disc centres
SQUARE, TILT, EDGE = 44, 5, 7  # mm and degrees: tilted squares, and how much to use beside an edge
DISC, RING = 15, 25  # mm, radii of the black disc and the white ring around it
FILLED = 0.76  # share of the photo's width that SPAN should take


class Paper(NamedTuple):
    """A sheet of paper in mm, and how large the drawing is on it: 1 on A4."""

    title: str
    width: float
    height: float
    size: float


PAPERS = {
    "a4": Paper("A4", 297, 210, 1),
    "letter": Paper("US Letter", 279.4, 215.9, 279.4 / 297),
    "a3": Paper("A3", 420, 297, 420 / 297),
}
NAMES = ["top left", "top right", "bottom left", "bottom right", "centre"]


def sheet(dots_per_mm=300 / 25.4):
    """Random black and white discs of many sizes, so there is detail at every scale."""
    random = np.random.default_rng(1)
    width, height = (round(side * dots_per_mm) for side in SHEET)
    page = np.full((height, width), 255, np.uint8)
    margin = 8 * dots_per_mm
    for size, count in ((5, 500), (2.5, 2500), (1.2, 9000), (0.6, 30000), (0.35, 60000)):
        radius = size * dots_per_mm / 2
        reach = math.ceil(radius)
        dy, dx = np.mgrid[-reach : reach + 1, -reach : reach + 1]
        dot = dy**2 + dx**2 <= radius**2
        for _ in range(count):
            x = int(random.uniform(margin + reach, width - margin - reach))
            y = int(random.uniform(margin + reach, height - margin - reach))
            part = page[y - reach : y + reach + 1, x - reach : x + reach + 1]
            part[dot] = 255 * int(random.integers(0, 2))
    draw_shapes(page, dots_per_mm)
    return page


def draw_shapes(page, dots_per_mm):
    """The disc that shows the position, and two tilted squares that measure sharpness."""
    height, width = page.shape
    angle = math.radians(TILT)
    reach = round(40 * dots_per_mm)
    for side in (-95, 0, 95):
        x, y = width / 2 + side * dots_per_mm, height / 2
        left, top = round(x) - reach, round(y) - reach
        part = page[top : top + 2 * reach, left : left + 2 * reach]
        rows, columns = np.mgrid[top : top + 2 * reach, left : left + 2 * reach].astype(np.float32)
        rows, columns = (rows + 0.5 - y) / dots_per_mm, (columns + 0.5 - x) / dots_per_mm
        if side:
            right = columns * math.cos(angle) + rows * math.sin(angle)
            down = rows * math.cos(angle) - columns * math.sin(angle)
            size, inner, outer = np.maximum(np.abs(right), np.abs(down)), SQUARE / 2, SQUARE / 2 + 9
        else:
            size, inner, outer = np.hypot(rows, columns), DISC, RING
        part[size < outer] = 255
        part[size < inner] = 0


def instructions(paper: str) -> Image.Image:
    """A page showing how to hang the sheets."""
    size = PAPERS[paper].size
    aside, down = (f"{side * size / 10:.1f} cm" for side in SPAN)
    page = Image.new("L", (3508, 2480), 255)
    draw = ImageDraw.Draw(page)
    draw.text((200, 120), "How to hang the five sheets", fill=0, font_size=110)
    text = (
        f"1. Print pages 2 to 6 at 100% (actual size), on plain white {PAPERS[paper].title} paper, landscape.\n"
        f"    Check: each black disc must be {2 * DISC * size:.1f} mm wide.\n"
        "2. Tape them flat to a wall in even light, with the text at the top.\n"
        f"3. Measure between the CENTRES of the black discs: {aside} sideways, {down} up and down.\n"
        "4. The fifth sheet goes exactly in the middle."
    )
    draw.multiline_text((200, 290), text, fill=0, font_size=62, spacing=26)
    x, y, scale = 1754, 1640, 1.1
    for across, below in ((-1, -1), (1, -1), (-1, 1), (1, 1), (0, 0)):
        cx, cy = x + across * SPAN[0] / 2 * scale, y + below * SPAN[1] / 2 * scale
        w, h, r = SHEET[0] / 2 * scale, SHEET[1] / 2 * scale, DISC * scale
        draw.rectangle((cx - w, cy - h, cx + w, cy + h), outline=0, width=5)
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=0)
    left, top = x - SPAN[0] / 2 * scale, y - SPAN[1] / 2 * scale
    draw.line((left, top, left + SPAN[0] * scale, top), fill=110, width=4)
    draw.line((left, top, left, top + SPAN[1] * scale), fill=110, width=4)
    draw.text((x - 90, top - 85), aside, fill=0, font_size=64)
    draw.text((left + 30, y - 35), down, fill=0, font_size=64)
    return page.convert("1")


def make(path: Path, paper: str = "a4") -> None:
    """Writes the instructions and the five sheets. Every paper has the same drawing, larger or smaller."""
    # Printed edges must be finer than the photo's pixels, so draw the shapes at 600 dpi.
    fine = sheet().repeat(2, axis=0).repeat(2, axis=1)
    draw_shapes(fine, 600 / 25.4)
    drawn = Image.fromarray(fine)
    dots = 600 / PAPERS[paper].size  # for each inch of this paper
    size = (round(PAPERS[paper].width / 25.4 * dots), round(PAPERS[paper].height / 25.4 * dots))
    place = ((size[0] - drawn.width) // 2, (size[1] - drawn.height) // 2)
    pages = [instructions(paper).resize(size)]
    for name in NAMES:
        page = Image.new("L", size, 255)
        page.paste(drawn, place)
        text = f"realdetail, {PAPERS[paper].title}: {name.upper()}. Print at 100% (actual size). This side up."
        ImageDraw.Draw(page).text((place[0] + 240, max(place[1], 0) + 40), text, fill=0, font_size=88)
        pages.append(page.convert("1"))
    pages[0].save(path, save_all=True, append_images=pages[1:], resolution=dots)


def greys(path: Path) -> None:
    """Writes a page of twelve greys, from white to black in equal steps to the eye."""
    page = Image.new("L", (3508, 2480), 255)
    draw = ImageDraw.Draw(page)
    text = "realdetail, grey steps. Print at 100%, without colour or contrast changes. This side up."
    draw.text((200, 90), text, fill=0, font_size=60)
    for number in range(12):
        row, column = divmod(number, 4)
        x, y = 204 + column * 780, 230 + row * 710
        bright = 100 - number * 100 / 11
        draw.rectangle((x, y, x + 760, y + 600), fill=round(grey(bright) * 255), outline=0, width=3)
        draw.text((x, y + 610), f"{number + 1}: lightness {bright:.0f}", fill=0, font_size=52)
    page.save(path, resolution=300)


def write_all(folder: Path) -> None:
    """Writes one PDF for each paper size, and the grey steps."""
    folder.mkdir(parents=True, exist_ok=True)
    for paper in PAPERS:
        make(folder / f"sharpness-{paper}.pdf", paper)
    greys(folder / "grey-steps-a4.pdf")


def grey(bright: float) -> float:
    """The sRGB value, from 0 to 1, of a lightness L* from 0 to 100."""
    light = ((bright + 16) / 116) ** 3 if bright > 8 else bright / 903.3
    return light * 12.92 if light <= 0.0031308 else 1.055 * light ** (1 / 2.4) - 0.055


def template(radius):
    """The disc and its ring, for a disc of `radius` pixels."""
    reach = math.ceil(radius * RING / DISC)
    ys, xs = np.mgrid[-reach : reach + 1, -reach : reach + 1]
    distance = np.hypot(ys, xs)
    inside = distance <= radius * RING / DISC
    shape = np.where(distance <= radius, -1.0, 1.0) * inside
    shape[inside] -= shape[inside].mean()
    return shape, inside.astype(float)


def likeness(image, radius):
    """How much each place looks like the disc, from -1 to 1."""
    shape, inside = template(radius)

    def total(values, weights):
        return signal.fftconvolve(values, weights[::-1, ::-1], mode="same")

    count = inside.sum()
    spread = total(image**2, inside) - total(image, inside) ** 2 / count
    return total(image, shape) / np.sqrt(np.maximum(spread, 1e-6) * (shape**2).sum())


def locate(green):
    """Finds the disc of each sheet. Returns {name: (x, y)} in pixels of `green`."""
    step = max(1, round(green.shape[1] / 600))
    height, width = (side // step * step for side in green.shape)
    small = green[:height, :width].reshape(height // step, step, width // step, step).mean((1, 3))
    small = small / max(float(np.percentile(small, 95)), 1e-6)
    rows, columns = small.shape
    expected = columns * FILLED / SPAN[0] * DISC
    best = np.max([likeness(small, expected * scale) for scale in (0.75, 0.87, 1, 1.15, 1.3)], axis=0)
    top, left = slice(0, round(rows * 0.42)), slice(0, round(columns * 0.42))
    low, right = slice(round(rows * 0.58), rows), slice(round(columns * 0.58), columns)
    middle = (slice(round(rows * 0.3), round(rows * 0.7)), slice(round(columns * 0.3), round(columns * 0.7)))
    areas = dict(zip(NAMES, [(top, left), (top, right), (low, left), (low, right), middle], strict=True))
    found = {}
    for name, (y, x) in areas.items():
        part = best[y, x]
        row, column = np.unravel_index(part.argmax(), part.shape)
        if part[row, column] > 0.7:
            around = part[max(row - 1, 0) : row + 2, max(column - 1, 0) : column + 2] ** 8
            dy, dx = ndimage.center_of_mass(around)
            row, column = max(row - 1, 0) + dy, max(column - 1, 0) + dx
            found[name] = ((x.start + column + 0.5) * step, (y.start + row + 0.5) * step)
    return found


def locate_middle(green):
    """Finds only the middle sheet, for a camera too close or too far for the whole chart.

    Returns its place and a first idea of the pixels of `green` for each mm.
    """
    step = max(1, round(green.shape[1] / 1200))
    height, width = (side // step * step for side in green.shape)
    small = green[:height, :width].reshape(height // step, step, width // step, step).mean((1, 3))
    small = small / max(float(np.percentile(small, 95)), 1e-6)
    rows, columns = small.shape
    middle = (slice(rows // 4, rows * 3 // 4), slice(columns // 4, columns * 3 // 4))
    # The visible part of the wall may be from 0.2 to 6 m wide.
    widths = np.geomspace(200, 6000, 41)
    likely = [likeness(small, columns / wide * DISC)[middle] for wide in widths]
    corner = (middle[0].start, middle[1].start)
    for best in np.argsort([-part.max() for part in likely]):
        part = likely[best]
        if part.max() < 0.75:
            return {}
        # A lamp or a stain can look like the disc, but has no black squares beside it.
        spots, count = ndimage.label(part > part.max() * 0.85)
        peaks = ndimage.maximum_position(part, spots, range(1, count + 1))
        peaks = [at for at in peaks if has_squares(small, np.add(at, corner), columns / widths[best])]
        if peaks:
            break
    else:
        return {}
    # Other sheets may be in view too: take the one nearest to the middle of the photo.
    row, column = min(peaks, key=lambda at: math.hypot(at[0] - part.shape[0] / 2, at[1] - part.shape[1] / 2))
    place = ((middle[1].start + column + 0.5) * step, (middle[0].start + row + 0.5) * step)
    return {"centre": place, "scale": columns / widths[best] * step}


def has_squares(small, place, scale):
    """Whether there is a dark square on both sides of a disc, with white around it."""

    def light(across, reach):
        row, column = place + np.array([0, across * scale])
        size = max(reach * scale, 0.5)
        rows = slice(max(round(row - size), 0), round(row + size) + 1)
        part = small[rows, max(round(column - size), 0) : round(column + size) + 1]
        return float(part.mean()) if part.size else 1.0

    paper = min(light(-20, 1.5), light(20, 1.5))
    return max(light(-95, 12), light(95, 12)) < 0.5 * paper


def share(found, green):
    """The part of the photo's width between the outer discs."""
    return round(float(found["top right"][0] - found["top left"][0]) / green.shape[1], 2)


def windows(found, shape):
    """The part of each sheet to measure, as slices."""
    height, width = shape
    scale = (found["top right"][0] - found["top left"][0]) / SPAN[0]
    h, w = (SHEET[1] / 2 - 16) * scale, (SHEET[0] / 2 - 16) * scale
    parts = {}
    for name, (x, y) in found.items():
        rows = slice(max(round(y - h), 0), min(round(y + h), height))
        parts[name] = (rows, slice(max(round(x - w), 0), min(round(x + w), width)))
    return parts
