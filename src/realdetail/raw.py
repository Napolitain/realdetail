"""Reads RAW files: brightness from 0 to 1, upright, and always starting with a red pixel."""

from pathlib import Path

import numpy as np
from PIL.TiffImagePlugin import ImageFileDirectory_v2


class Unreadable(Exception):
    """A photo that cannot be measured, with the reason."""


class Developed(np.ndarray):
    """A photo that also has green, or all colours, for every pixel."""

    green = colours = None


def exif(path):
    """The tags of a DNG file, without decoding the photo."""
    with Path(path).open("rb") as file:
        first = ImageFileDirectory_v2(file.read(8))
        file.seek(first.next)
        first.load(file)
        tags = dict(first)
        if 34665 in tags:
            file.seek(0)
            second = ImageFileDirectory_v2(file.read(8))
            file.seek(tags[34665])
            second.load(file)
            tags |= dict(second)
    return tags


def with_green(frame, green):
    """Keeps the green of every pixel next to a photo that has it, for finer measurements."""
    photo = frame.view(Developed)
    photo.green = green
    return photo


def mosaic(image, pattern, black, white, flip):
    """Brightness from 0 to 1, upright, and always starting with a red pixel."""
    image = image.astype(np.float32)
    if image.ndim == 3:
        # Already developed into colours: keep one colour for each pixel, like a sensor.
        image = (image[..., :3] - np.float32(black[:3])) / (white - np.float32(black[:3]))
        full = image[..., 1]
        flat = full.copy()
        flat[0::2, 0::2], flat[1::2, 1::2] = image[0::2, 0::2, 0], image[1::2, 1::2, 2]
        rows, columns = (side // 2 * 2 for side in flat.shape)
        if flip == 3:
            # Turned around, the colours start with blue: lay them out again instead.
            return mosaic(np.ascontiguousarray(image[::-1, ::-1]), None, [0, 0, 0], 1.0, 0)
        return with_green(flat[:rows, :columns], full[:rows, :columns])
    else:
        if pattern is None or pattern.shape != (2, 2):
            raise Unreadable("this RAW file has an unusual colour layout that cannot be measured")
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


def load(path):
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
                white /= 2 ** max(float(tags.get(50730) or 0), 0)
            frame = mosaic(image, raw.raw_pattern, black, white, raw.sizes.flip)
    except rawpy.LibRawError as problem:
        raise Unreadable(f"cannot read {Path(path).name}: {problem}") from None
    return frame
