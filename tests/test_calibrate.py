import json
from pathlib import Path
from typing import override

import pytest
from PIL import Image

from realdetail import calibrate, check, compare, main, outside, profiles, session, stance
from realdetail.shapes import Floats
from realdetail.stance import Seen
from tests.made_up import Camera
from tests.test_session import Android, save

FAR = 2210.0
PROFILE = """
name = "Made up"
how = "phone"
app = "camera.app"
shutter = [9, 9]
steps = [{ zoom = 50 }, { zoom = 35 }]
"""


@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(session.time, "sleep", lambda _: None)


@pytest.fixture(scope="module")
def straight() -> Floats:
    return 0.45 * Camera((1200, 1600)).photo((0.0, 0.0, FAR), 50, 0.6)


@pytest.fixture(scope="module")
def aside() -> Floats:
    return 0.45 * Camera((1200, 1600)).photo((150.0, 0.0, FAR), 50, 0.6)


@pytest.fixture
def seen(tmp_path: Path, straight: Floats) -> tuple[Seen, Seen]:
    both = session.seen_in([save(tmp_path / "seen.jpg", straight)])
    assert both is not None
    return both


def here(**changed: float | None) -> check.Spot:
    values: dict[str, float | None] = {"distance": FAR, "lux": 80.0, "sideways": 0.0, "upright": 0.0}
    values |= {"unsure": 0.1, "right": 0.0, "below": 0.0} | changed
    width, zoom = values.pop("width", None), values.pop("zoom", None)
    spot = check.Spot(width=width or 1912.0, zoom=zoom or 50.0, distance=None, lux=None, paper=0.6, roll=0.0)
    for name, value in values.items():
        setattr(spot, name, value)
    return spot


@pytest.mark.parametrize(
    ("changed", "state"),
    [
        ({}, "PASS"),
        ({"distance": None}, "PASS"),
        ({"distance": None, "zoom": 35.0}, "ADJUST"),  # the wrong zoom once passed
        ({"distance": 2500.0}, "ADJUST"),
        ({"right": 80.0, "sideways": -2.07}, "ADJUST"),
        ({"sideways": 1.5}, "ADJUST"),
        ({"roll": 2.5}, "ADJUST"),
        ({"paper": 0.96}, "ADJUST"),
        ({"lux": 5.0}, "ADJUST"),
        ({"right": None, "below": None, "sideways": None, "upright": None}, "UNSURE"),  # and so did this
    ],
)
def test_table_and_verdict_agree(seen: tuple[Seen, Seen], changed: dict[str, float | None], state: str) -> None:
    found = calibrate.evaluate(seen, here(**changed), calibrate.Target(FAR, 80.0), 50)
    assert found.state == state
    statuses = {one.status for one in found.metrics}
    assert ("FAIL" in statuses) == (state == "ADJUST")
    assert ("UNKNOWN" in statuses) == (state == "UNSURE" or changed.get("zoom") is not None)
    assert bool(found.todo) == (state != "PASS")
    assert f"**{state}**" in calibrate.render(found)


def session_before(folder: Path) -> Path:
    step = {"camera": "made-up", "series": "jpeg", "zoom": 50.0, "width": 1912, "photos": 5, "right": 80, "lux": 503.7}
    (folder / "setup.json").write_text(json.dumps({"distance": 2100, "steps": [step], "doubts": []}))
    return folder


def test_an_earlier_session_gives_distance_and_light_but_not_the_place(tmp_path: Path, seen: tuple[Seen, Seen]) -> None:
    before = session_before(tmp_path)
    target = calibrate.aim_for(calibrate.Wish(ref=before), "made-up", 50)
    assert (target.distance, target.lux) == (2100, 500)
    table = calibrate.render(calibrate.evaluate(seen, here(lux=500.0), target, 50))
    assert "**PASS**" in table
    assert "| Place, right of the disc (mm) | 0 | 0 | 80 | OK |" in table
    assert calibrate.aim_for(calibrate.Wish(ref=before, distance=2300), "made-up", 50).distance == 2300
    with pytest.raises(session.Problem, match="no photos of made-up near 200 mm"):
        calibrate.aim_for(calibrate.Wish(ref=before), "made-up", 200)


class Pictures(Android):
    """A phone whose photos show the chart, each from the next place."""

    def __init__(self, folder: Path, *views: Floats) -> None:
        super().__init__()
        self.shots = [save(folder / f"view-{at}.jpg", view).read_bytes() for at, view in enumerate(views)]

    @override
    def __call__(self, *words: str, seconds: float = 0) -> str:
        before = set(self.files)
        answer = super().__call__(*words, seconds=seconds)
        for path in self.files.keys() - before:
            self.files[path] = (self.shots[min(len(self.taps), len(self.shots)) - 1], self.files[path][1])
        return answer


@pytest.fixture
def profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    (tmp_path / "work").mkdir()
    monkeypatch.setattr(calibrate, "mkdtemp", lambda prefix: str(tmp_path / "work"))
    monkeypatch.setattr(session.teardown, "taken_at", lambda path, zone: None)
    file = tmp_path / "made-up.toml"
    file.write_text(PROFILE)
    return str(file)


def test_live_loop_repeats_until_right_and_leaves_nothing_on_the_phone(
    tmp_path: Path, profile: str, monkeypatch: pytest.MonkeyPatch, straight: Floats, aside: Floats
) -> None:
    phone, asked = Pictures(tmp_path, aside, straight), []
    monkeypatch.setattr(session, "run", phone)

    def confirm(text: str) -> bool:
        asked.append(text)
        return True

    monkeypatch.setattr(session, "confirm", confirm)
    assert main.main(["calibrate", "--profile", profile]) == 0
    assert len(phone.taps) == 2
    assert len(asked) == 1
    assert "move the camera" in asked[0]
    assert set(phone.files) == {"/sdcard/DCIM/old.jpg"}
    assert not (tmp_path / "work").exists()


def test_once_stops_after_one_photo_and_deletes_it(
    tmp_path: Path,
    profile: str,
    monkeypatch: pytest.MonkeyPatch,
    aside: Floats,
    capsys: pytest.CaptureFixture[str],
) -> None:
    phone = Pictures(tmp_path, aside)
    monkeypatch.setattr(session, "run", phone)
    assert main.main(["calibrate", "--profile", profile, "--once"]) == 1
    said = capsys.readouterr().out
    assert "**ADJUST**" in said
    assert "stopped:" in said
    assert set(phone.files) == {"/sdcard/DCIM/old.jpg"}


def test_a_photo_that_cannot_be_removed_keeps_its_copy(
    tmp_path: Path,
    profile: str,
    monkeypatch: pytest.MonkeyPatch,
    straight: Floats,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(session, "run", Pictures(tmp_path, straight))

    def unplugged(self: session.Phone, path: str) -> None:
        raise outside.Problem("adb: no device")

    monkeypatch.setattr(session.Phone, "delete", unplugged)
    assert main.main(["calibrate", "--profile", profile, "--once"]) == 1
    assert "could not be removed" in capsys.readouterr().out
    assert len(list((tmp_path / "work").rglob("*.jpg"))) == 1


def test_trying_a_profile_checks_every_step(
    tmp_path: Path, profile: str, monkeypatch: pytest.MonkeyPatch, straight: Floats
) -> None:
    phone, said = Pictures(tmp_path, straight), []  # it stays at 50 mm, although the profile also has 35
    monkeypatch.setattr(session, "run", phone)
    assert not calibrate.attempt(profile, FAR, "a4", said.append)
    assert [line for line in said if "wrong zoom" in line] == [
        "35 mm: wrong zoom, or the camera is not at this distance"
    ]
    assert set(phone.files) == {"/sdcard/DCIM/old.jpg"}


def test_photos_that_exist_are_checked_and_stay(
    tmp_path: Path, straight: Floats, capsys: pytest.CaptureFixture[str]
) -> None:
    photo = save(tmp_path / "good.jpg", straight)
    assert main.main(["calibrate", "--path", str(photo), "--zoom", "50"]) == 0
    assert "**PASS**" in capsys.readouterr().out
    assert main.main(["calibrate", "--path", str(photo)]) == 1
    assert "add --zoom" in capsys.readouterr().out
    save(tmp_path / "empty.jpg", straight * 0 + 0.4)
    assert main.main(["calibrate", "--path", str(tmp_path), "--zoom", "50", "--format", "json"]) == 1
    assert [one["state"] for one in json.loads(capsys.readouterr().out)] == ["LOST", "PASS"]
    assert photo.exists()
    assert main.main(["calibrate", "--path", str(tmp_path / "nothing")]) == 1


def test_profiles_are_listed_with_what_is_connected(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    there = [profiles.Connected("phone", "SECRET", "V2454A", "vivo"), profiles.Connected("phone", "SECRET", "X", "Y")]
    monkeypatch.setattr(profiles, "connected", lambda: (there, ["cdb is not installed"]))
    assert main.main(["profiles"]) == 0
    said = capsys.readouterr().out
    assert "connected: vivo V2454A: vivo-x200-ultra" in said
    assert "connected: Y X: no profile yet" in said
    assert "SECRET" not in said


def tagged(path: Path, digital: float | None, says: int = 47) -> Path:
    """Writes into a photo at 50 mm what a phone says: a rounded focal length, and its digital zoom."""
    about = Image.Exif()
    about.get_ifd(34665).update({37386: 6.5, 41989: says} | ({} if digital is None else {41988: digital}))
    with Image.open(path) as image:
        image.save(path, quality=95, exif=about)
    return path


LENSES = "lenses = [{ glass = 6.5, shows = 25.0, digital = 1.0 }]\n"


@pytest.mark.parametrize(("written", "digital"), [(1.5, 1.5), (0.0, 1.0), (None, 0.0)])
def test_the_file_tells_the_digital_zoom(
    tmp_path: Path, straight: Floats, written: float | None, digital: float
) -> None:
    assert stance.zoomed(tagged(save(tmp_path / "a.jpg", straight), written)) == (6.5, digital)
    assert stance.zoomed(tmp_path / "missing.jpg") == (0.0, 0.0)


def distances(said: str) -> list[tuple[int, str]]:
    found = [metric for one in json.loads(said) for metric in one["metrics"] if metric["label"] == "Distance"]
    return [(round(one["current"], -1), one["status"]) for one in found]


def test_photos_that_exist_use_the_measured_lens(
    tmp_path: Path, profile: str, straight: Floats, capsys: pytest.CaptureFixture[str]
) -> None:
    photo = tagged(save(tmp_path / "exact.jpg", straight), 2.0)
    words = ["calibrate", "--path", str(photo), "--profile", profile, "--format", "json"]
    assert main.main(words) == 0
    assert distances(capsys.readouterr().out) == [(2080, "OK")]
    with Path(profile).open("a") as file:
        file.write(LENSES)
    assert main.main(words) == 0
    assert distances(capsys.readouterr().out) == [(2210, "OK")]
    assert main.main([*words, "--distance", "2500"]) == 1
    assert distances(capsys.readouterr().out) == [(2210, "FAIL")]


def test_a_distance_that_only_rounding_explains_is_a_warning(seen: tuple[Seen, Seen]) -> None:
    rough = here(distance=FAR * 0.915, vague=0.09)
    found = calibrate.evaluate(seen, rough, calibrate.Target(FAR, 80.0), 50)
    assert found.passed
    assert "| Distance (mm) | 2022 | 2210 | WARN |" in calibrate.render(found)
    assert "| Distance may be off by (%) | 9 | — |  |" in calibrate.render(found)


def test_guided_calibration_uses_the_measured_lens(
    tmp_path: Path,
    profile: str,
    monkeypatch: pytest.MonkeyPatch,
    straight: Floats,
    capsys: pytest.CaptureFixture[str],
) -> None:
    phone = Pictures(tmp_path, straight)
    phone.shots = [tagged(tmp_path / "view-0.jpg", 2.0, says=46).read_bytes()]  # looks like 2033 mm: 8% too near
    monkeypatch.setattr(session, "run", phone)
    monkeypatch.setattr(session.Phone, "focus", lambda self: None)
    with Path(profile).open("a") as file:
        file.write(LENSES + "screen = [832, 0, 2752, 1440]\n")
    assert main.main(["calibrate", "--profile", profile]) == 0
    said = capsys.readouterr().out
    assert "Distance: 221 cm" in said
    assert "tripod" not in said


def test_an_earlier_session_is_read_with_the_same_lenses(tmp_path: Path, seen: tuple[Seen, Seen]) -> None:
    lenses = [check.Lens(6.5, 25.0, 1.0)]
    old = seen[0]._replace(focal=47.0)  # remembered before the lens was read
    query = compare.Query(lenses=lenses)
    assert compare._distances([old], query, 1.0) == []
    tagged(old.path, 2.0)
    assert compare._distances([old], query, 1.0) == pytest.approx([FAR], rel=0.005)
    assert compare._distances([old], compare.Query(), 1.0) == pytest.approx([FAR * 47 / 50], rel=0.005)
