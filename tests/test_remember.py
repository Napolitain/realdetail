"""An old value that looks new is the worst that a memory can give, so most tests here are about that."""

import random
from pathlib import Path

import pytest

from realdetail import cameras, compare, photos, raw, remember, stance

CALLS: list[str] = []


def job(*paths: Path) -> list[str]:
    CALLS.append(paths[0].name)
    return [path.read_text() for path in paths]


@pytest.fixture(autouse=True)
def start(monkeypatch: pytest.MonkeyPatch) -> None:
    CALLS.clear()
    monkeypatch.setattr(remember, "AGAIN", 0)


def photo(folder: Path, text: str = "one") -> Path:
    file = folder / "a.jpg"
    file.write_text(text)
    return file


def test_an_unchanged_photo_is_measured_once(tmp_path: Path) -> None:
    file = photo(tmp_path)
    assert remember.known("job", job, file) == ["one"]
    file.touch()  # Another date alone changes nothing.
    assert remember.known("job", job, file) == ["one"]
    assert len(CALLS) == 1


def test_another_photo_of_the_same_size_and_date_is_noticed(tmp_path: Path) -> None:
    import os

    file = photo(tmp_path)
    before = file.stat()
    remember.known("job", job, file)
    file.write_text("two")
    os.utime(file, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert remember.known("job", job, file) == ["two"]


def test_other_code_or_libraries_are_noticed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    file = photo(tmp_path)
    remember.known("job", job, file)
    now = remember.program.__wrapped__("realdetail.photos")
    monkeypatch.setattr(remember.metadata, "version", lambda name: "999")
    assert remember.program.__wrapped__("realdetail.photos") != now
    monkeypatch.setattr(remember, "program", lambda module: "other code")
    remember.known("job", job, file)
    assert len(CALLS) == 2


def test_every_imported_file_counts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(remember, "HERE", tmp_path)
    for name, text in {
        "__init__": "",
        "first": "from realdetail import second\nimport numpy as np",
        "second": "def later():\n    from realdetail.third import value\n    import scipy.ndimage",
        "third": "import realdetail.fourth\nvalue = 1",
        "fourth": "from .fifth import value",
        "fifth": "import json",
        "other": "from realdetail import first",
    }.items():
        (tmp_path / f"{name}.py").write_text(text)
    files, libraries = remember.used(tmp_path / "first.py")
    assert {file.stem for file in files} == {"__init__", "first", "second", "third", "fourth", "fifth"}
    assert libraries == ["numpy", "scipy"]


def test_what_measures_counts_and_what_reports_does_not() -> None:
    def names(module: str) -> set[str]:
        return {file.stem for file in remember.used(Path(module))[0]}

    measuring, setup = names(photos.__file__), names(stance.__file__)
    assert {"photos", "chart", "sharpness", "quality", "faults", "raw", "page", "shapes"} <= measuring
    assert measuring | {"stance", "sheet", "settings"} <= setup
    # These change often, and would mean measuring everything again.
    assert not setup & {Path(module.__file__).stem for module in (cameras, compare, remember)}
    assert {"site", "calibrate", "profiles", "conditions", "main"}.isdisjoint(setup)
    assert cameras.lens is raw.lens


def test_a_wrong_memory_stops_everything(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    file = photo(tmp_path)
    remember.known("job", job, file)
    monkeypatch.setattr(remember, "AGAIN", 1)
    assert remember.known("job", job, file) == ["one"]
    assert len(CALLS) == 2

    def drifted(*paths: Path) -> list[str]:
        return ["other"]

    with pytest.raises(remember.Outdated, match="Do not trust"):
        remember.known("job", drifted, file)


def test_only_some_are_measured_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    file = photo(tmp_path)
    remember.known("job", job, file)
    monkeypatch.setattr(remember, "AGAIN", 0.01)
    monkeypatch.setattr(random, "random", lambda: 0.5)
    remember.known("job", job, file)
    assert len(CALLS) == 1
    monkeypatch.setattr(random, "random", lambda: 0.005)
    remember.known("job", job, file)
    assert len(CALLS) == 2
