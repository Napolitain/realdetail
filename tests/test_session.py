from collections.abc import Callable
from pathlib import Path
from typing import TypedDict

import numpy as np
import pytest
from PIL import Image

from realdetail import cameras, main, session
from realdetail.shapes import Floats, Look, Pictured, Taken
from tests.made_up import Camera

PLAN = """
folder = "{folder}"
photos = 2
rounds = 2

[[camera]]
name = "Made up"
folder = "made-up"
series = "jpeg"
how = "phone"
app = "camera.app"
shutter = [9, 9]
steps = [{{ zoom = 35, taps = [[1, 2]] }}, {{ zoom = 50 }}]
"""


class Change(TypedDict, total=False):
    """What differs from a good photo."""

    seen: float
    sharp: float
    light: float
    tiny: Floats


@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(session.time, "sleep", lambda _: None)


@pytest.fixture(scope="module")
def views() -> dict[int, Floats]:
    camera = Camera((1200, 1600))
    return {zoom: 0.45 * camera.photo((0.0, 0.0, 2210.0), zoom, 0.6) for zoom in (35, 50)}


def save(path: Path, light: Floats) -> Path:
    Image.fromarray(np.uint8(np.clip(light, 0, 1) ** (1 / 2.2) * 255)).convert("RGB").save(path, quality=95)
    return path


def plan(tmp_path: Path) -> session.Plan:
    file = tmp_path / "plan.toml"
    file.write_text(PLAN.format(folder=(tmp_path / "test").as_posix()))
    return session.read(file)


class Fake:
    """A camera that takes the photos it is told to."""

    def __init__(self, views: dict[int, Floats], spoil: Callable[[int, Floats], Floats]) -> None:
        self.views, self.spoil, self.zoom, self.count = views, spoil, 0.0, 0

    def prepare(self, step: session.Step) -> None:
        self.zoom = step.zoom

    def shoot(self, folder: Path) -> list[Path]:
        self.count += 1
        return [save(folder / f"{self.count:04}.jpg", self.spoil(self.count, self.views[int(self.zoom)]))]


def test_bad_photos_are_taken_again_and_kept_aside(tmp_path: Path, views: dict[int, Floats]) -> None:
    def spoil(number: int, light: Floats) -> Floats:
        if number == 2:
            light = light.copy()
            light[-400:, -400:] = 0.01  # Somebody walks in.
        return np.full_like(light, 0.4) if number == 4 else light

    test, said = plan(tmp_path), []
    camera = Fake(views, spoil)
    session.go(test, say=said.append, connect=lambda _: camera)
    assert camera.count == 2 * 2 * 2 + 2
    assert sum("something moved into the view" in line for line in said) == 1
    assert sum("the middle sheet was not found" in line for line in said) == 1
    assert len(list((tmp_path / "test-not-used").rglob("*.jpg"))) == 2
    assert len(list((tmp_path / "test").rglob("*.jpg"))) == 8
    # Starting again takes nothing more.
    session.go(test, say=said.append, connect=lambda _: camera)
    assert camera.count == 10
    names = {cameras.series(file, tmp_path / "test") for file in (tmp_path / "test").rglob("*.jpg")}
    assert names == {"jpeg"}


def test_wrong_zoom_stops_after_three_tries(tmp_path: Path, views: dict[int, Floats]) -> None:
    camera = Fake({35: views[50], 50: views[50]}, lambda _, light: light)
    with pytest.raises(session.Problem, match="taken at 50 mm instead of 35 mm"):
        session.go(plan(tmp_path), say=lambda _: None, connect=lambda _: camera)
    assert camera.count == session.TRIES


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({}, ""),
        ({"sharp": 0.1}, "blurred"),
        ({"light": 0.99}, "too bright"),
        ({"seen": 2210.0}, "instead of 35 mm"),
        ({"tiny": np.ones((40, 40)) * 1.5}, "moved"),
    ],
)
def test_reasons_to_repeat(change: Change, why: str) -> None:
    good: Look = {"seen": 43.27 * 2210 / 35, "sharp": 0.3, "light": 0.5, "tiny": np.ones((40, 40)), "tilt": 0.0}
    changed: Look = {**good, **change}
    found = session.wrong(changed, [good], 35, 2210)
    assert why in found
    assert bool(why) == bool(found)


def test_reference_notices_a_different_setup(tmp_path: Path, views: dict[int, Floats]) -> None:
    test = plan(tmp_path)
    device = test.cameras[0]
    step = device.steps[0]
    light = iter((1.0, 1.0, 0.85))
    camera = Fake(views, lambda _, seen: seen * next(light))
    camera.prepare(step)
    assert session.reference(test, device, camera, "one") == []
    assert session.reference(test, device, camera, "two") == []
    assert any(line.startswith("light: -") for line in session.reference(test, device, camera, "three"))


def test_differences_name_each_change() -> None:
    first = {"light": 0.5, "distance": 1.0, "tilt": 0.0, "real": 3000.0}
    assert session.differences(first, first) == []
    now = {"light": 0.6, "distance": 1.02, "tilt": -1.5, "real": 2800.0}
    assert [line.split(":")[0] for line in session.differences(now, first)] == ["light", "distance", "tilt", "real"]


class Android:
    """Answers like adb, and refuses everything that the program must never do."""

    def __init__(self, front: str) -> None:
        self.front, self.files, self.taps = front, {"/sdcard/DCIM/old.jpg": 5}, []

    def __call__(self, *words: str, seconds: float = 0) -> str:
        match words:
            case ("adb", "shell", "dumpsys", "window"):
                return f"  mCurrentFocus=Window{{1 u0 {self.front}/Main}}\n"
            case ("adb", "shell", "input", "tap", x, y):
                self.taps.append((x, y))
                self.files[f"/sdcard/DCIM/new {len(self.taps)}.jpg"] = 100
                return ""
            case ("adb", "shell", command) if command.startswith("find /sdcard/DCIM -type f -exec stat"):
                return "".join(f"{size} {path}\n" for path, size in self.files.items())
            case ("adb", "pull", "-a", _, target):
                Path(target).write_text("photo")
                return ""
            case _:
                raise AssertionError(f"not allowed: {words}")


def test_phone_is_tapped_only_in_the_camera_app(tmp_path: Path) -> None:
    device = plan(tmp_path).cameras[0]
    other = Android("messages.app")
    with pytest.raises(session.Problem, match="open the camera app"):
        session.Phone(device, other).prepare(device.steps[0])
    assert other.taps == []
    phone = Android("camera.app")
    files = session.Phone(device, phone).shoot(tmp_path)
    assert [file.name for file in files] == ["new 1.jpg"]
    assert files[0].exists()


def test_sony_is_used_through_cdb_with_settings_for_this_photo_only(tmp_path: Path) -> None:
    asked = []

    def cdb(*words: str, seconds: float = 0) -> str:
        asked.append(words)
        (Path(words[2]) / "1.ARW").write_text("photo")
        return ""

    device = session.Device("Sony", "sony", "sony", [], settings=["iso=640"])
    assert [file.name for file in session.Sony(device, cdb).shoot(tmp_path)] == ["1.ARW"]
    assert asked == [("cdb", "shoot", str(tmp_path), "--count", "1", "--with", "iso=640")]


@pytest.mark.parametrize(
    ("old", "new", "why"),
    [
        ('how = "phone"', 'how = "magic"', "must be phone, sony or hand"),
        ('app = "camera.app"', "", "must name the camera app"),
        ('folder = "made-up"', 'folder = "../elsewhere"', "plain names"),
        ("photos = 2", "photos = 0", "at least 1"),
        ("rounds = 2", "roundz = 2", "not a complete plan"),
    ],
)
def test_mistakes_in_a_plan_are_explained(tmp_path: Path, old: str, new: str, why: str) -> None:
    file = tmp_path / "plan.toml"
    file.write_text(PLAN.format(folder=tmp_path.as_posix()).replace(old, new))
    with pytest.raises(session.Problem, match=why):
        session.read(file)


def test_example_plan_is_valid_and_problems_are_shown(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    example = Path(__file__).parents[1] / "examples" / "plan.toml"
    assert len(session.read(example).cameras) == 3
    file = tmp_path / "plan.toml"
    file.write_text(example.read_text().replace("~/Pictures", tmp_path.as_posix()))
    assert main.main(["shoot", str(file), "--camera", "another"]) == 1
    assert "take the photos with Another camera" in capsys.readouterr().out


def test_rounds_that_differ_are_unstable() -> None:
    def item(number: int, real: float) -> Taken:
        return {"path": Path(f"/a/round-{number}/35/x.jpg"), "values": {"real": real}}

    assert not cameras.unstable([item(1, 1000), item(1, 1200), item(2, 1100)], "real")
    assert cameras.unstable([item(1, 1430), item(2, 2250)], "real")
    assert not cameras.unstable([item(1, 1430), item(1, 2250)], "real")


def test_corner_close_ups_need_measured_corners() -> None:
    missed: Pictured = {"path": Path("a"), "corners": ["the room"] * 4, "values": {"real": 1.0}}
    found: Pictured = {"path": Path("b"), "corners": ["the chart"] * 4, "values": {"corners": 2000.0}}
    assert cameras.corner_views([missed]) is None
    assert cameras.corner_views([missed, found]) == ["the chart"] * 4
