import hashlib
import shlex
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pytest

from realdetail import burst, session
from realdetail.shapes import Look

CAMERA = burst.FOLDER


def seen(**changes: float) -> Look:
    known = {"seen": 500.0, "light": 0.5, "sharp": 1000.0} | changes
    return Look(seen=known["seen"], tilt=0.0, sharp=known["sharp"], light=known["light"], tiny=np.ones((40, 40)))


def test_script_focuses_once_for_each_zoom_and_only_in_the_camera_app() -> None:
    lines = burst.script(
        "camera.app", [], [burst.Series("0", [[1, 2]], (7, 8), 3), burst.Series("1", [], (7, 9), 1)], 0.7
    ).splitlines()
    assert [line for line in lines if line.startswith("shot ")] == ["shot 0"] * 3 + ["shot 1"]
    assert sum("input tap 7 8" in line for line in lines) == 1
    assert lines.index("input tap 1 2; sleep 0.35") > lines.index("front")
    assert "grep -qF camera.app" in lines[2]
    assert any("keyevent 25" in line for line in lines)
    assert "  sleep 0.7" in lines


def test_answers_of_the_phone() -> None:
    found, why = burst.shots("shot 0 10 11 IMG 1.jpg\nnoise\nshot 1 12 13 b.jpg\nclosed\n")
    assert found == [burst.Shot("0", "IMG 1.jpg", 10, 11), burst.Shot("1", "b.jpg", 12, 13)]
    assert "open the camera app" in why
    assert burst.shots("none 0\n") == ([], "the phone took no photo")


def test_shadows_beside_the_sheet_do_not_spoil_a_photo() -> None:
    first, other = seen(seen=2000.0), seen(seen=2000.0)
    other["tiny"][:8] = 0.3  # a tree
    assert session.changed(other, first) == 0
    other["tiny"][15:25, 15:25] = 0.3  # someone in front of the middle sheet
    assert session.changed(other, first) > session.MOVED


class Quick:
    """A phone that takes the photos of a script, and skips the processing if they come too fast."""

    def __init__(self) -> None:
        self.files: dict[str, tuple[bytes, int]] = {f"{CAMERA}/mine.jpg": (b"holiday", 5)}
        self.now, self.pauses = 1000, []

    def __call__(self, *words: str, seconds: float = 0) -> str:
        match words:
            case ("adb", "shell", "wm", "size"):
                return "Physical size: 1440x3168\n"
            case ("adb", "get-serialno"):
                return "PHONE\n"
            case ("adb", "pull", "-a", *paths, target):
                for path in paths:
                    (Path(target) / Path(path).name).write_bytes(self.files[path][0])
                return ""
            case ("adb", "shell", command):
                return self.shell(command)
            case _:
                raise AssertionError(f"not allowed: {words}")

    def shell(self, command: str) -> str:
        if command.startswith("cd "):
            return self.shoot(command.splitlines())
        match shlex.split(command):
            case ["find", *_]:
                return "".join(f"{len(data)} {time} {path}\n" for path, (data, time) in self.files.items())
            case ["date", _]:
                return f"{self.now} +0100\n"
            case ["sha256sum", *paths]:
                return "".join(f"{hashlib.sha256(self.files[path][0]).hexdigest()}  {path}\n" for path in paths)
            case ["rm", path]:
                del self.files[path]
                return ""
            case _:
                raise AssertionError(f"not allowed: {command}")

    def shoot(self, lines: list[str]) -> str:
        pause = next(float(line.split()[1]) for line in lines if line.startswith("  sleep "))
        self.pauses.append(pause)
        answer = ""
        for count, name in enumerate(line.split()[1] for line in lines if line.startswith("shot ")):
            self.now += 2
            hurried = pause < 1 and count == 1
            self.files[f"{CAMERA}/{self.now}.jpg"] = (
                b"x" * (10 if hurried else 100) + str(self.now).encode(),
                self.now,
            )
            answer += f"shot {name} {self.now - 1} {self.now + 1} {self.now}.jpg\n"
        return answer


def test_skipped_processing_is_noticed_and_taken_again_more_slowly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(session.time, "sleep", lambda _: None)
    monkeypatch.setattr(session, "ProcessPoolExecutor", ThreadPoolExecutor)
    monkeypatch.setattr(session, "look", lambda file: seen(seen=43.27 * 2210 / float(file.parent.name)))
    monkeypatch.setattr(session.settings, "problem", lambda *_: "")
    monkeypatch.setattr(session.teardown, "taken_at", lambda path, zone: None)
    device = session.Device(
        name="Phone",
        folder="phone",
        series="jpeg",
        how="phone",
        steps=[session.Step(225), session.Step(35)],
        app="camera.app",
        screen=[832, 0, 2752, 1440],
    )
    plan = session.Plan(folder=tmp_path / "test", cameras=[device])
    adb, said = Quick(), []
    phone = session.Phone(device, plan.folder, adb)
    session.photograph_all(plan, device, phone, said.append)
    assert adb.pauses == [0.7, 1.5]
    for zoom in ("225", "35"):
        assert len(list((plan.folder / "phone/jpeg/round-1" / zoom).glob("*.jpg"))) == 5
    assert any("only its quick version" in line for line in said)
    assert any("going slower" in line for line in said)
    phone.finish(said.append)
    assert set(adb.files) == {f"{CAMERA}/mine.jpg"}
    assert "removed 11 files" in said[-1]
