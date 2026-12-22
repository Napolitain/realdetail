"""Runs every step of the check on a made-up camera, so that no real photos are needed."""

import contextlib
import io
import json
import tempfile
from pathlib import Path

import check
import numpy as np
from scipy import ndimage

SHAPE = (1600, 2400)
SPEEDS = "30s 15s 10s 8s 4s 2s 1s 0.5s 1/4 1/8 1/15 1/30 1/60 1/125 1/250 1/500 1/1000 1/2000 1/4000"
ISOS = "auto 100 200 400 800 1600 3200 6400 12800"


class Camera:
    """Answers like `cdb`, and draws photos of a scene when they are read."""

    def __init__(self, dust, light):
        self.dust, self.light = dust, light
        self.settings = {"aperture": "2.8", "shutter-speed": "1/60", "iso": "auto"}
        self.settings |= {"exposure-compensation": "0", "mode": "aperture-priority"}
        self.scene, self.photos, self.left, self.turn = "dark", [], 1000, None
        self.random = np.random.default_rng(3)
        texture = ndimage.gaussian_filter(self.random.normal(0, 1, SHAPE), 1.2)
        self.texture = 1 + 0.15 * texture / texture.std()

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
            return json.dumps({"choices": (SPEEDS if words[1] == "shutter-speed" else ISOS).split()})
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
            path.write_text(json.dumps(chosen | {"scene": self.scene}))
        return ""

    def load(self, path):
        taken = json.loads(Path(path).read_text())
        stop = float(taken["aperture"]) if "aperture" in taken else 2.8
        seconds = check.seconds_of(taken["shutter-speed"])
        level = self.light * seconds * int(taken["iso"]) / 100 / stop**2
        image = np.zeros(SHAPE) if taken["scene"] == "dark" else np.full(SHAPE, level)
        if taken["scene"] == "detail":
            image = image * (ndimage.gaussian_filter(self.texture, 0.6) if stop < 4 else self.texture)
        if self.dust and stop > 11:
            distance = np.hypot(*(np.mgrid[0:1600, 0:2400] - np.array([400, 500])[:, None, None]))
            image = image * (1 - 0.06 * np.exp(-((distance / 16) ** 4)))
        return np.minimum(image + self.random.normal(0, 0.002, SHAPE), 1).astype(np.float32)


def walk(camera):
    """Goes through the check as a person would, and returns the results."""
    check.cdb, check.load = camera.cdb, camera.load
    check.time.sleep = lambda _: None
    check.start()
    session = check.current()
    check.dark(session)
    camera.scene = "wall"
    check.flat(session)
    check.flat_moved(session)
    camera.scene = "detail"
    check.sharp(session)
    for step, setting in (("front-dial", "aperture"), ("rear-dial", "shutter-speed")):
        names = check.cdb  # The dial turns after the first look at the settings.
        looks = iter(range(100))

        def turning(*words, names=names, looks=looks, setting=setting, **options):
            if words[:2] == ("--json", "get") and next(looks) == len(check.DIALS):
                camera.turn = setting
            return names(*words, **options)

        check.cdb = turning
        check.dial(session, step)
        check.cdb = names
    check.note(session, "ok", "Glass", "clean")
    folder = session.folder
    check.finish(check.current())
    return {item["title"]: item["status"] for step in session.data["steps"].values() for item in step}, folder


def main():
    passed = True
    for name, dust, light in (("clean", False, 100), ("dusty, dim light", True, 4), ("very bright", False, 3000)):
        with tempfile.TemporaryDirectory() as home:
            check.HOME = Path(home)
            camera = Camera(dust, light)
            with contextlib.redirect_stdout(io.StringIO()):
                results, folder = walk(camera)
            wrong = [title for title, status in results.items() if status != "ok"]
            expected = ["Dust or marks on the sensor"] if dust else []
            files = {path.name for path in folder.iterdir()}
            good = wrong == expected and {"report.md", "dust.png", "light-leak.png"} <= files
            good &= not (Path(home) / "current").exists()
        passed &= good
        print(f"{'pass' if good else 'FAIL'}  whole check, {name}: {len(camera.photos)} photos, not ok: {wrong}")
    return passed
