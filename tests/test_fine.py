"""The sixth sheet of chart 2, on made-up photos with known faults."""

import functools
import itertools

import numpy as np
import pytest
from scipy import ndimage

from realdetail import chart, detail, faults, fine, photos, sharpness
from realdetail.cameras import FINER, second
from realdetail.raw import with_green
from realdetail.shapes import Floats, Found, Row, Values
from tests.made_up import Camera, middle_of

FOCAL = 60


@functools.cache
def shot(chart_2: bool = True, board: bool = False, hung: tuple[int, int] = (0, 0), focal: float = FOCAL) -> Floats:
    """A photo from straight ahead."""
    camera = Camera((2400, 2400), 26.0, board=board, second=chart_2, hung=hung)
    light = 0.45 * camera.photo((0.0, 0.0, 2210.0), focal, 0.8)
    return light + camera.random.normal(0, 0.002, light.shape)


@functools.cache
def middle(focal: float = FOCAL) -> Found:
    return middle_of(faults.planes(shot(focal=focal))[1])[0]


def values(light: Floats, focal: float = FOCAL) -> Values:
    return fine.measure(with_green(light, light), middle(focal))


def number(found: Values, name: str) -> float:
    value = found[name]
    assert value is not None, name
    return value


def test_every_size_has_every_letter_once() -> None:
    letters = detail.letters()
    for size in {letter.size for letter in letters}:
        assert sorted(one.text for one in letters if one.size == size) == sorted(detail.LETTERS)
    for one in letters:
        assert abs(one.place[0]) + detail.height(one.size) < chart.SHEET[0] / 2 - 8
        assert one.place[1] - detail.height(one.size) / 2 >= detail.TOP
        assert one.place[1] + detail.height(one.size) < detail.FIELDS[100][1] - detail.FIELD[1] / 2
    for one, two in itertools.combinations(letters, 2):
        apart = np.abs(np.subtract(one.place, two.place)) - (detail.height(one.size) + detail.height(two.size)) / 2
        # Each is read in a square 1.5 times as large, which must hold no other letter.
        assert max(apart) > 0.4 * max(detail.height(one.size), detail.height(two.size))


def test_soft_dots_have_the_contrast_they_say() -> None:
    page = detail.paper()
    for contrast in detail.SOFT:
        size = (round(100 * chart.FINE), round(80 * chart.FINE))
        part = page[detail.around(detail.FIELDS[contrast], size)]
        low, high = part.min(), part.max()
        assert (high - low) / (high + low) == pytest.approx(contrast / 100, abs=0.01)
        assert (high + low) / 2 == pytest.approx(0.5, abs=0.01)


@pytest.mark.parametrize("board", [False, True])
def test_the_sheet_is_measured_on_wall_and_board(board: bool) -> None:
    found = values(shot(board=board))
    assert set(found) == set(photos.SECOND)
    assert 1500 < number(found, "letters") <= 2400
    assert 1200 < number(found, "soft 10") <= number(found, "soft 30") <= 2400
    # A plain lens and sensor keep faint detail as well as strong detail.
    assert number(found, "soft 30 kept") == pytest.approx(100, abs=6)
    assert number(found, "soft 10 kept") == pytest.approx(100, abs=8)


@pytest.mark.parametrize("board", [False, True])
def test_chart_1_has_none_of_these_values(board: bool) -> None:
    assert values(shot(chart_2=False, board=board)) == {}


def test_the_middle_sheet_reads_the_same_with_both_charts() -> None:
    one, two = (photos.texture(with_green(light, light), middle()) for light in (shot(chart_2=False), shot()))
    assert one is not None
    assert two is not None
    for before, after in zip(one, two, strict=True):
        assert after == pytest.approx(before, abs=0.01)


def test_a_sheet_that_hangs_a_little_off_reads_the_same() -> None:
    exact, off = values(shot()), values(shot(hung=(9, 12)))
    for name in photos.SECOND:
        assert number(off, name) == pytest.approx(number(exact, name), rel=0.08), name


def test_blur_lowers_the_limits_but_not_what_is_kept() -> None:
    blurred = ndimage.gaussian_filter(shot(), 2) + np.random.default_rng(1).normal(0, 0.002, shot().shape)
    sharp, soft = values(shot()), values(blurred)
    for name in ("letters", "soft 30", "soft 10"):
        assert number(soft, name) < 0.8 * number(sharp, name), name
    assert number(soft, "soft 10 kept") > 90


def test_software_that_takes_faint_detail_for_noise_is_caught() -> None:
    light = shot()
    smooth = ndimage.gaussian_filter(light, 2)
    found = values(np.where(np.abs(light - smooth) > 0.04, light, smooth))
    assert number(found, "soft 10 kept") < 50
    assert number(found, "soft 10 kept") < number(found, "soft 30 kept") < 80


def test_wrong_letters_do_not_count() -> None:
    """Letters that look sharp, but are not those that were printed."""
    letters, light = detail.letters(), shot().copy()
    corner, scale, along = sharpness.layout(with_green(light, light), middle())
    found = fine.find(light, corner["centre"], scale, along)
    assert found is not None
    before = fine.smallest(found)
    assert before is not None
    for size in range(3, 13):
        row = [one for one in letters if one.size == size]
        reach = round(0.9 * detail.height(size) * found.scale)
        parts = []
        for one in row:
            x, y = (round(float(at)) for at in found.at(np.array(one.place[0]), np.array(one.place[1])))
            parts.append((slice(y - reach, y + reach + 1), slice(x - reach, x + reach + 1)))
        copies = [light[part].copy() for part in parts]
        for part, other in zip(parts, copies[1:] + copies[:1], strict=True):
            light[part] = other
    after = fine.smallest(found._replace(green=light))
    assert after is not None
    assert after > 2 * before
    assert after == pytest.approx(detail.height(2), rel=0.3)


def test_long_zooms_that_cut_the_sheet_off_have_no_values() -> None:
    assert values(shot(focal=200), 200) == {}


def test_titles_of_chart_2_appear_only_with_its_photos() -> None:
    def row(some: Values) -> Row:
        # Only the values count here.
        return Row(**{"values": some})  # ty: ignore[missing-typed-dict-key]

    assert second([row({"real": 1.0})]) == {}
    assert second([row({"real": 1.0}), row({"soft 10": 900.0})]) == photos.SECOND
    assert {"letters", "soft 30", "soft 10"} <= set(FINER)
