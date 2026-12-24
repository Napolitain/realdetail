"""Reads RAW files: brightness from 0 to 1, upright, and always starting with a red pixel."""

from collections.abc import Sequence
from pathlib import Path
from typing import SupportsFloat

import numpy as np
from numpy.typing import NDArray
from PIL.TiffImagePlugin import ImageFileDirectory_v2

from realdetail.shapes import Floats, Shot


class Unreadable(Exception):
    """A photo that cannot be measured, with the reason."""


class Developed(np.ndarray):
    """A photo that also has green, or all colours, for every pixel."""

    green: Floats | None = None
    colours: Floats | None = None


def green_of(raw: Floats) -> Floats | None:
    """The green of every pixel, if the photo has it."""
    return raw.green if isinstance(raw, Developed) else None


def colours_of(raw: Floats) -> Floats | None:
    """All colours of every pixel, if the photo has them."""
    return raw.colours if isinstance(raw, Developed) else None


def exif(path: Path) -> dict[int, object]:
    """The tags of a DNG file, without decoding the photo."""
    with Path(path).open("rb") as file:
        first = ImageFileDirectory_v2(file.read(8))
        file.seek(first.next)
        first.load(file)
        tags: dict[int, object] = dict(first)
        if 34665 in tags:
            file.seek(0)
            second = ImageFileDirectory_v2(file.read(8))
            file.seek(int(number(tags[34665])))
            second.load(file)
            tags |= dict(second)
    return tags


def tags(path: Path) -> dict[int, object]:
    """What any photo says about how it was taken, without decoding it."""
    if path.suffix.lower() in {".dng", ".arw"}:
        return exif(path)
    from PIL import Image
    from pillow_heif import register_heif_opener

    register_heif_opener()
    with Image.open(path) as image:
        return dict(image.getexif().get_ifd(34665))


def number(tag: object) -> float:
    """The value of a tag as a number, or 0 without one."""
    if not tag:
        return 0.0
    if not isinstance(tag, str | bytes | SupportsFloat):
        raise TypeError(f"not a number: {type(tag).__name__}")
    return float(tag)


def with_green(frame: Floats, green: Floats) -> Developed:
    """Keeps the green of every pixel next to a photo that has it, for finer measurements."""
    photo = frame.view(Developed)
    photo.green = green
    return photo


def developed(image: NDArray[np.number], black: Sequence[float], white: float, flip: int) -> Developed:
    """A photo already developed into colours: keeps one colour for each pixel, like a sensor."""
    dark = np.array(black[:3], np.float32)
    light = (image[..., :3].astype(np.float32) - dark) / (white - dark)
    if flip == 3:
        light = np.ascontiguousarray(light[::-1, ::-1])
    full = light[..., 1]
    flat = full.copy()
    flat[0::2, 0::2], flat[1::2, 1::2] = light[0::2, 0::2, 0], light[1::2, 1::2, 2]
    rows, columns = (side // 2 * 2 for side in flat.shape)
    return with_green(flat[:rows, :columns], full[:rows, :columns])


def mosaic(
    image: NDArray[np.number], pattern: NDArray[np.integer] | None, black: Sequence[float], white: float, flip: int
) -> Floats:
    """Brightness from 0 to 1, upright, and always starting with a red pixel."""
    if image.ndim == 3:
        return developed(image, black, white, flip)
    if pattern is None or pattern.shape != (2, 2):
        raise Unreadable("this RAW file has an unusual colour layout that cannot be measured")
    image = image.astype(np.float32)
    for row in (0, 1):
        for column in (0, 1):
            level = black[pattern[row, column]]
            image[row::2, column::2] = (image[row::2, column::2] - level) / (white - level)
    if flip == 3:
        rows, columns = image.shape
        image = image[::-1, ::-1]
        pattern = np.array([[pattern[(rows - 1 - r) % 2, (columns - 1 - c) % 2] for c in (0, 1)] for r in (0, 1)])
    row, column = np.argwhere(pattern == 0)[0]
    if pattern[1 - row, 1 - column] != 2:
        raise Unreadable("this RAW file has an unusual colour layout that cannot be measured")
    image = image[row:, column:]
    return image[: image.shape[0] // 2 * 2, : image.shape[1] // 2 * 2]


def load(path: Path) -> Floats:
    """The photo in a RAW file."""
    import rawpy

    tags = exif(path)
    try:
        with rawpy.imread(str(path)) as raw:
            image = raw.raw_image_visible
            black = list(raw.black_level_per_channel)
            white = float(raw.white_level)
            if image.ndim == 3:
                # Developed photos can be stored much darker than they are: BaselineExposure (DNG tag 50730)
                # says by how many stops. iPhones store them 7 times darker.
                white /= 2 ** max(number(tags.get(50730)), 0)
            frame = mosaic(image, raw.raw_pattern, black, white, raw.sizes.flip)
    except rawpy.LibRawError as problem:
        raise Unreadable(f"cannot read {Path(path).name}: {problem}") from None
    return frame


def lens(path: Path) -> tuple[float, str, list[float], Shot]:
    """What the file says: equivalent focal length or 0, name and zoom range of the lens, and the exposure."""
    try:
        found_tags = tags(path)
        found = found_tags.get(41989)
        limits = found_tags.get(42034) or ()
        if not isinstance(limits, tuple):
            raise TypeError("the zoom range of a lens must be several numbers")
        reach = [round(number(mm), 1) for mm in limits[:2]]
        name = str(found_tags.get(42036) or "").strip("\0 ")
        speed = found_tags.get(34855)
        shot: Shot = {
            "seconds": number(found_tags.get(33434)),
            "aperture": round(number(found_tags.get(33437)), 1),
            "iso": int(number(speed[0] if isinstance(speed, tuple) else speed)),
        }
        return number(found[0] if isinstance(found, tuple) else found), name, reach, shot
    except OSError, SyntaxError, TypeError, ValueError, ZeroDivisionError:
        return 0.0, "", [], {"seconds": 0, "aperture": 0, "iso": 0}
