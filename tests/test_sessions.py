from pathlib import Path

import pytest

from realdetail import conditions, light, main, sessions
from realdetail.shapes import Shot
from realdetail.sheet import Stand
from realdetail.stance import Seen
from tests.made_up import near

SHOT: Shot = {"seconds": 0.01, "aperture": 2.0, "iso": 400}
TELE: Shot = {**SHOT, "aperture": 2.8}
FOLDER = Path("/test")
STAND = Stand((0.0, 0.0), (0.0, 0.0), 0.0)


def photo(minute: int, camera: str = "phone", lux: float = 100.0, shot: Shot = SHOT) -> Seen:
    """A photo at a time of the day, in some light."""
    path = FOLDER / camera / "raw" / f"{minute:04}.dng"
    time = f"2026:12:24 {minute // 60:02}:{minute % 60:02}:00"
    one = Seen(path, "RAW", 12.0, 0, 35.0, shot, time, 2732.0, 0.0, 0.1, (0.0, 0.0), STAND)
    value = light.lux(one)
    assert value is not None
    # Longer exposure instead of darker paper, as cameras do it.
    return one._replace(shot={**shot, "seconds": shot["seconds"] * value / lux})


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"roll": 0.4}, "rolled"),
        ({"width": 2732 * 1.04}, "another distance"),
        ({"stand": Stand((0.02 / 2210, 0.0), (0.0, 0.0), 0.0)}, "turned"),
        ({"shot": {**SHOT, "seconds": 0.001}}, "another light"),
    ],
)
def test_each_change_starts_a_session(change: dict[str, object], why: str) -> None:
    before = [photo(minute) for minute in range(3)]
    after = [photo(minute)._replace(**change) for minute in (60, 61)]  # ty: ignore[invalid-argument-type]
    found = sessions.sessions([*after, *before], fixed=True)
    assert [(len(one.photos), one.why) for one in found] == [(3, ""), (2, why)]


def test_small_errors_and_pauses_do_not_start_a_session() -> None:
    photos = [photo(0), photo(1)._replace(roll=0.1), photo(600)._replace(width=2732 * 1.005)]
    assert len(sessions.sessions(photos, fixed=True)) == 1


def test_a_zoom_ring_may_come_back_a_little_differently() -> None:
    photos = [photo(0), photo(1)._replace(width=2732 * 1.02)]
    assert len(sessions.sessions(photos, fixed=False)) == 1
    assert len(sessions.sessions(photos, fixed=True)) == 2


def test_a_session_starts_in_the_longest_pause() -> None:
    # The other lens comes first after the move, and cannot tell that the phone was moved.
    before = [photo(0), photo(1), photo(2, shot=TELE)]
    after = [photo(300, shot={**SHOT, "aperture": 1.8}), photo(301)._replace(roll=0.5)]
    found = sessions.sessions([*before, *after], fixed=True)
    assert [one.photos for one in found] == [before, after]


def test_photos_without_a_time_are_kept() -> None:
    photos = [photo(minute)._replace(time="") for minute in range(3)]
    assert [len(one.photos) for one in sessions.sessions(photos, fixed=True)] == [3]


@pytest.mark.parametrize(
    ("about", "typed", "expected"),
    [
        (5, None, ("5-10 lux", True)),
        (106, 7, ("50-150 lux", True)),
        (100_000, None, ("1000-100000 lux", True)),
        (33, None, ("about 30 lux", False)),
        (33, 60, ("50-150 lux", True)),
        (400, 300, ("about 400 lux", False)),
        (None, None, ("unknown light", False)),
        (None, 80, ("50-150 lux", True)),
    ],
)
def test_groups_of_light(about: float | None, typed: float | None, expected: tuple[str, bool]) -> None:
    assert light.group(about, typed) == expected


def test_each_camera_counts_once() -> None:
    levels = [("a", 300.0), ("a", 300.0), ("a", 300.0), ("b", 100.0), ("c", 80.0), ("d", None)]
    near("lux", light.typical(levels), 100, 0)


def test_an_earlier_test_corrects_a_single_camera() -> None:
    first = [photo(at, camera, lux) for at, (camera, lux) in enumerate((("a", 100.0), ("b", 60.0), ("c", 240.0)))]
    learnt = conditions.work_out(first, FOLDER, 2210, 1.0, {})
    assert learnt.lights[0].lux == 100
    near("too bright", learnt.lenses["c RAW f/2"], 2.4, 0.01)
    # In truth 100 lux, but this camera says 240.
    alone = [photo(at, "c", 240.0) for at in range(3)]
    rough = conditions.work_out(alone, FOLDER, 2210, 1.0, {})
    assert rough.lights[0].group == "about 200 lux"
    assert rough.lenses == {}
    assert any("only from c" in why for why in rough.doubts)
    better = conditions.work_out(alone, FOLDER, 2210, 1.0, {}, learnt.lenses)
    assert (better.lights[0].group, better.lights[0].lux) == ("50-150 lux", 100)
    assert not any("only from c" in why for why in better.doubts)


def test_different_lights_are_kept_apart() -> None:
    photos = [photo(at, camera, lux) for lux in (7, 100) for at, camera in enumerate("abc", start=int(lux) * 10)]
    setup = conditions.work_out(photos, FOLDER, 2210, 1.0, {})
    assert [one.group for one in setup.lights] == ["5-10 lux", "50-150 lux"]
    assert len(setup.sessions) == 6
    assert len(setup.steps) == 6
    assert setup.lenses == {}
    assert not any("varies" in why for why in setup.doubts)
    text = conditions.document(setup)
    assert "Group: 5-10 lux" in text
    assert "another light" in text


def test_a_photo_without_the_whole_sheet_is_left_out() -> None:
    wrong = photo(1)._replace(focal=460.0, width=5935.0)
    setup = conditions.work_out([photo(0), wrong], FOLDER, 2210, 1.0, {})
    assert [one.photos for one in setup.sessions] == [["phone/raw/0000.dng"]]
    assert "phone at 460 mm: the middle sheet is not all in view, so these photos are left out here" in setup.doubts


def test_measuring_needs_a_known_earlier_test(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        main.main(["setup", str(tmp_path), "--light-from", str(tmp_path)])


@pytest.mark.parametrize("text", ["5-10", "5-10 lux", " 5\N{EN DASH}10 Lux"])
def test_a_chosen_group_wins_over_the_photos(text: str) -> None:
    photos = [photo(at, camera) for at, camera in enumerate("abc")]
    setup = conditions.work_out(photos, FOLDER, 2210, 1.0, {"": 80, "a": text})
    assert {name: place.group for name, place in setup.photos.items()} == {
        "a/raw/0000.dng": "5-10 lux",
        "b/raw/0001.dng": "50-150 lux",
        "c/raw/0002.dng": "50-150 lux",
    }


def test_an_unknown_group_is_explained() -> None:
    with pytest.raises(ValueError, match="60-70 is none of 5-10 lux, 50-150 lux, 1000-100000 lux"):
        conditions.work_out([photo(0)], FOLDER, 2210, 1.0, {"": "60-70"})


def test_photos_know_how_they_were_placed() -> None:
    aside = Stand((0.07 / 2210, 0.0), (0.0, 0.0), 0.0)
    photos = [photo(0)._replace(stand=aside), photo(1)._replace(stand=None)]
    photos += [photo(90, "near")._replace(width=43.27 * 1900 / 35), photo(95, "cropped")._replace(width=1300.0)]
    found = conditions.work_out(photos, FOLDER, 2210, 1.0, {}).photos
    near("angle", found["phone/raw/0000.dng"].angle, 4.0, 0.05)
    # The other photo of the session tells the angle.
    near("same session", found["phone/raw/0001.dng"].angle, 4.0, 0.05)
    near("nearer", found["near/raw/0090.dng"].away, 0.14, 0.001)
    assert found["cropped/raw/0095.dng"].away is None
