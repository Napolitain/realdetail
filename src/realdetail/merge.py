"""Merges a Pixel Shift burst of 16 RAW photos into one photo with four times the pixels.

Between its photos, the camera moves the sensor by half a pixel or a whole one. Together they see red, green and
blue at every place, on a grid twice as fine as that of the sensor. So nothing is guessed or sharpened here:
every value is light that the sensor measured. If the camera moved too, the places are corrected first.

The DNG file holds the light itself. The JPEG file has the usual contrast, without sharpening or noise removal.
Both name lens and exposure, but no serial number, place or person.
"""

import struct
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.typing import NDArray
from PIL import Image
from PIL.TiffImagePlugin import IFDRational, ImageFileDirectory_v2
from scipy import ndimage

from realdetail.outside import Problem
from realdetail.raw import exif
from realdetail.shapes import Floats

SHOTS = 16
WHOLE = ((0, 0), (1, 0), (1, -1), (0, -1))  # pixels down and right, so that each place sees all colours
HALF = ((0, 0), (0, -0.5), (0.5, 0), (0.5, -0.5))
# Where the sensor is in each photo, in pixels, as measured on bursts of a Sony A7R V.
IDEAL = np.array([(a + c, b + d) for c, d in HALF for a, b in WHOLE])
PATTERN = ((0, 1), (3, 2))  # of the colours on the sensor: red, green, second green, blue
PLACES = {0: ((0, 0),), 1: ((0, 1), (1, 0)), 2: ((1, 1),)}  # of red, green and blue in it
MOVED = 0.15  # pixels away from the ideal place that must be corrected
LOST = 1.5  # pixels: further away, the order of the photos is not the one above
PART = 1100  # pixels in the width of the parts that are compared
ROUNDS = 8
SETTLED = 0.03  # pixels that the last round may still change
APART = "the photos do not fit together: the camera or the scene moved, or this is not one burst"
LEVELS = 4  # levels of the merged photo for each one of the RAW files
BORDER = 8  # pixels of the merged photo that not all photos see
EXPOSURE = (33434, 33437, 34855, 36867, 37386, 41989, 42034, 42036)  # tags that are copied, and no others
TO_SRGB = np.array(
    [[0.4124564, 0.3575761, 0.1804375], [0.2126729, 0.7151522, 0.0721750], [0.0193339, 0.1191920, 0.9503041]]
)

type Levels = NDArray[np.uint16]


@dataclass
class Burst:
    """The photos of one burst, and what their files say about colours and exposure."""

    frames: list[Levels]
    black: float
    white: float
    balance: Floats  # how much weaker red, green and blue are than green
    matrix: Floats  # from XYZ to the colours of the camera
    maker: tuple[str, str]
    exposure: dict[int, object]


def read(folder: Path) -> Burst:
    """All photos of a burst, in the order in which they were taken."""
    import rawpy

    files = sorted(path for path in folder.iterdir() if path.suffix.lower() == ".arw")
    if len(files) != SHOTS:
        raise Problem(f"{folder} has {len(files)} ARW files, but a burst that can be merged has {SHOTS}")

    def frame(path: Path) -> Levels:
        with rawpy.imread(str(path)) as raw:
            pattern = raw.raw_pattern
            if raw.raw_image_visible.ndim != 2 or pattern is None or pattern.tolist() != [list(row) for row in PATTERN]:
                raise Problem(f"{path.name}: this layout of colours cannot be merged")
            return raw.raw_image_visible.copy()

    with ThreadPoolExecutor(4) as pool:
        frames = list(pool.map(frame, files))
    if len({one.shape for one in frames}) != 1:
        raise Problem(f"{folder}: the photos differ in size, so they are not one burst")
    tags = exif(files[0])
    with rawpy.imread(str(files[0])) as raw:
        balance = np.array(raw.camera_whitebalance[:3], float)
        return Burst(
            frames=frames,
            black=float(raw.black_level_per_channel[0]),
            white=float(raw.white_level),
            balance=balance / balance[1],
            matrix=np.array(raw.rgb_xyz_matrix[:3], float),
            maker=(str(tags.get(271, "")).strip("\0 "), str(tags.get(272, "")).strip("\0 ")),
            exposure={tag: tags[tag] for tag in EXPOSURE if tag in tags},
        )


def joined(parts: Sequence[Floats], places: Floats, gains: Floats, green: NDArray[np.bool_]) -> Floats:
    """The green of all parts together, on the finer grid and slightly blurred."""
    size = 2 * len(green) + 2 * BORDER
    total, count = np.zeros((size, size), np.float32), np.zeros((size, size), np.float32)
    rows, columns = np.nonzero(green)
    for part, (down, right), gain in zip(parts, places, gains, strict=True):
        at = tuple(np.rint(2 * (line + move)).astype(int) + BORDER for line, move in ((rows, down), (columns, right)))
        np.add.at(total, at, part[green] / gain)
        np.add.at(count, at, 1)
    return ndimage.gaussian_filter(total, 1.6) / np.maximum(ndimage.gaussian_filter(count, 1.6), 1e-3)


def moves(parts: Sequence[Floats]) -> tuple[Floats, Floats]:
    """How far each photo is from its ideal place, in pixels down and right, and its brightness.

    Each photo is compared with all of them together. Where these change from dark to bright, a small move
    makes the photo darker or brighter, which tells the move far more finely than whole pixels.
    """
    size = len(parts[0])
    rows, columns = np.mgrid[0:size, 0:size]
    green = (rows + columns) % 2 == 1
    edge = 12
    inner = green & (np.minimum(rows, columns) > edge) & (np.maximum(rows, columns) < size - edge)
    away, gains = np.zeros((len(parts), 2)), np.ones(len(parts))
    change = np.zeros_like(away)
    for _ in range(ROUNDS):
        together = joined(parts, IDEAL + away, gains, green)
        slopes = np.gradient(together)
        for at, part in enumerate(parts):
            down, right = IDEAL[at] + away[at]
            here = [2 * (rows[inner] + down) + BORDER, 2 * (columns[inner] + right) + BORDER]
            light, below, beside = (ndimage.map_coordinates(one, here, order=1) for one in (together, *slopes))
            found = np.linalg.lstsq(np.stack([2 * below, 2 * beside, light], 1), part[inner], rcond=None)[0]
            if not found[2] > 0:
                raise Problem(APART)
            change[at], gains[at] = found[:2] / found[2], found[2]
        # Only differences between the photos are known. Together they stay where they are, and as bright.
        gains /= gains.mean()
        change -= change.mean(0)
        away += change
        if np.abs(away).max() > LOST:
            raise Problem(APART)
    if np.abs(change).max() > SETTLED:
        raise Problem(APART)
    return away, gains


def drift(burst: Burst) -> tuple[Floats, Floats]:
    """`moves` of the whole photo, from three parts of it."""
    height, width = burst.frames[0].shape
    size = min(PART, height // 2, width // 2) // 2 * 2

    def of(middle: float) -> tuple[Floats, Floats]:
        top, left = (round((side - size) * middle) // 2 * 2 for side in (height, width))
        part = (slice(top, top + size), slice(left, left + size))
        return moves([frame[part].astype(np.float32) - burst.black for frame in burst.frames])

    found = [of(middle) for middle in (0.33, 0.5, 0.67)]
    away, gains = (np.mean([one[at] for one in found], axis=0) for at in (0, 1))
    return away, gains


def merged(burst: Burst, away: Floats, gains: Floats) -> Levels:
    """The photo on the finer grid, in red, green and blue, with LEVELS times the levels above black."""
    corrected = bool(np.abs(away).max() > MOVED)
    places = 2 * (IDEAL + away if corrected else IDEAL)
    # On the ideal grid, light was measured right at each place. Otherwise, the nearest values count most.
    blur, reach = (0.6, 1.6) if corrected else (0.3, 0.6)
    height, width = burst.frames[0].shape
    out = np.zeros((2 * height, 2 * width, 3), np.uint16)

    def fill(colour: int, down: int, right: int) -> None:
        """Every fourth place in both directions: all of these lie alike between the pixels."""
        light, total = np.zeros((height // 2, width // 2), np.float32), 0.0
        for frame, place, gain in zip(burst.frames, places, gains, strict=True):
            for row, column in PLACES[colour]:
                y, x = 2 * row + place[0] - down, 2 * column + place[1] - right
                rows, columns = -round(y / 4), -round(x / 4)
                far = (y + 4 * rows) ** 2 + (x + 4 * columns) ** 2
                if far > reach**2:
                    continue
                weight = float(np.exp(-far / 2 / blur**2))
                plane = frame[row::2, column::2].astype(np.float32) - burst.black
                light += np.float32(weight / gain) * np.roll(plane, (-rows, -columns), (0, 1))
                total += weight
        out[down::4, right::4, colour] = np.clip(light / total * LEVELS + 0.5, 0, 65535)

    jobs = [(colour, down, right) for colour in range(3) for down in range(4) for right in range(4)]
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(fill, *zip(*jobs, strict=True)))
    return out[BORDER:-BORDER, BORDER:-BORDER]


def ratios(values: Floats) -> tuple[IFDRational, ...]:
    return tuple(IFDRational(round(float(value) * 10000), 10000) for value in np.ravel(values))


def write_dng(path: Path, photo: Levels, burst: Burst) -> None:
    """Writes the light itself, as a RAW file whose colours are complete."""
    height, width, _ = photo.shape
    white = round((burst.white - burst.black) * LEVELS)
    short, long, text, ratio, signed, byte = 3, 4, 2, 5, 10, 1
    tags: dict[int, tuple[int, object]] = {
        254: (long, 0),
        256: (long, width),
        257: (long, height),
        258: (short, (16, 16, 16)),
        259: (short, 1),
        262: (short, 34892),  # light in the colours of the camera
        271: (text, burst.maker[0]),
        272: (text, burst.maker[1]),
        273: (long, 0),  # the pixels follow at once: Pillow adds the length of all this
        274: (short, 1),
        277: (short, 3),
        278: (long, height),
        279: (long, photo.nbytes),
        284: (short, 1),
        50706: (byte, bytes((1, 4, 0, 0))),
        50707: (byte, bytes((1, 4, 0, 0))),
        50708: (text, " ".join(burst.maker)),
        50714: (short, (0, 0, 0)),
        50717: (short, (white, white, white)),
        50721: (signed, ratios(burst.matrix)),
        50728: (ratio, ratios(1 / burst.balance)),
        50778: (short, 21),  # the matrix is for daylight
    }
    first = ImageFileDirectory_v2()
    for tag, (kind, value) in tags.items():
        first.tagtype[tag] = kind
        first[tag] = value
    first[34665] = burst.exposure
    header = struct.pack("<2sHI", b"II", 42, 8)
    with path.open("xb") as file:
        file.write(header + first.tobytes(len(header)))
        for start in range(0, height, 512):
            file.write(np.ascontiguousarray(photo[start : start + 512]).astype("<u2").tobytes())


def write_jpeg(path: Path, photo: Levels, burst: Burst) -> None:
    """Writes the photo as it looks, with white paper just below white."""
    matrix = burst.matrix @ TO_SRGB
    colours = np.linalg.inv(matrix / matrix.sum(1, keepdims=True)).astype(np.float32)
    bright = float(np.percentile(photo[::23, ::23, 1], 99.5)) / 0.85
    scale = (burst.balance / max(bright, 1)).astype(np.float32)
    out = np.empty(photo.shape, np.uint8)
    for start in range(0, len(photo), 512):
        light = np.clip((photo[start : start + 512].astype(np.float32) * scale) @ colours.T, 0, 1)
        shown = np.where(light <= 0.0031308, light * 12.92, 1.055 * light ** (1 / 2.4) - 0.055)
        out[start : start + 512] = shown * 255 + 0.5
    about = Image.Exif()
    about[271], about[272] = burst.maker
    about.get_ifd(34665).update(burst.exposure)
    with path.open("xb") as file:
        Image.fromarray(out).save(file, "JPEG", quality=92, subsampling=0, exif=about)


def run(folder: Path, name: Path) -> str:
    """Merges the burst in `folder` into NAME.dng and NAME.jpg, and says how well it went."""
    files = [name.with_name(f"{name.name}{end}") for end in (".dng", ".jpg")]
    if there := [str(path) for path in files if path.exists()]:
        raise Problem(f"{' and '.join(there)} already there: choose another name")
    burst = read(folder)
    away, gains = drift(burst)
    photo = merged(burst, away, gains)
    name.parent.mkdir(parents=True, exist_ok=True)
    write_dng(files[0], photo, burst)
    write_jpeg(files[1], photo, burst)
    far = float(np.ptp(away, axis=0).max())
    height, width, _ = photo.shape
    lines = [
        f"Wrote {files[0]} and {files[1]}: {width} x {height}, {height * width / 1e6:.0f} megapixels",
        f"The camera moved by up to {far:.2f} pixels during the burst"
        + (", which was corrected but costs some detail" if np.abs(away).max() > MOVED else ": as good as nothing"),
        f"The light changed by {100 * float(np.ptp(gains)):.1f}%",
    ]
    return "\n".join(lines)
