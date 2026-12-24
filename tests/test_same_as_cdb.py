"""The measuring code that also exists in cdb must give the same results there.

cdb keeps its own copy for its camera check. If a test here fails, a fix is missing in one of the
two: see "Measuring Code Exists Twice" in AGENTS.md. The submodule `cdb` holds a fixed version, so
a change there is noticed once the submodule is updated.
"""

import importlib
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import numpy as np
import pytest
from scipy import ndimage

from realdetail import chart, faults, raw, sharpness
from realdetail.shapes import Edge, Floats, Found
from tests.made_up import Camera

SCRIPTS = Path(__file__).parents[1] / "cdb" / ".claude" / "skills" / "camera-check" / "scripts"
CLOSE = 1e-6  # of the value: only rounding may differ


class Theirs:
    """The modules of cdb."""

    def __init__(self) -> None:
        names = ("chart", "sharpness", "analysis", "extras", "phone")
        self.chart, self.sharpness, self.analysis, self.extras, self.phone = map(importlib.import_module, names)


@pytest.fixture(scope="module")
def cdb() -> Iterator[Theirs]:
    assert SCRIPTS.exists(), "cdb is missing: run `git submodule update --init`"
    before = set(sys.modules)
    sys.path.insert(0, str(SCRIPTS))
    try:
        yield Theirs()
    finally:
        sys.path.remove(str(SCRIPTS))
        for name in set(sys.modules) - before:
            if str(getattr(sys.modules[name], "__file__", None)).startswith(str(SCRIPTS)):
                del sys.modules[name]


@pytest.fixture(scope="module")
def wall() -> Floats:
    """All five sheets, with bent lines, dark corners, colour fringes and noise."""
    camera = Camera(barrel=0.05)
    light = 0.45 * camera.photo((40.0, -30.0, 1580 * 24 / 34.6), 24, 0.6)
    height, width = light.shape
    y, x = np.mgrid[0:height, 0:width] - np.array([height / 2, width / 2])[:, None, None]
    light = light * (1 - 0.3 * (x**2 + y**2) / (width / 2) ** 2)
    photo = light.copy()
    photo[0::2, 0::2] = ndimage.shift(light, (0.6, -0.4), order=1, mode="nearest")[0::2, 0::2]
    photo[1::2, 1::2] = ndimage.shift(light, (-0.5, 0.7), order=1, mode="nearest")[1::2, 1::2]
    return photo + camera.random.normal(0, 0.003, photo.shape)


@pytest.fixture(scope="module")
def middle() -> Floats:
    """Only the middle sheet, as in a photo of a long lens."""
    camera = Camera()
    return 0.45 * camera.photo((0.0, 0.0, 2210.0), 60, 0.8) + camera.random.normal(0, 0.003, camera.shape)


def as_theirs(found: Found) -> dict[str, object]:
    """Where the discs are, the way cdb writes it."""
    return {**found.places} if found.scale is None else {**found.places, "scale": found.scale}


def same(ours: object, theirs: object) -> None:
    if isinstance(ours, dict) and isinstance(theirs, dict):
        assert ours.keys() == theirs.keys()
        for name, value in ours.items():
            same(value, theirs[name])
    else:
        assert ours == pytest.approx(theirs, rel=CLOSE, abs=1e-9)


def same_edges(cdb: Theirs, photo: Floats, found: Found) -> None:
    """The sharpness of every sheet, and all that its edges show."""
    ours: list[Edge] = []
    theirs: list[dict[str, object]] = []
    result = sharpness.measure(photo, found, 35.7, ours)
    assert result
    same(result, cdb.sharpness.measure(photo, as_theirs(found), 35.7, theirs))
    assert len(ours) == len(theirs) >= 4
    for our, their in zip(ours, theirs, strict=True):
        for name, value in our.items():
            same(value, their[name])


def test_the_printed_drawing(cdb: Theirs) -> None:
    np.testing.assert_array_equal(chart.sheet(4), cdb.chart.sheet(4))


def test_finding_all_sheets_and_their_sharpness(cdb: Theirs, wall: Floats) -> None:
    green = faults.planes(wall)[1]
    found = chart.locate(green)
    assert set(found.places) == set(chart.NAMES)
    same(found.places, cdb.chart.locate(green))
    same_edges(cdb, wall, found)


def test_finding_the_middle_sheet_and_its_sharpness(cdb: Theirs, middle: Floats) -> None:
    green = faults.planes(middle)[1]
    found = chart.locate_middle(green)
    assert found is not None
    same(as_theirs(found), cdb.chart.locate_middle(green))
    same_edges(cdb, middle, found)


def test_a_photo_without_the_chart(cdb: Theirs) -> None:
    plain = np.full((600, 800), 0.4)
    assert chart.locate_middle(plain) is None
    assert not cdb.chart.locate_middle(plain)


def test_faults_of_the_lens(cdb: Theirs, wall: Floats) -> None:
    green = faults.planes(wall)[1]
    found = chart.locate(green)
    windows = chart.windows(found, green.shape)
    assert windows == cdb.chart.windows(as_theirs(found), green.shape)
    fringes = faults.color_fringes(wall, windows)
    assert min(fringes.values()) > 0.5
    same(fringes, cdb.analysis.color_fringes(wall, windows))
    bent = faults.distortion(wall, found)
    assert bent is not None
    assert abs(bent["percent"]) > 1
    same(bent, cdb.extras.distortion(wall, as_theirs(found)))
    same(faults.dark_corners(wall, found), cdb.extras.dark_corners(wall, as_theirs(found)))


@pytest.mark.parametrize("flip", [0, 3])
@pytest.mark.parametrize("pattern", [[[0, 1], [3, 2]], [[2, 3], [1, 0]], [[1, 0], [2, 3]]])
def test_colour_layouts_of_raw_files(cdb: Theirs, pattern: list[list[int]], flip: int) -> None:
    image = np.random.default_rng(1).integers(64, 1023, (12, 16), np.uint16)
    settings = np.array(pattern), [64, 65, 66, 67], 1023.0, flip
    np.testing.assert_allclose(raw.mosaic(image, *settings), cdb.phone.mosaic(image, *settings), rtol=CLOSE)


@pytest.mark.parametrize("flip", [0, 3])
def test_raw_files_that_are_already_developed(cdb: Theirs, flip: int) -> None:
    image = np.random.default_rng(1).integers(64, 4095, (12, 16, 3), np.uint16)
    ours = raw.mosaic(image, None, [64, 65, 66], 4095.0, flip)
    theirs = cdb.phone.mosaic(image, None, [64, 65, 66], 4095.0, flip)
    np.testing.assert_allclose(ours, theirs, rtol=CLOSE)
    green = raw.green_of(ours)
    assert green is not None
    np.testing.assert_allclose(green, theirs.green, rtol=CLOSE)


def test_a_small_difference_is_noticed(cdb: Theirs, middle: Floats, monkeypatch: pytest.MonkeyPatch) -> None:
    """This test would be useless if it passed whatever cdb does."""
    module: ModuleType = cdb.sharpness
    found = chart.locate_middle(faults.planes(middle)[1])
    assert found is not None
    ours = sharpness.measure(middle, found, 35.7)
    same(ours, module.measure(middle, as_theirs(found), 35.7))
    monkeypatch.setattr(module, "SQUARE", module.SQUARE * 1.01)
    with pytest.raises(AssertionError):
        same(ours, module.measure(middle, as_theirs(found), 35.7))
