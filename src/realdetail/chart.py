"""The printed test chart: making it, and finding it in a photo.

Five identical A4 sheets on a wall: one in the middle and four around it, with the
centres of the outer discs 1200 mm apart sideways and 800 mm up and down.

For outdoors the same five sheets hang closer together on a board of 148 x 85 cm. Blank
sheets fill the gaps, because the board is brown and noise is measured on plain paper.
"""

import math
from collections.abc import Iterable
from pathlib import Path
from typing import NamedTuple

import numpy as np
from numpy.typing import NDArray
from PIL import Image, ImageDraw
from scipy import fft, ndimage

from realdetail.shapes import Floats, Found, Point

type Spectrum = NDArray[np.complexfloating]

SHEET = (297, 210)  # mm
SPAN = (1200, 800)  # mm between disc centres
BOARD = (1480, 850)  # mm, the cardboard for outdoors
BOARD_SPAN = (1150, 610)  # mm between disc centres on it
GREYS = (0, -305)  # mm from the middle of the board to the grey steps
BLANKS = ((-312, 0), (312, 0), (0, 305))  # and to the blank sheets
DETAIL = (0, 215)  # mm from the middle to the sixth sheet, new in chart 2: 5 mm below the middle one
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
ROOMS = (16, 40, 100, 240)  # pixels around the searched area: a few sizes, so that transforms are shared
FINE = 600 / 25.4  # dots per mm of the A4 sheet that is printed
NAMES = ["top left", "top right", "bottom left", "bottom right", "centre"]


def sheet(dots_per_mm: float = 300 / 25.4) -> NDArray[np.uint8]:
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


def draw_shapes(page: NDArray[np.uint8], dots_per_mm: float) -> None:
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


def board_places(second: bool = False) -> list[tuple[str, Point, Point]]:
    """Name, middle, and top left corner of each sheet, in mm from the left and top border of the board."""
    outer = [(x * BOARD_SPAN[0] / 2, y * BOARD_SPAN[1] / 2) for x, y in ((-1, -1), (1, -1), (-1, 1), (1, 1))]
    sheets = [*zip(NAMES, [*outer, (0, 0)], strict=True), ("grey steps", GREYS), *(("blank", at) for at in BLANKS)]
    if second:
        sheets[-1] = ("fine detail", DETAIL)
    places = []
    for name, (across, below) in sheets:
        x, y = across + BOARD[0] / 2, below + BOARD[1] / 2
        places.append((name, (x, y), (x - SHEET[0] / 2, y - SHEET[1] / 2)))
    return places


def board_instructions(second: bool = False) -> Image.Image:
    """A page showing how to fill the board. Places are measured from its left and top border."""
    page = Image.new("L", (3508, 2480), 255)
    draw = ImageDraw.Draw(page)
    draw.text((200, 90), f"Outdoor board{', chart 2' * second}, 148 x 85 cm", fill=0, font_size=110)
    aside, above = board_places()[0][2]
    pages, blank, same = (
        (8, 2, "On a board with chart 1, take off the lowest blank sheet, and add only page 7")
        if second
        else (7, 3, "Sheets of the A4 wall chart are the same")
    )
    text = (
        f"1. Print pages 2 to {pages} at 100% (actual size), on matte white A4 paper, landscape. "
        f"Add {blank} blank sheets.\n"
        f"    Check: each black disc must be {2 * DISC} mm wide. {same}.\n"
        "2. Mark the place of every sheet. All numbers are cm from the LEFT border | cm from the TOP border "
        "of the board.\n"
        "    EDGE: to the left and top edge of the paper. MIDDLE: to the middle of the paper. "
        "Both give the same place.\n"
        f"3. Check the corner sheets: {aside / 10:.2f} cm of board stays free at the side, "
        f"and {above / 10:.2f} cm above or below.\n"
        f"4. Check between the CENTRES of the black discs: {BOARD_SPAN[0] / 10:.1f} cm sideways, "
        f"{BOARD_SPAN[1] / 10:.1f} cm up and down.\n"
        "5. Tape all sides of each sheet flat, with matte tape. Stiffen the back, so that the board cannot bend.\n"
        "6. Outdoors: the whole board in sun or the whole board in shade. No shadow edge, no shine on the black.\n"
        "7. White paper must not be overexposed: start at -1 EV and look at the histogram."
    )
    draw.multiline_text((200, 250), text, fill=0, font_size=52, spacing=20)
    draw_board(draw, (1130, 1040), 1.5, second)
    draw_corner(draw, (270, 1240), 2.3)
    return page


def draw_board(draw: ImageDraw.ImageDraw, corner: Point, scale: float, second: bool = False) -> None:
    """The whole board, with both places of every sheet."""
    left, top = corner
    draw.rectangle((left, top, left + BOARD[0] * scale, top + BOARD[1] * scale), fill=190, outline=0, width=5)
    for name, middle, edge in board_places(second):
        x, y = left + middle[0] * scale, top + middle[1] * scale
        w, h, r = SHEET[0] / 2 * scale, SHEET[1] / 2 * scale, DISC * scale
        draw.rectangle((x - w, y - h, x + w, y + h), fill=255, outline=0, width=4)
        if name in NAMES:
            draw.ellipse((x - r, y - r, x + r, y + r), fill=0)
        draw.text((x, y - 100), name, fill=0, font_size=46, anchor="mm")
        for down, title, place, digits in ((58, "edge", edge, 2), (114, "middle", middle, 1)):
            draw.text((x - w + 20, y + down), title, fill=0, font_size=40, anchor="lm")
            numbers = " | ".join(f"{side / 10:.{digits}f}" for side in place)
            draw.text((x + w - 20, y + down), numbers, fill=0, font_size=46, anchor="rm")


def draw_corner(draw: ImageDraw.ImageDraw, corner: Point, scale: float) -> None:
    """The top left sheet, larger, with arrows that show what the numbers mean."""
    left, top = corner
    _, middle, edge = board_places()[0]
    x, y = left + middle[0] * scale, top + middle[1] * scale
    paper_left, paper_top = left + edge[0] * scale, top + edge[1] * scale
    right, low = paper_left + SHEET[0] * scale, paper_top + SHEET[1] * scale
    draw.text((left, top - 170), "Example: top left sheet", fill=0, font_size=52)
    draw.rectangle((left, top, right + 40, low + 60), fill=190)
    draw.line((left, low + 60, left, top, right + 40, top), fill=0, width=6)
    draw.rectangle((paper_left, paper_top, right, low), fill=255, outline=0, width=4)
    r = DISC * scale
    draw.ellipse((x - r, y - r, x + r, y + r), outline=0, width=4)
    arrow(draw, (left, y), (x, y))
    arrow(draw, (x, top), (x, y))
    draw.text((paper_left + 25, y + 20), f"middle\n{middle[0] / 10:.1f} cm", fill=0, font_size=46)
    draw.text((x + 25, paper_top + 45), f"middle\n{middle[1] / 10:.1f} cm", fill=0, font_size=46)
    # The gaps are too narrow for text, so it stands outside the board.
    low_gap, right_gap = low - 60, right - 90
    arrow(draw, (left, low_gap), (paper_left, low_gap))
    arrow(draw, (right_gap, top), (right_gap, paper_top))
    draw.text((left - 15, low_gap), f"edge\n{edge[0] / 10:.2f}\ncm", fill=0, font_size=46, anchor="rm", align="right")
    draw.text((right_gap, top - 15), f"edge {edge[1] / 10:.2f} cm", fill=0, font_size=46, anchor="mb")
    draw.text((left, low + 85), "Grey is the board, white is the paper.", fill=0, font_size=40)


def arrow(draw: ImageDraw.ImageDraw, start: Point, end: Point) -> None:
    """A level or upright line with a head at both ends."""
    draw.line((*start, *end), fill=0, width=4)
    level = start[1] == end[1]
    for (x, y), way in ((start, 1), (end, -1)):
        for side in (-8, 8):
            tip = (x + 13 * way, y + side) if level else (x + side, y + 13 * way)
            draw.line((x, y, *tip), fill=0, width=4)


def instructions(paper: str, second: bool = False) -> Image.Image:
    """A page showing how to hang the sheets."""
    size = PAPERS[paper].size
    aside, down = (f"{side * size / 10:.1f} cm" for side in SPAN)
    page = Image.new("L", (3508, 2480), 255)
    draw = ImageDraw.Draw(page)
    draw.text(
        (200, 120), f"How to hang the {'six sheets of chart 2' if second else 'five sheets'}", fill=0, font_size=110
    )
    text = (
        f"1. Print pages 2 to {6 + second} at 100% (actual size), "
        f"on plain white {PAPERS[paper].title} paper, landscape.\n"
        f"    Check: each black disc must be {2 * DISC * size:.1f} mm wide.\n"
        "2. Tape them flat to a wall in even light, with the text at the top.\n"
        f"3. Measure between the CENTRES of the black discs: {aside} sideways, {down} up and down.\n"
        "4. The fifth sheet goes exactly in the middle."
    )
    if second:
        gap = DETAIL[1] - SHEET[1]
        text += (
            f"\n5. FINE DETAIL (page 7) goes right below it, {gap} mm lower, with the letters at the top. "
            "The rest is chart 1:\n    if that hangs already, print and add only page 7."
        )
    draw.multiline_text((200, 290), text, fill=0, font_size=62, spacing=26 - 8 * second)
    x, y, scale = 1754, 1640 + 90 * second, 1.1
    for across, below in ((-1, -1), (1, -1), (-1, 1), (1, 1), (0, 0)):
        cx, cy = x + across * SPAN[0] / 2 * scale, y + below * SPAN[1] / 2 * scale
        w, h, r = SHEET[0] / 2 * scale, SHEET[1] / 2 * scale, DISC * scale
        draw.rectangle((cx - w, cy - h, cx + w, cy + h), outline=0, width=5)
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=0)
    if second:
        cy, w, h = y + DETAIL[1] * scale, SHEET[0] / 2 * scale, SHEET[1] / 2 * scale
        draw.rectangle((x - w, cy - h, x + w, cy + h), outline=0, width=5)
        draw.text((x, cy), "FINE DETAIL", fill=0, font_size=46, anchor="mm")
    left, top = x - SPAN[0] / 2 * scale, y - SPAN[1] / 2 * scale
    draw.line((left, top, left + SPAN[0] * scale, top), fill=110, width=4)
    draw.line((left, top, left, top + SPAN[1] * scale), fill=110, width=4)
    draw.text((x - 90, top - 85), aside, fill=0, font_size=64)
    draw.text((left + 30, y - 35), down, fill=0, font_size=64)
    return page.convert("1")


def printed() -> NDArray[np.uint8]:
    """The drawing exactly as it is sent to the printer, with FINE dots per mm."""
    # Printed edges must be finer than the photo's pixels, so draw the shapes at 600 dpi.
    fine = sheet().repeat(2, axis=0).repeat(2, axis=1)
    draw_shapes(fine, FINE)
    return fine


def make(path: Path, paper: str = "a4", board: bool = False, sixth: Image.Image | None = None) -> None:
    """Writes the instructions and the five sheets, and the grey steps for the outdoor board.

    Every paper has the same drawing, larger or smaller. With a `sixth` sheet it is chart 2.
    """
    drawn = Image.fromarray(printed())
    dots = 600 / PAPERS[paper].size  # for each inch of this paper
    size = (round(PAPERS[paper].width / 25.4 * dots), round(PAPERS[paper].height / 25.4 * dots))
    place = ((size[0] - drawn.width) // 2, (size[1] - drawn.height) // 2)
    pages = [(board_instructions(sixth is not None) if board else instructions(paper, sixth is not None)).resize(size)]
    for name in NAMES:
        page = Image.new("L", size, 255)
        page.paste(drawn, place)
        text = f"realdetail, {PAPERS[paper].title}: {name.upper()}. Print at 100% (actual size). This side up."
        ImageDraw.Draw(page).text((place[0] + 240, max(place[1], 0) + 40), text, fill=0, font_size=88)
        pages.append(page.convert("1"))
    last = [grey_page().resize(size)] if board else []
    if sixth is None:
        pages += last
    pages[0].save(path, save_all=True, append_images=pages[1:], resolution=dots)
    if sixth is not None:
        # Greys are stored as JPEG, whose usual quality would harm the soft dots. Black and white pages take no quality.
        for page in (sixth, *last):
            page.save(path, append=True, resolution=dots, quality=90)


def grey_page() -> Image.Image:
    """A page of twelve greys, from white to black in equal steps to the eye."""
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
    return page


def write_all(folder: Path) -> None:
    """Writes one PDF for each paper size, the outdoor board, and the grey steps."""
    folder.mkdir(parents=True, exist_ok=True)
    for paper in PAPERS:
        make(folder / f"sharpness-{paper}.pdf", paper)
    make(folder / "outdoor-board-a4.pdf", board=True)
    grey_page().save(folder / "grey-steps-a4.pdf", resolution=300)


def grey(bright: float) -> float:
    """The sRGB value, from 0 to 1, of a lightness L* from 0 to 100."""
    light = float(((bright + 16) / 116) ** 3) if bright > 8 else bright / 903.3
    return light * 12.92 if light <= 0.0031308 else 1.055 * float(light ** (1 / 2.4)) - 0.055


def template(radius: float) -> tuple[Floats, Floats]:
    """The disc and its ring, for a disc of `radius` pixels."""
    reach = math.ceil(radius * RING / DISC)
    ys, xs = np.mgrid[-reach : reach + 1, -reach : reach + 1]
    distance = np.hypot(ys, xs)
    inside = distance <= radius * RING / DISC
    shape = np.where(distance <= radius, -1.0, 1.0) * inside
    shape[inside] -= shape[inside].mean()
    return shape, inside.astype(float)


def likenesses(image: Floats, radii: Iterable[float], area: tuple[slice, slice]) -> list[Floats]:
    """How much each place in `area` looks like a disc of each radius, from -1 to 1.

    The transforms of the photo are shared by all radii, and only the part of it that counts is used.
    """
    rows, columns = area
    # Also for the photo: with 32 bits, places in even areas would be wrong by up to 0.2.
    image = image.astype(np.float64)
    ready: dict[int, tuple[int, int, list[int], Spectrum, Spectrum]] = {}
    found = []
    for radius in radii:
        shape, inside = template(radius)
        reach = len(shape) // 2
        room = next((size for size in ROOMS if size >= reach), reach)
        if room not in ready:
            top, left = max(rows.start - room, 0), max(columns.start - room, 0)
            part = image[top : rows.stop + room, left : columns.stop + room]
            size = [fft.next_fast_len(side + 2 * room, real=True) for side in part.shape]
            ready[room] = (top, left, size, fft.rfft2(part, size), fft.rfft2(part**2, size))
        top, left, size, plain, squared = ready[room]
        down, across = rows.start - top + reach, columns.start - left + reach
        used = (slice(down, down + rows.stop - rows.start), slice(across, across + columns.stop - columns.start))
        disc, ring = (fft.rfft2(weights[::-1, ::-1], size) for weights in (shape, inside))
        total, squares, alike = (
            fft.irfft2(one * other, size)[used] for one, other in ((plain, ring), (squared, ring), (plain, disc))
        )
        spread = squares - total**2 / inside.sum()
        found.append(alike / np.sqrt(np.maximum(spread, 1e-6) * (shape**2).sum()))
    return found


def locate(green: Floats) -> Found:
    """Finds the disc of each sheet. Returns their places in pixels of `green`."""
    step = max(1, round(green.shape[1] / 600))
    height, width = (side // step * step for side in green.shape)
    small = green[:height, :width].reshape(height // step, step, width // step, step).mean((1, 3))
    small = small / max(float(np.percentile(small, 95)), 1e-6)
    rows, columns = small.shape
    expected = columns * FILLED / SPAN[0] * DISC
    radii = [expected * scale for scale in (0.75, 0.87, 1, 1.15, 1.3)]
    best = np.max(likenesses(small, radii, (slice(0, rows), slice(0, columns))), axis=0)
    top, left = slice(0, round(rows * 0.42)), slice(0, round(columns * 0.42))
    low, right = slice(round(rows * 0.58), rows), slice(round(columns * 0.58), columns)
    middle = (slice(round(rows * 0.3), round(rows * 0.7)), slice(round(columns * 0.3), round(columns * 0.7)))
    areas = dict(zip(NAMES, [(top, left), (top, right), (low, left), (low, right), middle], strict=True))
    found: dict[str, Point] = {}
    for name, (y, x) in areas.items():
        part = best[y, x]
        row, column = np.unravel_index(part.argmax(), part.shape)
        if part[row, column] > 0.7:
            around = part[max(row - 1, 0) : row + 2, max(column - 1, 0) : column + 2] ** 8
            dy, dx = ndimage.center_of_mass(around)
            row, column = max(row - 1, 0) + dy, max(column - 1, 0) + dx
            found[name] = ((x.start + column + 0.5) * step, (y.start + row + 0.5) * step)
    return Found(found)


def locate_middle(green: Floats) -> Found | None:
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
    likely = likenesses(small, columns / widths * DISC, middle)
    corner = (middle[0].start, middle[1].start)
    for best in np.argsort([-part.max() for part in likely]):
        part = likely[best]
        if part.max() < 0.75:
            return None
        # A lamp or a stain can look like the disc, but has no black squares beside it.
        spots, count = ndimage.label(part > part.max() * 0.85)
        peaks = ndimage.maximum_position(part, spots, range(1, count + 1))
        peaks = [at for at in peaks if has_squares(small, np.add(at, corner), columns / widths[best])]
        if peaks:
            break
    else:
        return None
    # Other sheets may be in view too: take the one nearest to the middle of the photo.
    row, column = min(peaks, key=lambda at: math.hypot(at[0] - part.shape[0] / 2, at[1] - part.shape[1] / 2))
    place = ((middle[1].start + column + 0.5) * step, (middle[0].start + row + 0.5) * step)
    return Found({"centre": place}, float(columns / widths[best] * step))


def has_squares(small: Floats, place: Floats, scale: float) -> bool:
    """Whether there is a dark square on both sides of a disc, with white around it."""

    def light(across: float, reach: float) -> float:
        row, column = place + np.array([0, across * scale])
        size = max(reach * scale, 0.5)
        rows = slice(max(round(row - size), 0), round(row + size) + 1)
        part = small[rows, max(round(column - size), 0) : round(column + size) + 1]
        return float(part.mean()) if part.size else 1.0

    paper = min(light(-20, 1.5), light(20, 1.5))
    return max(light(-95, 12), light(95, 12)) < 0.5 * paper


def on_board(found: Found) -> bool:
    """Whether the outer sheets hang as on the outdoor board, which is flatter than the wall chart."""
    corner = {name: np.array(found.places[name]) for name in NAMES[:4]}
    wide = np.hypot(*(corner["top right"] - corner["top left"] + corner["bottom right"] - corner["bottom left"]))
    tall = np.hypot(*(corner["bottom left"] - corner["top left"] + corner["bottom right"] - corner["top right"]))
    # Half way between the two shapes, which differ by a quarter.
    return bool(tall / wide < (SPAN[1] / SPAN[0] + BOARD_SPAN[1] / BOARD_SPAN[0]) / 2)


def span(found: Found) -> tuple[int, int]:
    """The mm between the outer discs, sideways and up and down."""
    return BOARD_SPAN if on_board(found) else SPAN


def share(found: Found, green: Floats) -> float:
    """The part of the photo's width between the outer discs."""
    return round(float(found.places["top right"][0] - found.places["top left"][0]) / green.shape[1], 2)


def windows(found: Found, shape: tuple[int, ...]) -> dict[str, tuple[slice, slice]]:
    """The part of each sheet to measure, as slices."""
    height, width = shape
    scale = (found.places["top right"][0] - found.places["top left"][0]) / span(found)[0]
    h, w = (SHEET[1] / 2 - 16) * scale, (SHEET[0] / 2 - 16) * scale
    parts = {}
    for name, (x, y) in found.places.items():
        rows = slice(max(round(y - h), 0), min(round(y + h), height))
        parts[name] = (rows, slice(max(round(x - w), 0), min(round(x + w), width)))
    return parts
