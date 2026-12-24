"""Runs every step of the check on a made-up camera, so that no real photos are needed."""

import contextlib
import functools
import io
import json
import re
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import chart
import check
import numpy as np
import phone
from scipy import ndimage

SHAPE = (1600, 2400)
FINE = 2  # points drawn across each pixel
WALL = 0.33  # mm for each pixel of the drawn wall
SPEEDS = "30s 15s 10s 8s 4s 2s 1s 0.5s 1/4 1/8 1/15 1/30 1/60 1/125 1/250 1/500 1/1000 1/2000 1/4000"
ISOS = "auto 100 200 400 800 1600 3200 6400 12800"


pause = time.sleep  # The real one: steps below run without waiting.


def draw_wall():
    """The five sheets, taped up as the instructions say."""
    from PIL import Image

    size = tuple(round(side / WALL) for side in chart.SHEET)
    page = np.asarray(Image.fromarray(chart.sheet(9)).resize(size, Image.Resampling.BOX)) / 255
    wall = np.full((round(1300 / WALL), round(1900 / WALL)), 0.9, np.float32)
    for x, y in ((-1, -1), (1, -1), (-1, 1), (1, 1), (0, 0)):
        row = round((650 + y * chart.SPAN[1] / 2) / WALL) - page.shape[0] // 2
        column = round((950 + x * chart.SPAN[0] / 2) / WALL) - page.shape[1] // 2
        wall[row : row + page.shape[0], column : column + page.shape[1]] = page * 0.9
    return wall


class Camera:
    """Answers like `cdb`, and draws photos of a scene when they are read."""

    shape, sensor, barrel = SHAPE, chart.SENSOR, 0.0

    def __init__(self, dust=False, light=100.0, soft=(), blur=0.35, shaky=False, hunting=False):
        self.dust, self.light, self.soft = dust, light, soft
        self.blur, self.shaky, self.hunting = blur, shaky, hunting
        self.settings = {"aperture": "2.8", "shutter-speed": "1/60", "iso": "auto"}
        self.settings |= {"exposure-compensation": "0", "mode": "aperture-priority"}
        self.scene, self.photos, self.left, self.turn = "dark", [], 1000, None
        self.random = np.random.default_rng(3)
        self.wall = draw_wall()
        self.focal = 24
        # Where the tripod stands, in mm: to the right, down, and away from the wall.
        self.place = [0.0, 0.0, 1000.0]

    def cdb(self, *arguments, seconds=60):
        words = [str(word) for word in arguments if word != "--json"]
        if words[0] == "shoot":
            return self.shoot(Path(words[1]), int(words[3]), words[5:])
        if words[0] == "get":
            if self.turn:
                self.settings[self.turn] += "0"
                self.turn = None
            return json.dumps({n: {"value": self.settings[n], "access": "rw"} for n in words[1:]})
        if words[0] == "explain":
            lists = {"shutter-speed": SPEEDS, "iso": ISOS, "aperture": "2.8 4 5.6 8 11 16 22"}
            return json.dumps({"choices": lists[words[1]].split()})
        if words[0] == "props" and words[1] == "Lens Model Name":
            return json.dumps([{"current": "FE 24-70mm F2.8 GM II"}])
        if words[0] == "props" and words[1] == "Zoom Distance":
            return json.dumps([{"current": self.focal * 1000}])
        if words[0] == "props":
            return json.dumps([{"current": self.left if "shots" in words[1] else 90}])
        if words[0] == "config":
            return ""
        raise AssertionError(f"unexpected command: {words}")

    def shoot(self, folder, count, pairs):
        chosen = dict(pair.split("=", 1) for pair in pairs)
        if chosen["mode"] != "manual" or chosen["shutter-speed"] not in SPEEDS.split():
            raise AssertionError(f"bad settings: {chosen}")
        if chosen["iso"] not in ISOS.split():
            raise AssertionError(f"bad ISO: {chosen}")
        folder.mkdir(parents=True, exist_ok=True)
        for _ in range(count):
            self.photos.append(chosen)
            self.left -= 1
            path = folder / f"{len(self.photos):04}.ARW"
            path.write_text(json.dumps(chosen | {"scene": self.scene, "place": self.place, "focal": self.focal}))
        return ""

    def load(self, path):
        taken = json.loads(Path(path).read_text())
        stop = float(taken["aperture"]) if "aperture" in taken else 2.8
        seconds = check.seconds_of(taken["shutter-speed"])
        level = self.light * seconds * int(taken["iso"]) / 100 / stop**2
        image = np.zeros(SHAPE) if taken["scene"] == "dark" else np.full(SHAPE, level)
        if taken["scene"] == "chart":
            missed = self.hunting and taken["focus-mode"] == "af-s" and int(Path(path).stem) % 3 == 0
            blur = 1.5 if missed else self.blur * (1.2 if stop < 4 else 1)
            misaligned = taken["focal"] in self.soft and stop < 4
            image = image * self.photo(tuple(taken["place"]), taken["focal"], blur, misaligned)
        if self.dust and stop > 11:
            distance = np.hypot(*(np.mgrid[0:1600, 0:2400] - np.array([400, 500])[:, None, None]))
            image = image * (1 - 0.06 * np.exp(-((distance / 16) ** 4)))
        return np.minimum(image + self.random.normal(0, 0.002, SHAPE), 1).astype(np.float32)


    @functools.lru_cache(maxsize=4)  # noqa: B019 (cameras are few and short-lived)
    def photo(self, place, focal, blur, misaligned):
        """The wall through a lens. Each pixel averages the light on its area."""
        fine = ndimage.gaussian_filter(self.view(place, focal), blur * FINE)
        if misaligned:
            part = fine[self.shape[0] * 5 // 8 * FINE :, self.shape[1] * 5 // 8 * FINE :]
            part[:] = ndimage.gaussian_filter(part, 1.2 * FINE)
        if self.shaky:
            fine = ndimage.uniform_filter1d(fine, 5 * FINE, axis=1)
        return fine.reshape(self.shape[0], FINE, self.shape[1], FINE).mean((1, 3))

    @functools.lru_cache(maxsize=1)  # noqa: B019
    def view(self, place, focal):
        """The wall as seen from the tripod, pointed at the middle sheet."""
        x, y, z = place
        height, width = self.shape[0] * FINE, self.shape[1] * FINE
        scale = focal / self.sensor * width
        v, u = np.mgrid[0:height, 0:width].astype(np.float32) - np.float32([height / 2, width / 2])[:, None, None]
        bent = 1 + self.barrel * (u**2 + v**2) / (width / 2) ** 2
        v, u = v * bent, u * bent
        aside, tilt = np.arctan2(-x, z), np.arctan2(-y, np.hypot(x, z))
        down, ahead = v * np.cos(tilt) + scale * np.sin(tilt), scale * np.cos(tilt) - v * np.sin(tilt)
        right, ahead = u * np.cos(aside) + ahead * np.sin(aside), ahead * np.cos(aside) - u * np.sin(aside)
        rows, columns = (y + z * down / ahead + 650) / WALL, (x + z * right / ahead + 950) / WALL
        return ndimage.map_coordinates(self.wall, [rows, columns], order=1, mode="nearest")

    def obey(self, advice):
        """Moves the tripod exactly as told."""
        for axis, way, sign in (
            (2, r"about (\d+) cm back from", 1),
            (2, r"about (\d+) cm closer to", -1),
            (0, r"about (\d+) cm to the right", 1),
            (0, r"about (\d+) cm to the left", -1),
            (1, r"Lower the camera about (\d+) cm", 1),
            (1, r"Raise the camera about (\d+) cm", -1),
        ):
            told = re.search(way, advice)
            if told:
                self.place[axis] += sign * 10 * float(told[1])


class Phone(Camera):
    """Answers like `adb`. Its widest lens bends lines, as in real RAW files."""

    shape, sensor = (2400, 3200), 34.6  # Coarser than a real phone, which has 12 megapixels or more.

    def __init__(self, raw=True, sharpen=0.0, **options):
        super().__init__(**options)
        self.raw, self.sharpen, self.files = raw, sharpen, {"/sdcard/DCIM/old one.dng": 5}

    def adb(self, *words, seconds=60):
        if words[0] == "devices":
            return "List of devices attached\nABC\tdevice\n"
        if words[:2] == ("shell", "getprop"):
            return "Maker\n" if "manufacturer" in words[2] else "Model\n"
        if words[:3] == ("shell", "input", "keyevent"):
            self.photos.append(self.place)
            suffix = "dng" if self.raw else "jpg"
            self.files[f"/sdcard/DCIM/Camera/IMG {len(self.photos)}.{suffix}"] = 1000
            return ""
        if words[0] == "shell" and words[1].startswith("find "):
            return "".join(f"{size} {path}\n" for path, size in self.files.items())
        if words[0] == "pull" and words[1] in self.files:
            Path(words[2]).write_text(json.dumps({"place": self.place, "focal": self.focal}))
            return ""
        raise AssertionError(f"unexpected adb command: {words}")

    def open(self, path, chosen):
        taken = json.loads(Path(path).read_text())
        self.barrel = 0.12 if taken["focal"] < 20 else 0.0
        image = 0.45 * self.photo(tuple(taken["place"]), taken["focal"], self.blur, taken["focal"] in self.soft)
        image = image + self.sharpen * (image - ndimage.gaussian_filter(image, 1.5))
        image = image + self.random.normal(0, 0.003, self.shape)
        return image.astype(np.float32), {"aperture": "1.69", "focal": taken["focal"], "sensor": 9.8, "seconds": 0.01}


def close(name, value, true, allowed):
    good = value is not None and abs(value - true) <= allowed
    return good, f"{'pass' if good else 'FAIL'}  {name}: {value} of {true:.2f}"


def known_extras():
    """The further measurements, on a photo whose bending, shade and noise are known."""
    import analysis as a
    import extras

    camera = Phone()
    camera.barrel, lines = 0.12, []
    clean = 0.45 * camera.photo((0.0, 0.0, 1580 * 14 / 34.6), 14, 0.35, False)
    height, width = camera.shape
    y, x = np.mgrid[0:height, 0:width] - np.array([height / 2, width / 2])[:, None, None]
    clean = clean * (1 - 0.3 * (x**2 + y**2) / (width / 2) ** 2)
    one, two = (clean + camera.random.normal(0, 0.003, camera.shape) for _ in range(2))
    found = chart.locate(a.planes(one)[1])
    corner = 1 + (height / width) ** 2
    bent = extras.distortion(one, found)
    lines.append(close("distortion", bent["percent"], 100 * (1 / (1 + 0.12 * corner) - 1), 0.4))
    far = np.mean([((2 * np.array(found[n]) - (width / 2, height / 2)) ** 2).sum() for n in chart.NAMES[:4]])
    shade = -np.log2(1 - 0.3 * far / (width / 2) ** 2)
    lines.append(close("dark corners", extras.dark_corners(one, found), shade, 0.03))
    true = 100 * 0.003 / 0.405 * np.sqrt(extras.FAIR / one.size) * np.sqrt(0.405 / extras.PAPER)
    noise = extras.grain(one, two, found, 0.01)
    lines.append(close("grain", noise["grain"], true, 0.06 * true))
    lines.append(close("plain noise is not called smoothed", float(noise["smoothed"]), 0, 0))
    smooth = [clean + ndimage.gaussian_filter(camera.random.normal(0, 0.01, camera.shape), 1.5) for _ in range(2)]
    lines.append(close("smoothed noise is noticed", float(extras.grain(*smooth, found, 0.01)["smoothed"]), 1, 0))
    return lines


def whole_report():
    """A folder with a finished photo and a broken one gives values, and says what failed."""
    import cameras
    import photos
    from PIL import Image

    camera, blur = Phone(), 1.0
    light = 0.45 * camera.photo((0.0, 0.0, 2210.0), 35, blur, False)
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
    return [
        close("all sheets in the photo", int(photos.complete(light, whole | {"centre": (800, 600)})), 1, 0),
        close("cut off sheets are noticed", int(photos.complete(light, cut | {"centre": (925, 600)})), 0, 0),
        close("edges in a finished photo", round(found["centre"]), true, 0.12 * true),
        close("texture in a finished photo", round(found["texture"]), true, 0.12 * true),
        close("no overshoot without sharpening", round(found["overshoot"], 1), 0, 2),
        close("report names the camera and the broken file", int("made-up jpeg" in text and "broken.jpg" in text), 1, 0),
        close("focal length comes from the file", int("| 33 | made-up jpeg" in text), 1, 0),
        close("zoom that the file leaves out is measured", cameras.focal_length(27, 49.0), 49, 0),
        close("real lens when the file names none", cameras.focal_length(0, 83.0, [35, 85]), 85, 0),
        close("zoomed photo is not a real lens", cameras.focal_length(0, 49.0, [27, 85]), 49, 0),
        close("most that the pixels hold", int(cameras.at_limit({"lines": 6000, "values": {"centre": 3000}}, "centre")), 1, 0),
        close("below what the pixels hold", int(cameras.at_limit({"lines": 6000, "values": {"centre": 2900}}, "centre")), 0, 0),
        close("each lens on its own", int("made-up Made up 24-70mm jpeg" in lenses), 1, 0),
        close("unnamed lens on its own", int("made-up unknown lens jpeg" in lenses), 1, 0),
        close("measured photos are remembered", int(again == text and kept > 0), 1, 0),
        close("four different corner close-ups", len(set(corners)), 4, 0),
        close("corner close-ups are on the page", sum(corner in page for corner in corners), 4, 0),
        close("exposure comes from the file", int(shot == {"seconds": 0.01, "aperture": 2.8, "iso": 200}), 1, 0),
        close("light of the longest folder", cameras.lux_of(Path("one/jpeg/a.jpg"), lamps), 500, 0),
        close("light of everything else", cameras.lux_of(Path("one/jpeg-2/a.jpg"), lamps), 80, 0),
        close("no light without the file", int(cameras.lux_of(Path("one/a.jpg"), {}) is None and '"lux": null' in page), 1, 0),
        close("light is on the page", int('"lux": 20000' in lit), 1, 0),
        close("the page has the data and pictures", int("made-up" in page and page.count("data:image/") == 8), 1, 0),
    ]


def known_quality():
    """Real and invented detail, halos, colours and noise, each on a photo made with a known amount."""
    import analysis as a
    import phone
    import photos
    import quality
    import sharpness

    camera = Phone()
    clean = 0.45 * camera.photo((0.0, 0.0, 2210.0), 50, 0.8, False)
    middle = chart.locate_middle(a.planes(clean)[1])
    random = camera.random

    def look(image):
        raw = phone.with_green(image, image)
        edges = []
        sides = sharpness.measure(raw, middle, 1, edges)["centre"]
        dots, truth = photos.texture(raw, middle)
        curve = np.median([edge["curve"] for edge in edges], axis=0)
        return {
            "kept": quality.kept(curve, dots),
            "real": quality.falls_below(truth),
            "dots": quality.falls_below(dots),
            "halo": float(np.median([edge["halo"] for edge in edges])),
            "direction": 200 * (sides[0] - sides[1]) / sum(sides),
            "curve": curve,
        }

    plain = look(clean + random.normal(0, 0.002, clean.shape))
    sharp = look(clean + 1.0 * (clean - ndimage.gaussian_filter(clean, 1.5)))
    wide = look(clean + 1.0 * (clean - ndimage.gaussian_filter(clean, 3)))
    # Software that keeps clean edges but smooths busy detail.
    corner, scale, along = sharpness.layout(clean, middle)
    y, x = np.mgrid[0 : clean.shape[0], 0 : clean.shape[1]]
    strong = np.zeros(clean.shape, bool)
    for way in (-1, 1):
        across, down = corner["centre"] + way * 95 * scale * along
        strong |= (np.abs(x - across) < 32 * scale) & (np.abs(y - down) < 32 * scale)
    soft = ndimage.gaussian_filter(clean, 1.5)
    smoothed = look(np.where(strong, clean, soft))
    invented = random.normal(0, 1, clean.shape)
    invented = ndimage.gaussian_filter(invented, 0.6) - ndimage.gaussian_filter(invented, 1.5)
    fake = look(clean + 0.05 * invented / invented.std())
    shaken = look(ndimage.uniform_filter1d(clean, 4, axis=1))
    true = np.exp(-2 * (np.pi * 0.8 * sharpness.GRID) ** 2) * np.sinc(sharpness.GRID)
    lines = [
        close("whole curve, largest error", round(float(np.abs(plain["curve"] - true).max()), 3), 0, 0.05),
        close("texture kept without processing", round(plain["kept"]), 100, 10),
        close("texture kept after even sharpening", round(sharp["kept"]), 100, 12),
        close("smoothed texture is noticed", int(smoothed["kept"] < plain["kept"] - 10), 1, 0),
        close("invented detail is not real detail", int(fake["real"] < 0.8 * plain["real"]), 1, 0),
        close("invented detail does not change texture", round(fake["dots"] / plain["dots"], 2), 1, 0.08),
        close("wide halos are wider", int(wide["halo"] > 1.2 * sharp["halo"]), 1, 0),
        close("equal in both directions", round(plain["direction"], 1), 0, 4),
        close("sideways shake is noticed", int(shaken["direction"] < -15), 1, 0),
    ]

    def pair(size):
        made = []
        for _ in range(2):
            grain = random.normal(0, 1, clean.shape)
            grain = ndimage.gaussian_filter(grain, size) if size else grain
            made.append(clean + 0.004 * grain / grain.std())
        return quality.noise(*made, middle)

    fine, spots = pair(0), pair(2.5)
    level = float(np.median(clean))
    true = 100 * 0.004 / level * np.sqrt(8e6 / clean.size) * np.sqrt(level / 0.4)
    lines.append(close("grain of the wall", round(fine["grain"], 2), true, 0.1 * true))
    lines.append(close("fine grain has no blotches", round(fine["blotches"], 2), 1, 0.12))
    lines.append(close("blotches are noticed", int(spots["blotches"] > 1.8 and spots["smoothed"]), 1, 0))
    colours = np.repeat(clean[..., None], 3, axis=2).astype(np.float32)
    found = []
    for amount in (0, 1):
        photo = phone.mosaic(colours, None, [0, 0, 0], 1.0, 0)
        # Red moved by a pixel, as bad colour processing does.
        photo.colours = colours if not amount else np.dstack([np.roll(clean, 1, 1), clean, clean])
        found.append(quality.false_colours(photo, middle))
    lines.append(close("no false colours in grey", round(found[0], 2), 0, 0.1))
    lines.append(close("false colours are noticed", int(found[1] > 3), 1, 0))
    even = {name: (0.2, 0.2) for name in chart.NAMES}
    tilted = even | {"top right": (0.1, 0.1), "bottom right": (0.1, 0.1)}
    lines.append(close("a soft right side", round(quality.tilt(tilted)[0], 1), 66.7, 0.1))
    lines.append(close("top and bottom alike", round(quality.tilt(tilted)[1], 1), 0, 0.1))
    return lines


def finds_middle():
    """Whether the middle sheet is found, not another one, from close to far."""
    import analysis as a

    camera, lines = Camera(), []
    for focal in (24, 35, 70, 230, 340):
        green = a.planes(camera.photo((0.0, 0.0, 2210.0), focal, 0.35, False))[1]
        found = chart.locate_middle(green)
        away = np.hypot(*(np.array(found["centre"]) - (600, 400))) / found["scale"] if found else 9999.0
        lines.append(close(f"middle sheet at {focal} mm, mm away", round(float(away), 1), 0, 6))
        scale = focal / chart.SENSOR * 1200 / 2210
        lines.append(close("    its size", round(float(found.get("scale", 0) / scale), 2), 1, 0.12))
    # Something round on the wall that looks more like a disc than the real ones.
    y, x = np.mgrid[0 : green.shape[0], 0 : green.shape[1]]
    radius = chart.DISC * green.shape[1] / np.geomspace(600, 6000, 28)[14]
    away = np.hypot(x - 600, y - 580)
    green = np.where(away < 2 * radius, 0.9, green)
    green[away <= radius] = 0.0
    found = chart.locate_middle(green)
    off = np.hypot(*(np.array(found["centre"]) - (600, 400))) / found["scale"] if found else 9999.0
    lines.append(close("a round lamp is not the middle sheet, mm away", round(float(off), 1), 0, 6))
    return lines


def far_away():
    """Real detail of an ultra-wide photo agrees with a longer one that is equally blurred and noisy."""
    import photos
    from PIL import Image

    camera, found = Phone(), {}
    with tempfile.TemporaryDirectory() as home:
        for focal in (13, 35):
            light = 0.45 * camera.photo((0.0, 0.0, 2210.0), focal, 1.0, False)
            light = np.clip(light + camera.random.normal(0, 0.02, light.shape), 0, 1)
            values = np.where(light <= 0.0031308, light * 12.92, 1.055 * light ** (1 / 2.4) - 0.055)
            path = Path(home) / f"{focal}.png"
            Image.fromarray(np.uint8(np.round(values * 255))).convert("RGB").save(path)
            found[focal] = photos.measure(path)["values"]
    true = found[35]["real"]
    return [
        close("real detail from far away", round(found[13].get("real", 0)), true, 0.08 * true),
        close("no edge sharpness from far away", int("centre" in found[13]), 0, 0),
    ]


def explains_missing_raw():
    """Whether a phone that saves only JPEG photos leads to the right advice."""
    phone.adb = Phone(raw=False).adb
    clock, phone.time.sleep = iter(range(0, 10000, 5)), lambda _: None
    normal, phone.time.monotonic = phone.time.monotonic, lambda: next(clock)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            phone.shoot(Path("unused"))
    except phone.Stop as advice:
        return "turn on RAW" in str(advice)
    finally:
        phone.time.monotonic, phone.time.sleep = normal, pause
    return False


def turn_dial(camera, session, step, setting):
    """Turns a dial after the first look at the settings."""
    normal, looks = check.cdb, iter(range(100))

    def turning(*words, **options):
        if words[:2] == ("--json", "get") and next(looks) == len(check.DIALS):
            camera.turn = setting
        return normal(*words, **options)

    check.cdb = turning
    check.dial(session, step)
    check.cdb = normal


def photograph_chart(camera, session, focal, far=False, centre=False):
    """Follows the directions until the camera is in place. Returns how many it took."""
    camera.focal = focal
    pocket = session.kind == "phone"
    if not pocket:
        check.zoom(focal)
    # A careless start: too far or too close, to one side, and too low.
    camera.place = [180.0, 90.0, 1.2 * 1580 * focal / chart.SENSOR]
    if far or centre:
        camera.place = [20.0, 10.0, 2210.0 * (focal / 35 if far else 1)]
    for tries in range(6):
        try:
            (phone if pocket else check).lens(session, focal, far=far, centre=centre)
        except check.Stop as advice:
            camera.obey(str(advice))
        else:
            return tries
    raise AssertionError(f"never in place at {focal} mm: {camera.place}")


def walk(camera, kind, again=(), zooms=(), far=False, centre=False):
    """Goes through a check as a person would. Returns results, report and moves."""
    check.cdb, check.load = camera.cdb, camera.load
    if kind == "phone":
        phone.adb, phone.load = camera.adb, camera.open
    check.time.sleep = lambda _: None
    check.start(kind, zooms)
    session = check.current()
    moves = [0]
    for step in session.order():
        camera.scene = {"d": "dark", "l": "chart"}.get(step[0], "wall")
        if step == "dark":
            check.dark(session)
        elif step == "flat":
            check.flat(session)
        elif step == "flat-moved":
            check.flat_moved(session)
        elif step.startswith("lens"):
            focal = int(step.split("-")[1])
            for _ in range(2 if focal in again else 1):
                moves.append(photograph_chart(camera, session, focal, far, centre))
        elif step.endswith("dial"):
            turn_dial(camera, session, step, "aperture" if step == "front-dial" else "shutter-speed")
        else:
            check.note(session, "ok", "Glass", "clean")
    check.finish(check.current())
    report = (session.folder / "report.md").read_text()
    return {i["title"]: i for step in session.data["steps"].values() for i in step}, report, max(moves)


def run(cases):
    """Runs checks one after the other in one home, so later ones see earlier ones."""
    lines, passed = [], True
    with tempfile.TemporaryDirectory() as home:
        check.HOME = Path(home)
        for number, (name, kind, options, again, expected, phrase) in enumerate(cases):
            if number:
                pause(1)  # Checks are named by the second.
            zooms = options.pop("zooms", ())
            far, centre = options.pop("far", False), options.pop("centre", False)
            camera = (Phone if kind == "phone" else Camera)(**options)
            with contextlib.redirect_stdout(io.StringIO()):
                results, report, moves = walk(camera, kind, again, zooms, far, centre)
            wrong = {title for title, item in results.items() if item["status"] != "ok"}
            good = wrong == expected and phrase in report and "Not done" not in report
            good = good and not (Path(home) / "current").exists()
            passed = passed and good
            lines.append(f"{'pass' if good else 'FAIL'}  {name}: {len(camera.photos)} photos, {moves} moves at most")
            if not good:
                lines.append(f"      found {wrong}, wanted {expected}\n{report}")
        if cases[0][0] == "Sony to compare":
            with contextlib.redirect_stdout(io.StringIO()):
                text = check.compare([], 35)
            good = "Better in" in text and "not measured" not in text and "FE 24-70mm" in text
            passed = passed and good
            lines.append(f"{'pass' if good else 'FAIL'}  side by side\n{text}")
    return passed, lines


def main(part="all"):
    soft, dusty = {"Corners at 24 mm"}, {"Dust on the sensor"}
    groups = [
        [("quick, all good", "quick", {}, (), set(), "Nothing. No faults")],
        [("full, dusty, dim", "full", {"dust": True, "light": 4}, (), dusty, "Clean the sensor")],
        [("new lens, one soft corner, bright", "lens", {"light": 3000, "soft": (24,)}, (), soft, "Repeat")],
        [("new lens, repeated", "lens", {"soft": (24,)}, (24,), soft, "exchange the lens")],
        [
            ("dust only, clean", "dust", {}, (), set(), "Nothing. No faults"),
            ("dust only, later", "dust", {"dust": True}, (), dusty, "worse than last time"),
        ],
    ]
    whole = {f"Sharpness at {zoom} mm" for zoom in (24, 70)}
    groups += [
        [("equally soft lens", "sharpness", {"blur": 1.1, "zooms": (24, 70)}, (), whole, "Repeat")],
        [("shaky tripod", "sharpness", {"shaky": True, "zooms": (24, 70)}, (), whole, "not steady")],
        [("missed focus", "sharpness", {"hunting": True, "zooms": (50,)}, (), {"Autofocus at 50 mm"}, "MTF50")],
    ]
    flattered = {"Sharpened RAW at 35 mm"}
    groups += [
        [("phone, wide", "phone", {"zooms": (14,)}, (), set(), "per picture height")],
        [("phone, other lenses", "phone", {"zooms": (35, 85)}, (), set(), "per picture height")],
        [("phone, sharpened", "phone", {"sharpen": 1.5, "blur": 0.6, "zooms": (35,)}, (), flattered, "Repeat")],
        [("phone, from further away", "phone", {"zooms": (35,), "far": True}, (), set(), "filled only 55%")],
        # Not longer: the drawn wall is too coarse to look sharp that close.
        [("phone, middle only", "phone", {"zooms": (50,), "centre": True}, (), set(), "Only the middle")],
        [("Sony, middle only", "sharpness", {"zooms": (70,), "centre": True}, (), set(), "Only the middle")],
        [("phone, soft corner", "phone", {"soft": (35,), "zooms": (35,)}, (35,), {"Corners at 35 mm"}, "exchange")],
    ]
    if part != "camera":
        pair = [("Sony to compare", "sharpness", {"zooms": (35,)}, (), set(), "Grain")]
        groups.append([*pair, ("phone to compare", "phone", {"zooms": (35,)}, (), set(), "Grain")])
    if part != "all":
        groups = [group for group in groups if (group[-1][1] == "phone") == (part == "phone")]
    with ProcessPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(run, groups))
    print("\n".join(line for _, lines in results for line in lines))
    good = [good for good, _ in results]
    if part != "camera":
        known = known_extras() + finds_middle() + far_away() + known_quality() + whole_report()
        good += [passed for passed, _ in known]
        print("\n".join(line for _, line in known))
        good.append(explains_missing_raw())
        print(f"{'pass' if good[-1] else 'FAIL'}  phone without RAW: says to turn it on")
    return all(good)
