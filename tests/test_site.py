import json
import re
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from realdetail import cameras, chart, site
from tests.made_up import Camera

COLOUR = re.compile(r"--c(\d+):light-dark\((#\w+),(#\w+)\)")


@pytest.mark.parametrize("limit", [site.SEEN, site.SEEN_BOARD])
def test_pictures_are_cut_to_the_chart(limit: tuple[float, float]) -> None:
    # A photo of 3 x 2 m of wall with something red at its left border.
    image = Image.new("RGB", (1500, 1000), "white")
    image.paste("red", (0, 0, 100, 1000))
    seen, place = site.cut(image, [-1500, -1000, 3000, 2000], limit)
    assert (np.asarray(seen) == 255).all()
    assert place == [-limit[0], -limit[1], 2 * limit[0], 2 * limit[1]]


@pytest.mark.parametrize(
    "text",
    [
        "IMG_20261223_1",
        "DSC08945",
        "P1110011",
        "/Users/someone",
        "a@b.org",
        "host.name.ts.net",
        '<img src="https://a.org/b">',
    ],
)
def test_private_text_stops_the_site(tmp_path: Path, text: str) -> None:
    (tmp_path / "index.html").write_text(f"<p>{text}</p>")
    with pytest.raises(site.Unsafe):
        site.check(tmp_path)


def test_every_colour_of_the_page_is_used_before_one_repeats() -> None:
    page = Path(site.__file__).with_name("page.html").read_text()
    colours = [(int(number), pair) for number, *pair in COLOUR.findall(page)]
    assert [number for number, _ in colours] == list(range(len(colours)))
    assert f"cams.filter(o=>!o.merged).length%{len(colours)}}}" in page
    for theme in (0, 1):
        assert len({pair[theme] for _, pair in colours}) == len(colours)


def test_foreign_folders_are_not_cleared(tmp_path: Path) -> None:
    (tmp_path / "report.html").write_text('const D={"rows": []};\n')
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "mine.txt").write_text("keep")
    with pytest.raises(site.Unsafe):
        site.build(tmp_path, tmp_path / "other")
    assert (tmp_path / "other" / "mine.txt").read_text() == "keep"


def test_site_holds_no_private_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(site.detail, "write_all", lambda folder: folder.mkdir())
    camera = Camera((1200, 1600))
    light = 0.45 * camera.photo((0.0, 0.0, 2210.0), 50, 0.8)
    folder = tmp_path / "photos" / "made-up" / "jpeg"
    folder.mkdir(parents=True)
    about = Image.Exif()
    about[271] = "Secret maker"
    about.get_ifd(34665)[36867] = "2026:12:23 15:32:19"
    picture = Image.fromarray(np.uint8(np.clip(light, 0, 1) ** (1 / 2.2) * 255)).convert("RGB")
    picture.save(folder / "IMG_20261223_153219.jpg", quality=95, exif=about)
    (folder / "IMG_20261223_153220.jpg").write_text("no photo")
    cameras.report(tmp_path / "photos", 2210)
    sizes = site.build(tmp_path / "photos", tmp_path / "site")
    page = (tmp_path / "site" / "index.html").read_text()
    data = json.loads(site.DATA.findall(page)[0])
    assert data["problems"] == ["1 photos"]
    assert "20261223" not in page
    assert "fonts.googleapis" not in page
    assert (tmp_path / "site" / "font" / "archivo.woff2").exists()
    assert len([name for name in sizes if name.endswith(".webp")]) >= 3
    assert all((tmp_path / "site" / row["view"]["whole"]).exists() for row in data["rows"])
    with Image.open(tmp_path / "site" / data["drawing"]["src"]) as drawn:
        assert np.array_equal(np.asarray(drawn.convert("L")), chart.sheet())
    # Building it again replaces the site.
    assert site.build(tmp_path / "photos", tmp_path / "site") == sizes
    assert "canonical" not in (tmp_path / "site" / "_headers").read_text()
    site.build(tmp_path / "photos", tmp_path / "site", "https://photos.example.org")
    headers = (tmp_path / "site" / "_headers").read_text()
    assert headers == site.HEADERS + '/\n  Link: <https://photos.example.org/>; rel="canonical"\n'


@pytest.mark.parametrize("address", ["example.org", "http://example.org", "https://a.org/\n  X: y", "https://a.org/b"])
def test_only_a_plain_address_can_be_the_main_one(tmp_path: Path, address: str) -> None:
    with pytest.raises(site.Unsafe, match="not an address"):
        site.build(tmp_path, tmp_path / "site", address)
