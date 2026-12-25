import hashlib
import shlex
import subprocess
import time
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
        "camera.app", [], [burst.Series("0", [[1, 2]], (7, 8), 3), burst.Series("1", [], (7, 9), 1)]
    ).splitlines()
    assert [line for line in lines if line.startswith("shot ")] == ["shot 0"] * 3 + ["shot 1"]
    assert sum("input tap 7 8" in line for line in lines) == 1
    assert lines.index("input tap 1 2; sleep 0.35") > lines.index("front")
    assert "grep -qF camera.app" in lines[2]
    assert any("keyevent 25" in line for line in lines)
    assert "  sleep 1.5" in lines
    assert not any(line.startswith("  saved ") for line in lines)


def run(folder: Path, camera: str, careful: bool) -> tuple[str, float]:
    """Runs the script of the phone here, with a made-up camera app, and says how long it took."""
    tools = folder / "tools"
    tools.mkdir()
    for name, text in (
        ("dumpsys", "echo mCurrentFocus camera.app"),
        ("input", f"[ $1 = keyevent ] || exit 0; {camera}"),
    ):
        (tools / name).write_text(f"#!/bin/sh\n{text}\n")
        (tools / name).chmod(0o755)
    photos = folder / "photos"
    photos.mkdir()
    (photos / "old.jpg").write_text("old")
    lines = burst.script("camera.app", [], [burst.Series("0", [], (1, 1), 1)], careful)
    began = time.monotonic()
    answer = subprocess.run(
        ["/bin/sh", "-c", lines.replace(burst.FOLDER, shlex.quote(str(photos)))],
        env={"PATH": f"{tools}:/bin:/usr/bin"},
        capture_output=True,
        text=True,
        check=True,
    )
    assert not answer.stderr
    return answer.stdout, time.monotonic() - began - burst.SETTLE - burst.FOCUS


# The output goes nowhere, so that the script does not wait for the camera itself.
SLOW = "touch -t 203001010000 new.jpg; (sleep 2.3; echo processed > new.jpg) > /dev/null 2>&1 &"


def test_a_careful_script_waits_until_the_photo_is_replaced(tmp_path: Path) -> None:
    answer, seconds = run(tmp_path, SLOW, careful=True)
    assert burst.shots(answer)[0][0].file == "new.jpg"
    assert (tmp_path / "photos" / "new.jpg").read_text() == "processed\n"
    assert 2.7 <= seconds < 3.9


def test_a_careful_script_does_not_wait_forever(tmp_path: Path) -> None:
    assert burst.SAVED <= run(tmp_path, "touch -t 203001010000 new.jpg", careful=True)[1] < burst.SAVED + 2


def test_the_usual_script_does_not_wait_for_the_photo(tmp_path: Path) -> None:
    assert burst.PAUSE <= run(tmp_path, SLOW, careful=False)[1] < 2.3


def test_a_run_stays_within_three_minutes() -> None:
    many = [burst.Series("0", [[1, 1]] * 4, (1, 1), 5)] * 10
    waiting = burst.longest(many)
    assert burst.PAUSE < waiting < burst.SAVED
    zooming = 10 * (4 * burst.ZOOM + burst.SETTLE + burst.FOCUS)
    assert zooming + 50 * (waiting + burst.ONCE) <= burst.LIMIT + 50 * 0.05
    assert burst.longest(many[:1]) == burst.SAVED
    assert burst.longest(many * 5) == burst.PAUSE


def test_answers_of_the_phone() -> None:
    found, why = burst.shots("shot 0 10 11 IMG 1.jpg\nnoise\nshot 1 12 13 b.jpg\nclosed\n")
    assert found == [burst.Shot("0", "IMG 1.jpg", 10, 11), burst.Shot("1", "b.jpg", 12, 13)]
    assert "open the camera app" in why
    assert burst.shots("none 0\n") == ([], "the phone took no photo")


def test_focus_follows_a_screen_that_turns(tmp_path: Path) -> None:
    device = session.Device("Phone", "phone", "phone", [session.Step(225)], screen=[832, 0, 2752, 1440])
    phone = session.Phone(device, tmp_path, Quick())
    assert phone.spot(225) == (720, 1375)
    device.turns = True
    assert phone.spot(225) == (1792, 720)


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
        self.now = 1000
        self.careful: list[bool] = []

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
        careful = any(line.startswith("  saved ") for line in lines)
        self.careful.append(careful)
        answer = ""
        for count, name in enumerate(line.split()[1] for line in lines if line.startswith("shot ")):
            self.now += 2
            hurried = not careful and count == 1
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
    assert adb.careful == [False, True]
    for zoom in ("225", "35"):
        assert len(list((plan.folder / "phone/jpeg/round-1" / zoom).glob("*.jpg"))) == 5
    assert any("only its quick version" in line for line in said)
    assert any("waiting for each to be saved" in line for line in said)
    phone.finish(said.append)
    assert set(adb.files) == {f"{CAMERA}/mine.jpg"}
    assert "removed 11 files" in said[-1]
