from pathlib import Path

import numpy as np
import pillow_heif
import pytest
from PIL import Image

from realdetail import photos, settings
from realdetail.raw import Unreadable
from realdetail.shapes import Floats
from tests.made_up import near


def heif(path: Path, light: Floats, curve: int = 13) -> Path:
    height, width, _ = light.shape
    image = pillow_heif.from_bytes("RGB;16", (width, height), np.uint16(light * 65535).tobytes())
    image.save(path, quality=-1, chroma=444, bit_depth=10, transfer_characteristics=curve)
    return path


def test_ten_bits_are_kept(tmp_path: Path) -> None:
    ramp = np.linspace(0.2, 0.3, 512)[None, :, None].repeat(64, 0).repeat(3, 2)
    file = heif(tmp_path / "a.heif", ramp)
    assert settings.depth(file) == (10, False)
    colours = photos.finished(file).colours
    assert colours is not None
    assert len(np.unique(colours[32, :, 1])) > 60  # 8 bits have only 26 steps there.
    near("light", float(colours[32, 256, 1]), ((0.25 + 0.055) / 1.055) ** 2.4, 0.003)
    assert settings.problem([file], ["heif"], 10) == ""
    assert "10 bits instead of 12" in settings.problem([file], ["heif"], 12)


def test_hdr_photos_are_refused(tmp_path: Path) -> None:
    file = heif(tmp_path / "a.heif", np.full((64, 64, 3), 0.5), curve=18)
    assert "HDR" in settings.problem([file], [], 0)
    with pytest.raises(Unreadable, match="HDR"):
        photos.finished(file)


def test_flash_is_noticed(tmp_path: Path) -> None:
    image = Image.new("RGB", (8, 8))
    about = image.getexif()
    about.get_ifd(34665)[37385] = 9
    image.save(tmp_path / "a.jpg", exif=about)
    assert "flash" in settings.problem([tmp_path / "a.jpg"], ["jpeg"], 0)


@pytest.mark.parametrize(
    ("kinds", "bits", "part"),
    [([], 0, "not checked"), (["jpeg"], 0, "RAW"), (["jpeg"], 0, "HEIF instead"), (["raw", "heif"], 8, "10-bit")],
)
def test_better_formats_are_suggested(kinds: list[str], bits: int, part: str) -> None:
    assert part in settings.advice(kinds, bits)
    assert settings.advice(["raw", "heif"], 10) == ""
