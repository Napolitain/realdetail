import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from realdetail import cameras, conditions, main, photos, stance
from realdetail.shapes import Shot
from realdetail.sheet import Stand
from realdetail.stance import Seen
from tests.made_up import Camera, near

SHOT: Shot = {"seconds": 0.01, "aperture": 2.0, "iso": 400}


def seen(path: str) -> Seen:
    return Seen(Path(path), "RAW", 12.0, 0, 35.0, SHOT, "", 2732.0, 0.0, 0.2, (0.0, 0.0), None)


@pytest.fixture(scope="module")
def camera() -> Camera:
    return Camera()


@pytest.mark.parametrize("focal", [35, 85])  # All five sheets, and only the middle one.
@pytest.mark.parametrize("place", [(0.0, 0.0, 2210.0), (150.0, 0.0, 2210.0), (-60.0, 200.0, 2000.0)])
def test_position_and_angle_are_found(
    camera: Camera, place: tuple[float, float, float], focal: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    light = np.dstack([0.5 * camera.photo(place, focal, 0.6)] * 3)
    monkeypatch.setattr(photos, "finished", lambda _: photos.developed(light, [0, 0, 0], 1.0, 0))
    file = tmp_path / "a.jpg"
    Image.new("RGB", (8, 8)).save(file)
    one = stance.look(file)
    assert one is not None
    far = float(np.linalg.norm(place))
    row = conditions.step("made up", "", [one], far, 1.0)
    x, y, z = place
    near("sideways", row.sideways, -float(np.degrees(np.arctan2(x, z))), 0.3)
    near("upright", row.upright, -float(np.degrees(np.arctan2(y, np.hypot(x, z)))), 0.3)
    near("right", row.right, x, 15)
    near("below", row.below, y, 15)
    assert (one.sides is None) == (focal == 85)
    assert row.unsure is not None
    assert (row.unsure >= conditions.LENS) == (focal == 85)


def test_lux_follows_the_exposure() -> None:
    one = seen("a/1.dng")
    value = conditions.lux(one)
    assert value is not None
    # Paper at a fifth of full, at f/2, 1/100 s and ISO 400.
    near("lux", value, np.pi / 0.85 * 120 * 0.2 * 4 / 4, 0.1)
    slower = conditions.lux(one._replace(shot={**SHOT, "seconds": 0.02}, light=0.4))
    near("same light, other exposure", slower, value, 1e-6)
    assert conditions.lux(one._replace(light=0.97)) is None
    assert conditions.lux(one._replace(shot={**SHOT, "iso": 0})) is None


def test_cropped_photos_do_not_change_the_distance() -> None:
    wide = seen("a/1.jpg")._replace(width=43.27 * 2210 / 35)
    cropped = wide._replace(width=wide.width / 2)
    near("distance", conditions.distances([("a", wide), ("a", cropped)], 1.0)["a"], 2210, 1)
    assert conditions.distances([("a", wide._replace(focal=0.0))], 1.0) == {}


def test_doubts_name_what_was_wrong() -> None:
    folder = Path("/test")
    good = Stand((0.0, 0.0), (0.0, 0.0), 0.0)
    turned = good._replace(turn=(0.05 / 2210, 0.0))
    photos_seen = [seen(f"/test/good{n}/{i}.dng")._replace(stand=good) for n in range(3) for i in range(5)]
    photos_seen += [
        seen("/test/bad/1.dng")._replace(stand=turned, shot={**SHOT, "seconds": 0.25, "iso": 16}, sides=(0.5, -0.5))
    ]
    photos_seen += [seen("/test/bad/2.dng")._replace(stand=turned, light=0.35, sides=(0.5, -0.5))]
    photos_seen += [seen("/test/white/1.jpg")._replace(kind="finished", light=0.99, bits=8, focal=50.0)]
    setup = conditions.work_out(photos_seen, folder, 2210, 1.0, {"": 1000.0})
    text = "\n".join(setup.doubts)
    for part in (
        "light.json says 1000 lux",
        "white: its files suggest",
        "bad at 35 mm: slower than 1/20 s",
        "turned compared with the other cameras",
        "2 of 5 steps have fewer than 5 photos, some only 1",
        "white paper is clipped",
        "light or exposure at f/2 varies",
        "left is 0.5 stops brighter",
        "bottom is 0.5 stops brighter",
        "white: if this camera has it, also use RAW",
    ):
        assert part in text
    assert "good0 at" not in text
    assert "| bad  x2 |" in conditions.document(setup)


def test_setup_command_writes_both_files(
    camera: Camera, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "phone"
    folder.mkdir()
    assert main.main(["setup", str(tmp_path)]) == 1
    light = 0.45 * camera.photo((0.0, 0.0, 2210.0), 35, 0.6)
    Image.fromarray(np.uint8(light ** (1 / 2.2) * 255)).convert("RGB").save(folder / "1.jpg", quality=95)
    (folder / "2.jpg").write_text("broken")
    (tmp_path / "light.json").write_text('{"": 80}')
    monkeypatch.setattr(conditions, "read", lambda files: [one for one in map(stance.look, files) if one is not None])
    assert main.main(["setup", str(tmp_path)]) == 0
    assert "1 of 1 steps have fewer than 5 photos" in capsys.readouterr().out
    kept = json.loads((tmp_path / "setup.json").read_text())
    near("zoom", kept["steps"][0]["zoom"], 35, 0.6)
    sides = stance.look(folder / "1.jpg")
    assert sides is not None
    assert sides.sides is not None
    near("even light", max(map(abs, sides.sides)), 0, 0.05)
    assert "## To repeat it" in (tmp_path / "setup.md").read_text()


def test_a_missing_iso_is_said() -> None:
    old = seen("a/1.jpg")._replace(shot={**SHOT, "iso": 0})
    assert conditions.shown(conditions.step("old", "", [old], 2210, 1.0).iso, conditions.sensitivity) == "N/A"
    assert conditions.shown([400, 800], conditions.sensitivity) == "400 to 800"
    assert cameras.exposure(old.shot) == [0.01, 2.0, "N/A"]
    assert cameras.exposure(SHOT) == [0.01, 2.0, 400]


def test_merged_photos_do_not_decide_about_the_light_or_the_distance() -> None:
    folder = Path("test")
    ordinary = [seen(f"test/{name}/1.dng") for name in ("a", "b", "c")]
    # As if the merged photos were twice as bright, and their files named another focal length.
    names = ["a-merged", "b-merged", "c-merged"]
    odd = [seen(f"test/{name}/1.dng")._replace(light=0.4, focal=45.0) for name in names]
    alone = conditions.work_out(ordinary, folder, 2210, 1.0, {})
    both = conditions.work_out([*ordinary, *odd], folder, 2210, 1.0, {}, merged=names)
    counted = conditions.work_out([*ordinary, *odd], folder, 2210, 1.0, {})
    assert both.distance_seen == alone.distance_seen != counted.distance_seen
    assert [one.lux for one in both.lights] == [one.lux for one in alone.lights] != [one.lux for one in counted.lights]
    assert "a-merged/1.dng" in both.photos
    assert both.lenses == alone.lenses != {}
    only = conditions.work_out(odd, folder, 2210, 1.0, {}, merged=names)
    assert only.distance_seen
