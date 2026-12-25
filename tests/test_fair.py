import json
from pathlib import Path
from typing import cast

import numpy as np
import pytest
from PIL import Image

from realdetail import cameras, site
from realdetail.fair import Placement, best, error
from realdetail.shapes import Report, Row
from tests.made_up import Camera, near


def test_angle_and_distance_make_the_error() -> None:
    near("straight", error(Placement("", angle=0.0, away=0.0)), 0, 0)
    near("angled", error(Placement("", angle=6.0, away=0.04)), 2, 1e-9)
    near("too near", error(Placement("", angle=0.3, away=0.16)), 2, 1e-9)
    near("unknown angle", error(Placement("")), 1, 0)


def test_only_the_best_placed_count() -> None:
    assert best([0.1, 0.3, 2.0]) == [0, 1]
    assert best([2.0]) == [0]
    assert best([2.0, 2.1, 4.0]) == [0, 1]


@pytest.fixture(scope="module")
def report(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, list[Row]]:
    """Sharp photos from a bad place, and softer ones from a good place."""
    folder = tmp_path_factory.mktemp("test")
    places = {}
    camera = Camera((1200, 1600))
    sharp, soft = (0.45 * camera.photo((0.0, 0.0, 2210.0), 35, blur) for blur in (0.5, 1.4))
    for name, light, group, angle in (
        ("phone/jpeg/1.jpg", sharp, "50-150 lux", 5.0),
        ("phone/jpeg/2.jpg", soft, "50-150 lux", 0.2),
        ("phone/jpeg/3.jpg", soft, "50-150 lux", 0.4),
        ("phone/jpeg-other/1.jpg", sharp, "50-150 lux", 5.0),
        ("only-bad/jpeg/1.jpg", sharp, "50-150 lux", 5.0),
        ("phone/jpeg/4.jpg", sharp, "5-10 lux", 0.0),
    ):
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        about = Image.Exif()
        about.get_ifd(34665).update({41989: 35, 33437: 2.0})
        picture = Image.fromarray(np.uint8(np.clip(light, 0, 1) ** (1 / 2.2) * 255)).convert("RGB")
        picture.save(path, quality=95, exif=about)
        places[name] = Placement(group, 100.0, angle, 0.0)
    # Its setup is unknown, because something else was taken for the middle sheet.
    (folder / "phone" / "jpeg" / "5.jpg").write_bytes((folder / "phone" / "jpeg" / "1.jpg").read_bytes())
    (folder / "names.json").write_text(json.dumps({"only-bad": {"name": "Merged", "merged": 16}}))
    text = cameras.report(folder, 2210, places)
    assert "5.jpg: the middle sheet is not all in view" in text
    assert text.index("comparison: 50-150 lux") < text.index("comparison: 5-10 lux")
    found = site.DATA.search((folder / "report.html").read_text())
    assert found is not None
    return folder, cast("Report", json.loads(found[1]))["rows"]


def one(rows: list[Row], camera: str, series: str, light: str) -> Row:
    (found,) = [r for r in rows if (r["camera"], r["series"], r["light"]) == (camera, series, light)]
    return found


def test_a_straight_photo_beats_a_sharper_one_from_the_side(report: tuple[Path, list[Row]]) -> None:
    rows = report[1]
    row, other = one(rows, "phone", "jpeg", "50-150 lux"), one(rows, "phone", "jpeg-other", "50-150 lux")
    assert (row["photos"], row["left"], row["aside"]) == (2, 1, False)
    assert (other["values"]["real"] or 0) > (row["values"]["real"] or 0) > 0
    assert other["aside"]


def test_a_bad_photo_counts_if_it_is_the_only_one(report: tuple[Path, list[Row]]) -> None:
    row = one(report[1], "only-bad", "jpeg", "50-150 lux")
    assert not row["aside"]
    assert row["off"] > 1


def test_other_light_has_rows_of_its_own(report: tuple[Path, list[Row]]) -> None:
    row = one(report[1], "phone", "jpeg", "5-10 lux")
    assert (row["photos"], row["aside"]) == (1, False)


def test_the_site_keeps_what_the_page_needs(
    report: tuple[Path, list[Row]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(site.detail, "write_all", lambda folder: folder.mkdir())
    site.build(report[0], tmp_path / "site")
    data = json.loads(site.DATA.findall((tmp_path / "site" / "index.html").read_text())[0])
    assert {row["light"] for row in data["rows"]} == {"50-150 lux", "5-10 lux"}
    assert all({"angle", "off", "aside"} <= row.keys() and "place" not in row for row in data["rows"])


def test_a_merged_photo_is_marked_and_not_doubted_for_being_alone(report: tuple[Path, list[Row]]) -> None:
    folder, rows = report
    row = one(rows, "only-bad", "jpeg", "50-150 lux")
    assert row["photos"] == 1
    row = Row(**{**row, "scale": 2 * cameras.SMALL})
    assert (cameras.doubtful(row), cameras.doubtful(row, merged=True)) == (True, False)
    found = site.DATA.search((folder / "report.html").read_text())
    assert found is not None
    lines = {line["id"]: line["merged"] for line in json.loads(found[1])["cameras"]}
    assert lines == {"only-bad": 16, "phone": 0}
    assert site.build(folder, folder.parent / "site")
    assert '"merged": 16' in (folder.parent / "site" / "index.html").read_text()


def test_huge_photos_are_noticed_so_that_they_are_measured_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    Image.new("L", (100, 100)).save(tmp_path / "a.jpg")
    (tmp_path / "b.dng").write_bytes(bytes(30_000))
    (tmp_path / "broken.jpg").write_bytes(b"no photo")
    monkeypatch.setattr(cameras, "HUGE", 9_000)
    assert [cameras.huge(tmp_path / name) for name in ("a.jpg", "b.dng", "broken.jpg")] == [True, True, False]
    monkeypatch.setattr(cameras, "HUGE", 11_000)
    assert not any(cameras.huge(tmp_path / name) for name in ("a.jpg", "b.dng"))


def size_of(path: Path) -> tuple[int, int]:
    with Image.open(path) as image:
        return image.size


def test_photos_as_large_as_a_merged_one_can_be_read_in_every_process(tmp_path: Path) -> None:
    path = tmp_path / "large.png"
    Image.new("1", (19112, 12736)).save(path)
    assert cameras.huge(path)
    with cameras.pool(1) as several:
        assert several.submit(size_of, path).result() == (19112, 12736)
