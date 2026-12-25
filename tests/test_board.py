import itertools
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from realdetail import chart, faults, quality, sharpness
from realdetail.photos import finished
from tests.made_up import Camera, measured, near, value


@pytest.mark.parametrize("second", [False, True])
def test_sheets_fit_on_the_board_without_overlap(second: bool) -> None:
    corners = [(x * chart.BOARD_SPAN[0] / 2, y * chart.BOARD_SPAN[1] / 2) for x in (-1, 1) for y in (-1, 1)]
    places = [*corners, (0, 0), chart.GREYS, *(chart.BLANKS[:2] if second else chart.BLANKS)]
    places += [chart.DETAIL] * second
    for x, y in places:
        assert abs(x) + chart.SHEET[0] / 2 <= chart.BOARD[0] / 2 - 10
        assert abs(y) + chart.SHEET[1] / 2 <= chart.BOARD[1] / 2 - 10
    for one, two in itertools.combinations(places, 2):
        assert abs(one[0] - two[0]) >= chart.SHEET[0] or abs(one[1] - two[1]) >= chart.SHEET[1]


def test_instructions_give_both_places_of_every_sheet() -> None:
    places = chart.board_places()
    assert [name for name, _, _ in places] == [*chart.NAMES, "grey steps", "blank", "blank", "blank"]
    assert places[0][1:] == ((165, 120), (16.5, 15))
    assert places[3][1:] == ((1315, 730), (1166.5, 625))
    for _, middle, edge in places:
        assert (middle[0] - edge[0], middle[1] - edge[1]) == (chart.SHEET[0] / 2, chart.SHEET[1] / 2)
    # The same strip of board stays free on all sides.
    assert chart.BOARD[0] - places[3][2][0] - chart.SHEET[0] == places[0][2][0]
    assert chart.BOARD[1] - places[3][2][1] - chart.SHEET[1] == places[0][2][1]


def test_chart_2_has_the_sixth_sheet_instead_of_the_lowest_blank_one() -> None:
    first, second = chart.board_places(), chart.board_places(second=True)
    assert first[:-1] == second[:-1]
    assert second[-1] == ("fine detail", (740, 640), (591.5, 535))


def test_noise_is_measured_on_the_blank_sheets() -> None:
    # Two pixels for each mm; the places are in photo pixels, the slices in those of one colour.
    for rows, columns in quality.walls((2000, 3000), (1500, 1000), 2):
        left, right, top, low = columns.start - 750, columns.stop - 750, rows.start - 500, rows.stop - 500
        middle = np.sign(left) * chart.BLANKS[1][0]
        assert abs((left + right) / 2 - middle) + (right - left) / 2 < chart.SHEET[0] / 2
        assert max(-top, low) < chart.SHEET[1] / 2


@pytest.mark.parametrize("board", [True, False])
def test_layout_is_recognized(tmp_path: Path, board: bool) -> None:
    camera = Camera(barrel=0.02, board=board)
    light = 0.45 * camera.photo((0.0, 0.0, 2210.0), 45 * 34.6 / 36, 0.8)
    path = tmp_path / "photo.png"
    seen = np.clip(light + camera.random.normal(0, 0.003, light.shape), 0, 1) ** (1 / 2.2)
    Image.fromarray(np.uint8(np.round(seen * 255))).convert("RGB").save(path)
    raw = finished(path)
    whole = chart.locate(faults.planes(raw)[1])
    assert len(whole.places) == 5
    assert chart.on_board(whole) is board
    true = 45 / 36 * light.shape[1] / 2210
    near("pixels per mm", sharpness.layout(raw, whole)[1], true, 0.02 * true)
    bent = faults.distortion(raw, whole)
    assert bent is not None
    near("barrel", bent["percent"], 100 * (1 / 1.03 - 1), 0.8)
    found = measured(path)
    assert found["hung"] == ("board" if board else "wall")
    near("corners are as sharp as the centre", value(found, "corners") / value(found, "centre"), 1, 0.1)
    near("no dark corners", found["values"]["dark"], 0, 0.05)
