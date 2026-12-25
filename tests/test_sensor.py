"""How many pixels of the sensor a photo really used."""

from pathlib import Path
from typing import cast

import pytest
from PIL import Image

from realdetail.cameras import Camera, Key, Sensor, sensors, used
from realdetail.limits import sensor_rows
from realdetail.shapes import Item


def photo(folder: Path, name: str, focal: float, lines: int, tall: float) -> Item:
    about = Image.Exif()
    about.get_ifd(34665)[37386] = focal
    Image.new("RGB", (8, 8)).save(folder / name, exif=about)
    some = {"camera": "phone", "path": folder / name, "lines": lines, "tall": tall, "lenses": [27, 85]}
    # Only what counts here.
    return cast("Item", some | {"megapixels": (lines / 2) ** 2 * 4 / 3 / 1e6})


def test_digital_zoom_uses_fewer_pixels_than_the_file_has(tmp_path: Path) -> None:
    groups = {
        Key("phone", "RAW", 12, 27, "", ""): [photo(tmp_path, "a.jpg", 4.4, 6000, 2000)],
        Key("phone", "finished", 12, 28, "", ""): [photo(tmp_path, "b.jpg", 4.4, 5000, 2000)],
        Key("phone", "finished", 12, 54, "", ""): [photo(tmp_path, "c.jpg", 4.4, 6000, 1000)],
        Key("phone", "finished", 12, 85, "", ""): [photo(tmp_path, "d.jpg", 0, 6000, 600)],
    }
    found = sensors(groups, {})
    # The lens that its file does not name is left out, and the largest file counts.
    assert found == {("phone", 4.4): Sensor(3000, 2000)}
    assert used(found["phone", 4.4], 1000) == 1500
    assert used(None, 1000) is None


def test_the_stated_sensor_counts_if_files_hold_less(tmp_path: Path) -> None:
    groups = {Key("phone", "RAW", 12, 85, "", ""): [photo(tmp_path, "a.jpg", 20, 6000, 600)]}
    found = sensors(groups, {"phone": Camera(megapixels={"85": 48, "27": 200})})
    assert found["phone", 20.0].rows == pytest.approx(6000)


def test_four_times_the_pixels_are_twice_the_rows() -> None:
    assert sensor_rows(6000, 12, None) == 3000
    assert sensor_rows(6000, 12, 48) == pytest.approx(6000)
