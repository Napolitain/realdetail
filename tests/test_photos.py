import tempfile
from pathlib import Path
from typing import cast

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image
from scipy import ndimage

from realdetail import cameras, chart, faults, ink, photos, quality, raw, sharpness
from realdetail.shapes import Floats, Found, Item, Point, Unmeasured, Values
from tests.made_up import Camera, measured, middle_of, near, value


def test_real_detail_from_far_away() -> None:
    """Real detail of an ultra-wide photo agrees with a longer one that is equally blurred and noisy."""

    camera = Camera()
    found: dict[int, Values] = {}
    with tempfile.TemporaryDirectory() as home:
        for focal in (13, 35):
            light = 0.45 * camera.photo((0.0, 0.0, 2210.0), focal, 1.0)
            light = np.clip(light + camera.random.normal(0, 0.02, light.shape), 0, 1)
            values = np.where(light <= 0.0031308, light * 12.92, 1.055 * light ** (1 / 2.4) - 0.055)
            path = Path(home) / f"{focal}.png"
            Image.fromarray(np.uint8(np.round(values * 255))).convert("RGB").save(path)
            found[focal] = measured(path)["values"]
    true = found[35]["real"]
    assert true is not None
    near("real detail from far away", found[13].get("real"), true, 0.08 * true)
    near("no edge sharpness from far away", int("centre" in found[13]), 0, 0)


def test_whole_report() -> None:
    """A folder with a finished photo and a broken one gives values, and says what failed."""

    camera, blur = Camera(), 1.0
    light = 0.45 * camera.photo((0.0, 0.0, 2210.0), 35, blur)
    light = np.clip(light + camera.random.normal(0, 0.003, light.shape), 0, 1)
    values = np.where(light <= 0.0031308, light * 12.92, 1.055 * light ** (1 / 2.4) - 0.055)
    with tempfile.TemporaryDirectory() as home:
        folder = Path(home) / "made-up" / "jpeg"
        folder.mkdir(parents=True)
        picture = Image.fromarray(np.uint8(np.round(values * 255))).convert("RGB")
        about = Image.Exif()
        about.get_ifd(34665)[41989] = 33
        picture.save(folder / "chart.jpg", quality=97, subsampling=0, exif=about)
        (folder / "broken.jpg").write_text("no photo")
        text = cameras.report(Path(home), 2210)
        page = (Path(home) / "report.html").read_text()
        again = cameras.report(Path(home), 2210)
        kept = len(list((folder / ".measured").glob("measure-*")))
        whole_photo = measured(folder / "chart.jpg")
        corners = whole_photo.get("corners", [])
        # A camera that changes lenses gets one line for every lens.
        about.get_ifd(34665).update({42036: "Made up 24-70mm", 42034: (24.0, 70.0, 2.8, 2.8)})
        about.get_ifd(34665).update({33434: 0.01, 33437: 2.8, 34855: 200})
        picture.save(folder / "zoom.jpg", quality=97, subsampling=0, exif=about)
        shot = cameras.lens(folder / "zoom.jpg")[3]
        (Path(home) / "names.json").write_text('{"made-up": {"name": "Made up", "changes lenses": true}}')
        lenses = cameras.report(Path(home), 2210)
        (Path(home) / "light.json").write_text('{"": 80, "made-up/jpeg": 20000}')
        cameras.report(Path(home), 2210)
        lit = (Path(home) / "report.html").read_text()
    lamps = {"": 80, "one/jpeg": 500}
    frequencies = np.linspace(0.01, 0.6, 2000)
    contrast = np.exp(-2 * (np.pi * blur * frequencies) ** 2) * np.sinc(frequencies)
    true = float(frequencies[np.argmax(contrast < 0.5)]) * 2 * light.shape[0]
    whole: dict[str, Point] = {
        "top left": (300, 300),
        "top right": (1300, 300),
        "bottom left": (300, 900),
        "bottom right": (1300, 900),
    }
    cut = whole | {"top right": (1550, 300), "bottom right": (1550, 900)}
    near("all sheets in the photo", int(photos.complete(light, Found(whole | {"centre": (800, 600)}))), 1, 0)
    near("cut off sheets are noticed", int(photos.complete(light, Found(cut | {"centre": (925, 600)}))), 0, 0)
    near("edges in a finished photo", value(whole_photo, "centre"), true, 0.12 * true)
    near("texture in a finished photo", value(whole_photo, "texture"), true, 0.12 * true)
    near("no overshoot without sharpening", value(whole_photo, "overshoot"), 0, 2)
    near("report names the camera and the broken file", int("made-up jpeg" in text and "broken.jpg" in text), 1, 0)
    near("focal length comes from the file", int("| 33 | made-up jpeg" in text), 1, 0)
    near("zoom that the file leaves out is measured", cameras.focal_length(27, 49.0), 49, 0)
    near("real lens when the file names none", cameras.focal_length(0, 83.0, [35, 85]), 85, 0)
    near("zoomed photo is not a real lens", cameras.focal_length(0, 49.0, [27, 85]), 49, 0)
    near(
        "most that the pixels hold", int(cameras.at_limit({"lines": 6000, "values": {"centre": 3000}}, "centre")), 1, 0
    )
    near(
        "below what the pixels hold", int(cameras.at_limit({"lines": 6000, "values": {"centre": 2900}}, "centre")), 0, 0
    )
    near("each lens on its own", int("made-up Made up 24-70mm jpeg" in lenses), 1, 0)
    near("unnamed lens on its own", int("made-up unknown lens jpeg" in lenses), 1, 0)
    near("measured photos are remembered", int(again == text and kept > 0), 1, 0)
    near("four different corner close-ups", len(set(corners)), 4, 0)
    near("corner close-ups are on the page", sum(corner in page for corner in corners), 4, 0)
    near("exposure comes from the file", int(shot == {"seconds": 0.01, "aperture": 2.8, "iso": 200}), 1, 0)
    near("light of the longest folder", cameras.lux_of(Path("one/jpeg/a.jpg"), lamps), 500, 0)
    near("light of everything else", cameras.lux_of(Path("one/jpeg-2/a.jpg"), lamps), 80, 0)
    near(
        "no light without the file", int(cameras.lux_of(Path("one/a.jpg"), {}) is None and '"lux": null' in page), 1, 0
    )
    near("light is on the page", int('"lux": 20000' in lit), 1, 0)
    near("the page has the data and pictures", int("made-up" in page and page.count("data:image/") == 9), 1, 0)


def test_something_else_is_not_taken_for_an_outer_sheet() -> None:
    camera = Camera((1200, 1600))
    light = np.dstack([0.5 * camera.photo((0.0, 0.0, 2210.0), 35, 0.6)] * 3)
    raw = photos.developed(light, [0, 0, 0], 1.0, 0)
    green = faults.planes(raw)[1]
    middle, whole = chart.locate_middle(green), chart.locate(green)
    assert middle is not None
    assert photos.agrees(raw, middle, whole)
    x, y = whole.places["bottom left"]
    lamp = Found(whole.places | {"bottom left": (x + 60, y)}, whole.scale)
    assert not photos.agrees(raw, middle, lamp)
    assert not photos.agrees(raw, middle, Found({"centre": whole.places["centre"]}))


def test_a_photo_without_all_outer_sheets_is_still_measured(tmp_path: Path) -> None:
    light = 0.45 * Camera((1200, 1600)).photo((0.0, 0.0, 2210.0), 85, 0.6)
    Image.fromarray(np.uint8(light ** (1 / 2.2) * 255)).convert("RGB").save(tmp_path / "a.jpg", quality=95)
    found = measured(tmp_path / "a.jpg")
    assert found["values"].get("centre") is not None
    assert "corners" not in found


def test_a_faultless_long_zoom_gets_nearly_all_that_its_pixels_can_hold() -> None:
    """A photo with 12 pixels per mm is finer than a coarse copy of the drawing would be."""
    page = ink.spread(chart.printed())
    seen = ndimage.uniform_filter(page, 2, output=np.float32)[::2, ::2] / 255 * 0.8 + 0.05
    seen = seen[: len(seen) // 2 * 2, : seen.shape[1] // 2 * 2]
    middle, _ = middle_of(faults.planes(seen)[1])
    curves = photos.texture(raw.with_green(seen, seen), middle)
    assert curves is not None
    assert quality.falls_below(curves[1]) > 0.45


def test_the_wall_that_a_photo_shows_is_measured_in_two_ways(monkeypatch: pytest.MonkeyPatch) -> None:
    """The dots put right what the squares get wrong."""
    page = ink.spread(chart.printed())
    seen = ndimage.uniform_filter(page, 4, output=np.float32)[2::4, 2::4] / 255 * 0.8 + 0.05
    seen = seen[: len(seen) // 2 * 2, : seen.shape[1] // 2 * 2]
    photo = raw.with_green(seen, seen)
    middle, _ = middle_of(faults.planes(photo)[1])
    found = photos.texture(photo, middle)
    assert found is not None
    assert abs(found[2]) < 0.001
    layout = sharpness.layout

    def wrong(image: Floats, places: Found) -> tuple[dict[str, Floats], float, Floats]:
        corner, scale, along = layout(image, places)
        return corner, scale * 1.006, along

    monkeypatch.setattr(sharpness, "layout", wrong)
    found = photos.texture(photo, middle)
    assert found is not None
    assert found[2] == pytest.approx(0.006, abs=0.001)


@pytest.mark.parametrize("apart", [1.5, -1.5])
def test_a_photo_whose_wall_is_uncertain_has_no_score(tmp_path: Path, apart: float) -> None:
    light = 0.45 * Camera((1200, 1600)).photo((0.0, 0.0, 2210.0), 50, 0.6)
    Image.fromarray(np.uint8(light ** (1 / 2.2) * 255)).convert("RGB").save(tmp_path / "a.jpg", quality=95)
    photo = measured(tmp_path / "a.jpg")
    assert photo["apart"] is not None
    assert cameras.trusted(photo, tmp_path, None) is photo
    photo["apart"] = apart
    assert isinstance(cameras.trusted(photo, tmp_path, None), Unmeasured)


def shaped(wide: float, tall: float) -> Item:
    """A photo with 2 lines on each mm of wall, and a curve that falls evenly."""
    lines = round(4 * tall)
    values = {"real": 2 * tall, "fringes": 1.0, "kept": 90.0, "edges 500": 100 * (1 - 1000 / lines), "edges 3000": 1.0}
    curves = {"edges": 1 - 2 * sharpness.GRID}
    some = {"tall": tall, "seen": float(np.hypot(wide, tall)), "lines": lines, "values": values, "curves": curves}
    return cast("Item", some)


def test_a_tall_photo_counts_without_its_top_and_bottom() -> None:
    cut, part = cameras.as_wide(shaped(1200, 900))
    assert part == pytest.approx(8 / 9)
    assert cut["tall"] == pytest.approx(800)
    assert cut["lines"] == 3200
    assert cut["values"] == pytest.approx(
        {"real": 1600, "fringes": 9 / 8, "kept": 90, "edges 500": 100 * (1 - 1000 / 3200), "edges 3000": None}
    )


@pytest.mark.parametrize(("wide", "tall"), [(1200, 800), (1600, 900), (3776, 2520)])
def test_a_photo_that_is_3_to_2_or_wider_stays_as_it_is(wide: float, tall: float) -> None:
    photo = shaped(wide, tall)
    assert cameras.as_wide(photo) == (photo, 1)


@given(wide=st.floats(500, 5000), shape=st.floats(1, 2))
def test_the_shape_of_a_photo_gives_no_lines(wide: float, shape: float) -> None:
    """The lines on each mm of wall are those of the lens, and a taller photo of it never counts more."""
    cut, _ = cameras.as_wide(shaped(wide, wide / shape))
    assert (cut["values"]["real"] or 0) / cut["tall"] == pytest.approx(2)
    assert cut["tall"] <= wide / 1.5 * 1.0051


def test_a_phone_lens_stands_at_its_own_name() -> None:
    """35 mm equivalent goes by the diagonal of a 4:3 photo."""
    distance, diagonal = 2210, 43.27 * 2210 / 35
    cut, _ = cameras.as_wide(shaped(0.8 * diagonal, 0.6 * diagonal))
    assert cameras.HEIGHT * distance / cut["tall"] == pytest.approx(35)


def test_photos_of_one_row_are_counted_over_the_same_wall() -> None:
    def item(tall: float, real: float) -> Item:
        return cast("Item", {"tall": tall, "values": {"real": real, "halo": 100 / real, "kept": 90.0, "worst": None}})

    same, tall = cameras.on_same_wall([item(1000, 2000), item(1020, 2040), item(1040, 2080)])
    assert tall == 1020
    for one in same:
        assert one["values"] == pytest.approx({"real": 2040, "halo": 100 / 2040, "kept": 90, "worst": None})
