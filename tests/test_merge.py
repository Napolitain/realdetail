"""Merging a made-up Pixel Shift burst, whose scene is known at every place."""

from pathlib import Path

import numpy as np
import pytest

from realdetail import merge
from realdetail.outside import Problem
from realdetail.raw import exif, lens, load
from realdetail.shapes import Floats

BLACK = 512
COLOURS = (0.5, 1.0, 0.7)
SIZE = (300, 360)
EXPOSURE: dict[int, object] = {33434: 0.004, 33437: 5.6, 34855: 100, 37386: 35.0, 41989: 35, 42036: "Made-up 35 mm"}


def scene(down: Floats, right: Floats) -> Floats:
    """Light at any place, in pixels of one photo. As behind a lens, fine waves are weaker than coarse ones, and
    the finest are too fine for the sensor alone."""
    random = np.random.default_rng(4)
    light = np.full(np.broadcast_shapes(down.shape, right.shape), 3000.0)
    for fine in np.linspace(0.02, 0.7, 40):
        turn, start = random.uniform(0, 2 * np.pi, 2)
        light = light + 200 / (1 + (fine / 0.15) ** 2) * np.cos(
            2 * np.pi * fine * (down * np.sin(turn) + right * np.cos(turn)) + start
        )
    return light


def burst(away: Floats) -> merge.Burst:
    rows, columns = np.mgrid[0 : SIZE[0], 0 : SIZE[1]].astype(float)
    colour = np.array(COLOURS)[(rows % 2 + columns % 2).astype(int)]
    frames = [
        np.rint(BLACK + colour * scene(rows + down, columns + right)).astype(np.uint16)
        for down, right in merge.IDEAL + away
    ]
    return merge.Burst(frames, BLACK, 16383, np.ones(3), np.eye(3), ("Maker", "Model"), dict(EXPOSURE))


def errors(photo: merge.Levels) -> float:
    """How far a merged photo is from the scene, in levels of the RAW files."""
    rows, columns = (np.arange(side) + merge.BORDER for side in photo.shape[:2])
    true = scene(rows[:, None] / 2, columns[None, :] / 2)[..., None] * np.array(COLOURS)
    return float(np.sqrt(np.mean((photo / merge.LEVELS - true) ** 2)))


def test_a_steady_burst_gives_the_scene_itself() -> None:
    steady = burst(np.zeros((16, 2)))
    away, gains = merge.drift(steady)
    assert np.abs(away).max() < 0.05
    assert np.abs(gains - 1).max() < 0.003
    photo = merge.merged(steady, away, gains)
    assert photo.shape == (2 * SIZE[0] - 16, 2 * SIZE[1] - 16, 3)
    assert errors(photo) < 3  # of 3000 levels
    assert errors(merge.merged(steady, away, np.ones(16))) < 0.5
    assert photo.mean() == pytest.approx(merge.LEVELS * 3000 * np.mean(COLOURS), rel=0.002)


def test_a_camera_that_sinks_is_noticed_and_corrected() -> None:
    sinking = np.stack([np.linspace(-0.4, 0.4, 16), np.zeros(16)], 1)
    moved = burst(sinking)
    away, _ = merge.drift(moved)
    assert np.abs(away - sinking).max() < 0.08
    ignored = merge.merged(moved, np.zeros((16, 2)), np.ones(16))
    assert errors(merge.merged(moved, away, np.ones(16))) < 0.8 * errors(ignored)


def test_photos_that_do_not_belong_together_are_refused() -> None:
    other = burst(np.zeros((16, 2)))
    random = np.random.default_rng(1)
    other.frames = [random.integers(600, 6000, SIZE).astype(np.uint16) for _ in range(16)]
    other.frames[3][:] = BLACK
    with pytest.raises(Problem, match="do not fit together"):
        merge.drift(other)


def test_both_files_say_how_the_photo_was_taken_and_nothing_else(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steady = burst(np.zeros((16, 2)))
    monkeypatch.setattr(merge, "read", lambda _: steady)
    said = merge.run(tmp_path, tmp_path / "new" / "35mm-f5.6")
    assert "as good as nothing" in said
    raw, shown = (tmp_path / "new" / f"35mm-f5.6{end}" for end in (".dng", ".jpg"))
    photo = load(raw)
    true = scene(np.array(merge.BORDER / 2), np.array(merge.BORDER / 2)) * COLOURS[0] / (16383 - BLACK)
    assert photo[0, 0] == pytest.approx(true, rel=0.01)
    assert set(exif(raw)) & {42033, 34853, 50735, 315} == set()  # serial numbers, place and person
    for path in (raw, shown):
        focal, glass, _, shot = lens(path)
        assert (focal, glass) == (35, "Made-up 35 mm")
        assert shot == {"seconds": pytest.approx(0.004), "aperture": 5.6, "iso": 100}
    with pytest.raises(Problem, match="already there"):
        merge.run(tmp_path, tmp_path / "new" / "35mm-f5.6")


def test_a_folder_must_hold_one_whole_burst(tmp_path: Path) -> None:
    (tmp_path / "one.ARW").touch()
    with pytest.raises(Problem, match="1 ARW files"):
        merge.read(tmp_path)
