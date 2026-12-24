import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

from realdetail import cameras, photos
from tests.made_up import Camera, near


def test_real_detail_from_far_away() -> None:
    """Real detail of an ultra-wide photo agrees with a longer one that is equally blurred and noisy."""

    camera, found = Camera(), {}
    with tempfile.TemporaryDirectory() as home:
        for focal in (13, 35):
            light = 0.45 * camera.photo((0.0, 0.0, 2210.0), focal, 1.0)
            light = np.clip(light + camera.random.normal(0, 0.02, light.shape), 0, 1)
            values = np.where(light <= 0.0031308, light * 12.92, 1.055 * light ** (1 / 2.4) - 0.055)
            path = Path(home) / f"{focal}.png"
            Image.fromarray(np.uint8(np.round(values * 255))).convert("RGB").save(path)
            found[focal] = photos.measure(path)["values"]
    true = found[35]["real"]
    near("real detail from far away", round(found[13].get("real", 0)), true, 0.08 * true)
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
        whole_photo = photos.measure(folder / "chart.jpg")
        found, corners = whole_photo["values"], whole_photo.get("corners", [])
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
    whole = {"top left": (300, 300), "top right": (1300, 300), "bottom left": (300, 900), "bottom right": (1300, 900)}
    cut = whole | {"top right": (1550, 300), "bottom right": (1550, 900)}
    near("all sheets in the photo", int(photos.complete(light, whole | {"centre": (800, 600)})), 1, 0)
    near("cut off sheets are noticed", int(photos.complete(light, cut | {"centre": (925, 600)})), 0, 0)
    near("edges in a finished photo", round(found["centre"]), true, 0.12 * true)
    near("texture in a finished photo", round(found["texture"]), true, 0.12 * true)
    near("no overshoot without sharpening", round(found["overshoot"], 1), 0, 2)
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
    near("the page has the data and pictures", int("made-up" in page and page.count("data:image/") == 8), 1, 0)
