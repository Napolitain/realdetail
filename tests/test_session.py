import hashlib
import shlex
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
        self.zooms: list[float] = []
        self.discarded: list[str] = []

    def prepare(self, step: session.Step) -> None:
        self.zoom = step.zoom
        self.zooms.append(step.zoom)

    def shoot(self, folder: Path) -> list[Path]:
        self.count += 1
        return [save(folder / f"{self.count:04}.jpg", self.spoil(self.count, self.views[int(self.zoom)]))]

    def discard(self, files: list[Path], say: Callable[[str], None]) -> None:
        self.discarded = [file.name for file in files]
        session.erase(files)

    def finish(self, say: Callable[[str], None]) -> None:
        say(f"finished after {self.count}")


def test_bad_photos_are_taken_again_and_kept_aside(tmp_path: Path, views: dict[int, Floats]) -> None:
    def spoil(number: int, light: Floats) -> Floats:
        if number == 3:
            light = light.copy()
            down, across = light.shape[0] // 2, light.shape[1] // 2
            light[down + 100 :, across - 300 : across + 300] = 0.01  # Somebody stands before the middle sheet.
        return np.full_like(light, 0.4) if number == 5 else light

    test, said = plan(tmp_path), []
    camera = Fake(views, spoil)
    session.go(test, say=said.append, connect=lambda *_: camera)
    assert camera.count == 1 + 2 * 2 * 2 + 2
    assert camera.discarded == ["0001.jpg"]
    assert camera.zooms == [50, 50, 35, 50, 35]  # The check, and then two rounds from the longest zoom.
    assert sum("something moved into the view" in line for line in said) == 1
    assert sum("the middle sheet was not found" in line for line in said) == 1
    assert len(list((tmp_path / "test-not-used").rglob("*.jpg"))) == 2
    assert len(list((tmp_path / "test").rglob("*.jpg"))) == 8
    assert "finished after 11" in said
    # Starting again takes nothing more.
    session.go(test, say=said.append, connect=lambda *_: camera)
    assert camera.count == 11
    names = {cameras.series(file, tmp_path / "test") for file in (tmp_path / "test").rglob("*.jpg")}
    assert names == {"jpeg"}


def test_wrong_zoom_stops_after_three_tries(tmp_path: Path, views: dict[int, Floats]) -> None:
    camera = Fake({35: views[50], 50: views[50]}, lambda _, light: light)
    with pytest.raises(session.Problem, match="taken at 50 mm instead of 35 mm"):
        session.go(plan(tmp_path), say=lambda _: None, connect=lambda *_: camera)
    assert camera.count == 1 + 2 + session.TRIES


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

    def __init__(self, front: str = "camera.app", ends: tuple[str, ...] = ("jpg",)) -> None:
        self.front, self.ends, self.taps, self.now, self.broken = front, ends, [], 1_798_000_000, False
        self.looks, self.finished = 0, 0
        self.files = {"/sdcard/DCIM/old.jpg": (b"holiday", 1_700_000_000)}

    def __call__(self, *words: str, seconds: float = 0) -> str:
        match words:
            case ("adb", "shell", "dumpsys", "window"):
                return f"  mCurrentFocus=Window{{1 u0 {self.front}/Main}}\n"
            case ("adb", "shell", "input", "tap", x, y):
                self.taps.append((x, y))
                self.now += 10
                for end in self.ends:
                    self.files[f"/sdcard/DCIM/it's {len(self.taps)}.{end}"] = (f"{self.now}{end}".encode(), self.now)
                return ""
            case ("adb", "shell", command):
                return self.shell(command)
            case ("adb", "pull", "-a", path, target):
                Path(target).write_bytes(b"half" if self.broken else self.files[path][0])
                return ""
            case ("adb", "get-serialno"):
                return "PHONE\n"
            case _:
                raise AssertionError(f"not allowed: {words}")

    def shell(self, command: str) -> str:
        match shlex.split(command):
            case ["find", "/sdcard/DCIM", "-type", "f", "-not", "-path", "*/.*", "-exec", "stat", *_]:
                self.looks += 1
                if self.looks == self.finished:  # the quick first version is replaced
                    newest = max(self.files, key=lambda path: self.files[path][1])
                    self.files[newest] = (b"finished", self.files[newest][1])
                return "".join(f"{len(data)} {time} {path}\n" for path, (data, time) in self.files.items())
            case ["date", "+%s %z"]:
                return f"{self.now} +0100\n"
            case ["sha256sum", path]:
                return f"{hashlib.sha256(self.files[path][0]).hexdigest()}  {path}\n"
            case ["rm", path]:
                del self.files[path]
                return ""
            case _:
                raise AssertionError(f"not allowed: {command}")


def test_phone_is_tapped_only_in_the_camera_app(tmp_path: Path) -> None:
    device = plan(tmp_path).cameras[0]
    other = Android("messages.app")
    with pytest.raises(session.Problem, match="open the camera app"):
        session.Phone(device, tmp_path, other).prepare(device.steps[1])
    assert other.taps == []
    files = session.Phone(device, tmp_path, Android()).shoot(tmp_path)
    assert [file.name for file in files] == ["it's 1.jpg"]
    assert files[0].exists()


def test_phone_loses_only_the_photos_of_the_test_and_keeps_doubtful_ones(tmp_path: Path) -> None:
    test = plan(tmp_path)
    test.folder.mkdir()
    android, said = Android(), []
    phone = session.Phone(test.cameras[0], test.folder, android)
    one, two, three = (phone.shoot(test.folder)[0] for _ in range(3))
    # The first was set aside as a bad photo, the second was damaged here, and the person took one more.
    aside = tmp_path / "test-not-used"
    aside.mkdir()
    one.rename(aside / one.name)
    two.write_bytes(b"x" * two.stat().st_size)
    android.files["/sdcard/DCIM/mine.jpg"] = (b"mine", android.now)
    phone.finish(said.append)
    assert set(android.files) == {"/sdcard/DCIM/old.jpg", "/sdcard/DCIM/mine.jpg", f"/sdcard/DCIM/{two.name}"}
    assert three.exists()
    assert "no identical copy" in said[0]
    assert "removed 2 files" in said[1]


def test_phone_keeps_its_photos_if_the_plan_says_so(tmp_path: Path) -> None:
    device = plan(tmp_path).cameras[0]
    device.keep = True
    android = Android()
    phone = session.Phone(device, tmp_path, android)
    phone.shoot(tmp_path)
    phone.finish(lambda _: None)
    assert len(android.files) == 2


def test_phone_waits_for_the_finished_version_of_a_photo(tmp_path: Path) -> None:
    android = Android()
    android.finished = 9  # the size stayed the same for almost 3 s before, as on a vivo
    [file] = session.Phone(plan(tmp_path).cameras[0], tmp_path, android).shoot(tmp_path)
    assert file.read_bytes() == b"finished"


def test_broken_copy_is_noticed_at_once(tmp_path: Path) -> None:
    android = Android()
    android.broken = True
    phone = session.Phone(plan(tmp_path).cameras[0], tmp_path, android)
    with pytest.raises(session.Problem, match="not copied correctly"):
        phone.shoot(tmp_path)
    assert not list(tmp_path.glob("*.jpg"))
    phone.finish(lambda _: None)
    assert len(android.files) == 2


def test_phone_waits_for_all_kinds_of_files(tmp_path: Path) -> None:
    device = plan(tmp_path).cameras[0]
    device.files = ["raw", "jpeg"]
    files = session.Phone(device, tmp_path, Android(ends=("jpg", "dng"))).shoot(tmp_path)
    assert {file.suffix for file in files} == {".jpg", ".dng"}


def test_wrong_file_format_stops_the_plan_at_the_check(tmp_path: Path, views: dict[int, Floats]) -> None:
    test = plan(tmp_path)
    test.cameras[0].files = ["heif", "raw"]
    camera = Fake(views, lambda _, light: light)
    with pytest.raises(session.Problem, match="no heif and no raw file"):
        session.go(test, say=lambda _: None, connect=lambda *_: camera)
    assert (camera.count, camera.discarded) == (1, ["0001.jpg"])
    assert not list(tmp_path.rglob("*.jpg"))


def test_wrong_file_format_during_a_series_is_set_aside(tmp_path: Path, views: dict[int, Floats]) -> None:
    test = plan(tmp_path)
    device, camera = test.cameras[0], Fake(views, lambda _, light: light)
    device.files = ["raw"]
    with pytest.raises(session.Problem, match="no raw file"):
        session.photograph(test, device, device.steps[0], test.folder / "a" / "b", camera, lambda _: None)
    assert len(list((tmp_path / "test-not-used").rglob("*.jpg"))) == 1


def test_check_photo_is_removed_from_the_phone_and_nothing_else(tmp_path: Path) -> None:
    device = plan(tmp_path).cameras[0]
    folder = tmp_path / "test-check"
    folder.mkdir()
    android = Android()
    phone = session.Phone(device, tmp_path / "test", android)
    other, one = phone.shoot(folder), phone.shoot(folder)
    phone.discard(one, lambda _: None)
    assert set(android.files) == {"/sdcard/DCIM/old.jpg", f"/sdcard/DCIM/{other[0].name}"}
    assert other[0].exists()
    assert not one[0].exists()


def test_check_stops_a_camera_that_stands_aside(tmp_path: Path) -> None:
    light = 0.45 * Camera().photo((200.0, 0.0, 2210.0), 50, 0.6)
    test, said = plan(tmp_path), []
    test.cameras[0].steps = [session.Step(50)]
    camera = Fake({50: light}, lambda _, seen: seen)
    with pytest.raises(session.Problem, match=r"in front of the disc: move the camera (19|20|21) cm left"):
        session.go(test, say=said.append, connect=lambda *_: camera)
    assert camera.count == 1
    assert any("angle: -5" in line for line in said)
    session.go(test, say=said.append, connect=lambda *_: camera, anyway=True)
    assert camera.count == 1 + 1 + 4
    assert any("going on, although" in line for line in said)


def test_check_needs_the_chart(tmp_path: Path, views: dict[int, Floats]) -> None:
    camera = Fake(views, lambda _, light: np.full_like(light, 0.4))
    with pytest.raises(session.Problem, match="point the camera at it"):
        session.go(plan(tmp_path), say=lambda _: None, connect=lambda *_: camera)
    assert camera.discarded == ["0001.jpg"]


def test_photos_taken_by_hand_are_checked_but_never_deleted(tmp_path: Path, views: dict[int, Floats]) -> None:
    test, said = plan(tmp_path), []
    device = test.cameras[0]
    device.how = "hand"
    folder = session.place(test, device, 1, device.steps[0])
    folder.mkdir(parents=True)
    photo = save(folder / "1.jpg", views[50])
    with pytest.raises(session.Problem, match="take the photos with"):
        session.go(test, say=said.append)
    assert photo.exists()
    assert any("angle:" in line for line in said)


def test_sony_is_used_through_cdb_with_settings_for_this_photo_only(tmp_path: Path) -> None:
    asked = []

    def cdb(*words: str, seconds: float = 0) -> str:
        asked.append(words)
        (Path(words[2]) / "1.ARW").write_text("photo")
        return ""

    device = session.Device("Sony", "sony", "sony", [], settings=["iso=640"])
    assert [file.name for file in session.Sony(device, cdb).shoot(tmp_path)] == ["1.ARW"]
    assert asked == [("cdb", "shoot", str(tmp_path), "--count", "1", "--only-computer", "--with", "iso=640")]
    device.keep = True
    session.Sony(device, cdb).shoot(tmp_path)
    assert "--only-computer" not in asked[1]


@pytest.mark.parametrize(
    ("old", "new", "why"),
    [
        ('how = "phone"', 'how = "magic"', "must be phone, sony or hand"),
        ('app = "camera.app"', "", "must name the camera app"),
        ('folder = "made-up"', 'folder = "../elsewhere"', "plain names"),
        ("photos = 2", "photos = 0", "at least 1"),
        ("steps = [{ zoom = 35, taps = [[1, 2]] }, { zoom = 50 }]", "steps = []", "at least one step"),
        ("shutter = [9, 9]", 'files = ["tiff"]', "`files` can hold"),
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
    assert len(session.read(example).cameras) == 4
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
