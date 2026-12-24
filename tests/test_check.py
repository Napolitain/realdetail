from dataclasses import replace
from pathlib import Path

import pytest

from realdetail import check
from realdetail.check import Spot
from realdetail.shapes import Shot
from realdetail.stance import Seen
from tests.made_up import near

GOOD = Spot(1150.0, 83.0, 2210.0, 80.0, 0.4, 0.0, 0.5, -0.5, 0.2, 5.0, -5.0)
SHOT: Shot = {"seconds": 0.01, "aperture": 2.0, "iso": 400}


@pytest.mark.parametrize(
    ("here", "why"),
    [
        (replace(GOOD, distance=2500.0), "about 2500 mm away instead of 2210 mm"),
        (replace(GOOD, distance=None, zoom=50.0), "looks like 50 mm instead of 83 mm"),
        (replace(GOOD, sideways=-5.0, right=193.0), "move the camera 19 cm left, and point"),
        (replace(GOOD, sideways=5.0, upright=-4.0, right=-193.0, below=155.0), "19 cm right and 16 cm up"),
        (replace(GOOD, upright=4.0, below=-155.0), "move the camera 16 cm down, and point"),
        # Parallel to the wall, but beside the disc.
        (
            replace(GOOD, sideways=0.0, upright=0.0, right=-100.0, below=0.0),
            "in front of the disc: move the camera 10 cm right",
        ),
        (replace(GOOD, sideways=0.0, upright=0.0, right=0.0, below=-200.0), "move the camera 20 cm down"),
        # In front of the disc, but looking elsewhere.
        (
            replace(GOOD, sideways=2.0, upright=0.0, right=0.0, below=0.0),
            "turn the camera 2.0 degrees left, without moving",
        ),
        (
            replace(GOOD, sideways=0.0, upright=6.0, right=0.0, below=0.0),
            "turn the camera 6.0 degrees up, without moving",
        ),
        (replace(GOOD, roll=-2.4), "rolled by -2.4 degrees"),
        (replace(GOOD, paper=0.97), "too bright"),
        (replace(GOOD, lux=1000.0), "1000 lux instead of 80"),
        (replace(GOOD, lux=15.0), "15 lux instead of 80"),
    ],
)
def test_each_mistake_is_explained(here: Spot, why: str) -> None:
    found = check.wrong(here, 2210, 83, 80)
    assert len(found) == 1
    assert why in found[0]


def test_a_good_or_unknown_setup_is_not_stopped() -> None:
    assert check.wrong(GOOD, 2210, 83, 80) == []
    assert check.wrong(replace(GOOD, lux=5.0), 2210, 83, None) == []
    # Four cm to the side, looking at the disc.
    assert check.wrong(replace(GOOD, sideways=-1.0, right=40.0), 2210, 83, 80) == []
    # The angle is only known within 2 degrees, so 7 cm may be a mistake.
    assert check.wrong(replace(GOOD, sideways=-1.8, right=70.0, unsure=2.0), 2210, 83, 80) == []
    unknown = replace(GOOD, distance=None, lux=None, sideways=None, upright=None, unsure=None, right=None, below=None)
    assert check.wrong(unknown, 2210, 83, 80) == []
    assert sum("not known" in line for line in check.announced(unknown, 2210, 83)) == 3
    assert "about 80 lux" in check.announced(GOOD, 2210, 83)[-1]
    assert "place: 19 cm left and 0 cm above the disc" in check.announced(replace(GOOD, right=-193.0), 2210, 83)


def test_distance_needs_a_focal_length_that_fits_the_zoom() -> None:
    one = Seen(Path("a.jpg"), "finished", 12, 8, 85.0, SHOT, "", 43.27 * 2210 / 85, 0.0, 0.4, None, None)
    near("distance", check.spot(one, one, 85, 2210, 1.0).distance, 2210, 1)
    near("on A3", check.spot(one, one, 85, 2210, 2**0.5).distance, 2210 * 2**0.5, 2)
    assert check.spot(one._replace(focal=24.0), one, 85, 2210, 1.0).distance is None


def test_later_checks_are_compared_with_the_first(tmp_path: Path) -> None:
    file = tmp_path / "new" / "checks.json"
    assert check.remembered(file, "phone 83", GOOD) == []
    assert check.remembered(file, "phone 83", GOOD) == []
    moved = replace(GOOD, width=1180.0, sideways=2.0, lux=60.0)
    assert check.remembered(file, "other 83", moved) == []
    assert check.remembered(file, "phone 83", moved) == [
        "2.6% further away",
        "turned by +1.5 degrees sideways",
        "-25% light",
    ]
