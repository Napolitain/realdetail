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


# As a Samsung names its lens at 1x, a vivo at its 3x, and a Pixel, which says 27 mm at every zoom.
MAIN, LONG, ONLY = check.Lens(6.5, 23.8, 1.0), check.Lens(22.48, 85.1, 3.7), check.Lens(4.44, 27.5, 1.0)


def taken(shown: float, says: float, glass: float, digital: float, away: float = 2210) -> Seen:
    """A photo that would show `shown` mm at 2210 mm, but was taken `away` mm from the chart."""
    width = 43.27 * away / shown
    return Seen(Path("a.jpg"), "finished", 12, 8, says, SHOT, "", width, 0.0, 0.4, None, None, glass, digital)


@pytest.mark.parametrize(
    ("photo", "zoom"),
    [
        (taken(35.7, 34, 6.5, 1.5), 34.8),
        (taken(47.6, 46, 6.5, 2.0), 46.3),
        # This phone counts the digital zoom from another lens.
        (taken(230.0, 230, 22.48, 10.0), 225),
        (taken(135.0, 135, 22.48, 5.87), 132.3),
        (taken(192.5, 27, 4.44, 7.0), 192.7),
    ],
)
def test_a_measured_lens_gives_the_exact_distance(photo: Seen, zoom: float) -> None:
    lenses = [MAIN, LONG, ONLY]
    here = check.spot(photo, photo, zoom, 2210, 1.0, lenses)
    assert here.distance == pytest.approx(2210, rel=0.002)
    assert here.vague == check.ENLARGED
    assert check.wrong(here, 2210, zoom, None) == []
    assert "within 4%" in check.announced(here, 2210, zoom)[0]
    for away in (1950, 2430):
        moved = photo._replace(width=photo.width * away / 2210)
        here = check.spot(moved, moved, zoom, 2210, 1.0, lenses)
        assert here.distance == pytest.approx(away, rel=0.002)
        assert f"about {here.distance:.0f} mm away instead of 2210 mm" in check.wrong(here, 2210, zoom, None)[0]


def test_the_nearest_measured_digital_zoom_counts() -> None:
    photo = taken(133.8, 27, 4.44, 4.77)
    both = [ONLY, check.Lens(4.44, 133.8, 4.77)]
    here = check.spot(photo, photo, 133.8, 2210, 1.0, both)
    assert here.distance == pytest.approx(2210)
    assert here.vague == check.MEASURED


@pytest.mark.parametrize(
    "photo",
    [
        taken(35.7, 34, 6.5, 0.0),  # no digital zoom in the file
        taken(35.7, 34, 0.0, 1.5),  # no true focal length
        taken(35.7, 34, 7.0, 1.0),  # a lens that was not measured
        taken(35.7, 35, 22.48, 1.0),  # counted from this lens, unlike in the measured photo
    ],
)
def test_without_a_measured_lens_the_distance_stays_rough(photo: Seen) -> None:
    here = check.spot(photo, photo, 34.8, 2210, 1.0, [MAIN, LONG])
    assert here.distance == pytest.approx(photo.focal / 35.7 * 2210)
    assert here.vague > check.NOMINAL
    assert here == check.spot(photo, photo, 34.8, 2210, 1.0)


@pytest.mark.parametrize("digital", [0.0, 1.0])
def test_a_file_that_hides_the_digital_zoom_leaves_the_distance_unknown(digital: float) -> None:
    photo = taken(55.1, 27, 4.44, digital)
    here = check.spot(photo, photo, 55.1, 2210, 1.0, [ONLY])
    assert here.distance is None
    assert check.wrong(here, 2210, 55.1, None) == []
    assert "distance: not known" in check.announced(here, 2210, 55.1)[0]


def test_a_rough_focal_length_only_excuses_what_it_can_explain() -> None:
    wide = taken(14.0, 13, 2.2, 1.0, away=2180)  # 13 for 14.0, and a little too near: 8.4% off
    here = check.spot(wide, wide, 13.6, 2210, 1.0)
    assert here.distance == pytest.approx(2024, abs=1)
    assert check.wrong(here, 2210, 13.6, None) == []
    wide = wide._replace(width=wide.width * 0.98)
    assert check.wrong(check.spot(wide, wide, 13.6, 2210, 1.0), 2210, 13.6, None) != []
