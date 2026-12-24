import struct
from pathlib import Path

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from numpy.typing import NDArray
from scipy import ndimage
from scipy.special import erf

from realdetail import chart, faults, sharpness
from realdetail.raw import load
from realdetail.shapes import Edge, Floats

type Entry = tuple[int, int, int, bytes]  # tag, kind of value, number of values, and the values


def write_dng(path: Path, image: NDArray[np.number], orientation: int, equivalent: int = 35, stops: int = 0) -> None:
    """A small RAW file whose colours start with green, red, as some phones write them.

    An image with three colours is written as already developed, `stops` too dark.
    """

    def table(entries: list[Entry], start: int) -> bytes:
        """One TIFF directory at `start`; long values follow it."""
        room, body, extra = start + 2 + 12 * len(entries) + 4, b"", b""
        for tag, kind, count, data in sorted(entries):
            if len(data) > 4:
                place = struct.pack("<I", room + len(extra))
                extra += data + b"\0" * (len(data) % 2)
            else:
                place = data.ljust(4, b"\0")
            body += struct.pack("<HHI", tag, kind, count) + place
        return struct.pack("<H", len(entries)) + body + b"\0" * 4 + extra

    def short(tag: int, *values: int) -> Entry:
        return tag, 3, len(values), struct.pack(f"<{len(values)}H", *values)

    def long(tag: int, value: int) -> Entry:
        return tag, 4, 1, struct.pack("<I", value)

    def ratio(tag: int, above: int, below: int) -> Entry:
        return tag, 5, 1, struct.pack("<II", above, below)

    height, width, *colours = image.shape
    matrix = b"".join(struct.pack("<ii", v, 1) for v in (1, 0, 0, 0, 1, 0, 0, 0, 1))
    model = b"Made up\0"
    main = [long(254, 0), long(256, width), long(257, height), short(258, 16), short(259, 1), short(262, 32803)]
    main += [(271, 2, 8, model), (272, 2, 8, model), long(273, 4096), short(274, orientation), short(277, 1)]
    main += [long(278, height), long(279, image.size * 2), long(34665, 2048), short(33421, 2, 2)]
    main += [(33422, 1, 4, bytes([1, 0, 2, 1])), (50706, 1, 4, bytes([1, 4, 0, 0])), (50708, 2, 8, model)]
    main += [short(50714, 64), short(50717, 1023), (50721, 10, 9, matrix)]
    if colours:
        main = [entry for entry in main if entry[0] not in (258, 262, 277, 33421, 33422, 50714)]
        main += [short(258, 16, 16, 16), short(262, 34892), short(277, 3)]
        main += [(50730, 10, 1, struct.pack("<ii", stops, 1))]
    about = [ratio(33437, 169, 100), ratio(37386, 817, 100)] + ([short(41989, equivalent)] if equivalent else [])
    data = (b"II*\0" + struct.pack("<I", 8) + table(main, 8)).ljust(2048, b"\0")
    data = (data + table(about, 2048)).ljust(4096, b"\0")
    path.write_bytes(data + image.astype("<u2").tobytes())


def test_developed_raw_that_is_stored_too_dark(tmp_path: Path) -> None:
    image = np.full((400, 600, 3), 60)
    image[100:200] = 120
    write_dng(tmp_path / "developed.dng", image, 1, stops=2)
    frame = load(tmp_path / "developed.dng")
    assert abs(np.median(frame[:50]) - 4 * 60 / 1023) < 0.003
    assert abs(np.median(frame[120:180]) - 4 * 120 / 1023) < 0.003


@pytest.mark.parametrize("orientation", [1, 3])
def test_raw_is_upright_and_starts_with_red(tmp_path: Path, orientation: int) -> None:
    # Green 0.5, red 0.8, blue 0.2, and one dark corner to tell which way is up.
    image = np.full((600, 800), 0.5)
    image[0::2, 1::2], image[1::2, 0::2] = 0.8, 0.2
    image[:100, :100] = 0
    write_dng(tmp_path / "photo.dng", np.round(64 + image * 959), orientation)
    frame = load(tmp_path / "photo.dng")
    dark = frame[:40, :40] if orientation == 1 else frame[-40:, -40:]
    middle = frame[300:400, 300:400]
    colours = [middle[r::2, c::2].mean() for r, c in ((0, 0), (0, 1), (1, 0), (1, 1))]
    assert np.allclose(colours, [0.8, 0.5, 0.5, 0.2], atol=0.002)
    assert abs(float(dark.mean())) < 0.002


@pytest.mark.parametrize("blur", [0.5, 0.8, 1.5, 2.5])
def test_sharpness_of_a_known_blur(blur: float) -> None:
    random = np.random.default_rng(0)
    rows, columns = np.mgrid[0:400, 0:400].astype(float)
    angle, half = np.radians(chart.TILT), chart.SQUARE * 3
    right = (columns - 200.3) * np.cos(angle) + (rows - 199.6) * np.sin(angle)
    down = (rows - 199.6) * np.cos(angle) - (columns - 200.3) * np.sin(angle)

    def side(distance: Floats) -> Floats:
        return (erf((distance + half) / blur / 2**0.5) - erf((distance - half) / blur / 2**0.5)) / 2

    image = 0.45 - 0.42 * side(right) * side(down) + random.normal(0, 0.005, rows.shape)
    edges: list[Edge] = []
    sides = sharpness.square(image, 204, 197, 6.0, edges)
    true = np.sqrt(np.log(2) / 2) / np.pi / blur
    assert len(sides[0]) == len(sides[1]) == 2
    assert all(abs(value / true - 1) < 0.05 for direction in sides for value in direction)
    finest = np.sqrt(np.log(10) / 2) / np.pi / blur
    if finest < 0.5:
        assert abs(np.median([edge["fine"] for edge in edges]) / finest - 1) < 0.05


def test_shift_between_colours() -> None:
    texture = ndimage.gaussian_filter(np.random.default_rng(0).normal(0, 1, (400, 600)), 1.5)
    moved = ndimage.shift(texture, (0.3, -0.8), order=3, mode="nearest")
    shift = faults.shift_between(1 + 0.1 * texture, 1 + 0.1 * moved)
    assert np.allclose(shift, (-0.8, 0.3), atol=0.08)


@given(st.floats(0, 100))
def test_greys_stay_in_order(bright: float) -> None:
    assert 0 <= chart.grey(bright) <= chart.grey(min(bright + 1, 100)) <= 1.0001


def test_nothing_is_found_on_an_evenly_bright_wall() -> None:
    assert sharpness.centred(np.ones((200, 200)), 100, 100, 40) is None
