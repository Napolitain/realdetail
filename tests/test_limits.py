from pathlib import Path

import pytest
from PIL import Image

from realdetail import limits
from tests.made_up import near


def test_contrast_of_a_perfect_lens() -> None:
    # Known values: all at the start, 39% half way, nothing at the end or after it.
    near("start", limits.contrast(0), 1, 1e-9)
    near("half way", limits.contrast(0.5), 0.391, 0.001)
    near("end", limits.contrast(1), 0, 1e-9)
    near("after it", limits.contrast(1.5), 0, 1e-9)
    near("half of the contrast is left", limits.finest(0.5), 0.404, 0.001)


def test_limit_of_a_full_frame_lens() -> None:
    # On 24 mm of sensor at f/8, nothing is left at 1 / (0.00055 x 8) = 227 line pairs per mm.
    found = limits.perfect_lens(50, 8, 50, 6000, 4000)
    assert found is not None
    near("f/8 on full frame", found, limits.finest() * 2 * 24 / (0.00055 * 8), 10)


def test_a_smaller_aperture_or_digital_zoom_lowers_it() -> None:
    whole = limits.perfect_lens(10, 2, 35, 4000, 3000)
    small, zoomed = limits.perfect_lens(10, 4, 35, 4000, 3000), limits.perfect_lens(10, 2, 70, 4000, 3000)
    assert whole is not None
    assert small == pytest.approx(whole / 2)
    assert zoomed == pytest.approx(whole / 2)


@pytest.mark.parametrize("missing", [(0, 2, 35), (10, 0, 35), (10, 2, 0)])
def test_unknown_lenses_have_no_limit(missing: tuple[float, float, float]) -> None:
    assert limits.perfect_lens(*missing, 4000, 3000) is None


def test_the_true_focal_length_comes_from_the_file(tmp_path: Path) -> None:
    about = Image.Exif()
    about.get_ifd(34665)[37386] = 16.2
    Image.new("RGB", (8, 8)).save(tmp_path / "a.jpg", exif=about)
    Image.new("RGB", (8, 8)).save(tmp_path / "b.jpg")
    (tmp_path / "c.jpg").write_text("no photo")
    near("written", limits.true_focal(tmp_path / "a.jpg"), 16.2, 0.01)
    assert limits.true_focal(tmp_path / "b.jpg") == limits.true_focal(tmp_path / "c.jpg") == 0
