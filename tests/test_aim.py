from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from realdetail import aim, check, session
from realdetail.check import Spot
from realdetail.shapes import Floats, Shot
from realdetail.stance import Seen
from tests.made_up import Camera

FAR = 2210.0


def spot(**changes: float | None) -> Spot:
    usual: dict[str, float | None] = {"distance": FAR, "lux": 11292.0, "sideways": 0.4, "upright": -0.8}
    known = usual | {"right": 0.0, "below": 0.0} | changes
    return Spot(
        width=425.0,
        zoom=225.0,
        distance=known["distance"],
        lux=known["lux"],
        paper=known.get("paper") or 0.5,
        roll=known.get("roll") or 0.0,
        sideways=known["sideways"],
        upright=known["upright"],
        right=known["right"],
        below=known["below"],
    )


def found(x: float = 0.0, y: float = 0.0, shade: float = 0.0, **changes: float | None) -> aim.Analysis:
    return aim.Analysis(aim.Aimed(x, y, 425.0, shade), spot(**changes))


@pytest.mark.parametrize(
    ("one", "what", "much"),
    [
        (found(distance=1940.0), "back", 27),
        (found(distance=2400.0), "closer", 19),
        (found(sideways=4.0, right=120.0), "left", 12),
        (found(sideways=-4.0, right=-120.0), "right", 12),
        (found(upright=4.0, below=130.0), "raise", 13),
        (found(upright=-4.0, below=-130.0), "lower", 13),
        (found(y=-270.0), "tilt up", 7),
        (found(y=270.0), "tilt down", 7),
        (found(roll=3.0), "clockwise", 3),
        (found(roll=-3.0), "counterclockwise", 3),
        (found(x=116.0), "pan right", 3),
        (found(x=-116.0), "pan left", 3),
        (found(paper=0.97), "bright", 0),
        (found(shade=1.0), "shade", 0),
        # Parallel to the wall, but aside.
        (found(x=100.0, sideways=0.0, right=-100.0), "right", 10),
        (found(y=200.0, upright=0.0, below=-200.0), "lower", 20),
        # In the right place, but looking elsewhere.
        (found(y=-232.0, upright=6.0), "tilt up", 6),
        # The tripod comes before the phone, and the distance before all.
        (found(x=116.0, sideways=4.0, right=120.0, distance=1940.0), "back", 27),
        (found(x=116.0, sideways=4.0, right=120.0), "left", 12),
    ],
)
def test_one_movement_at_a_time(one: aim.Analysis, what: str, much: float) -> None:
    todo = aim.move(one, FAR, 225)
    assert todo is not None
    assert todo.what == what
    assert todo.much == pytest.approx(much, abs=0.1)
    assert all(what in texts for texts in aim.TEXTS.values())


def test_nothing_to_do_and_values() -> None:
    assert aim.move(found(), FAR, 225) is None
    assert aim.values(found(), FAR, 225, "fr") == (
        "Angle : 0,4 degrés de côté, 0,8 en hauteur. Distance : 221 cm. Lumière : 11000 lux."
    )
    assert "unknown" in aim.values(found(lux=None, sideways=None), FAR, 225, "en")


def test_every_analysis_is_at_the_longest_zoom_unless_the_sheet_is_out_of_view() -> None:
    answers = iter([None, found(y=-270.0), found(x=60.0), None, None, found()])
    zooms: list[float] = []
    said: list[str] = []
    waits: list[int] = []

    def analyse(zoom: float) -> aim.Analysis | None:
        zooms.append(zoom)
        return next(answers)

    result = aim.line_up(analyse, lambda: waits.append(1), said.append, (28, 225), FAR, "en")
    assert result == found()
    assert zooms == [225, 28, 225, 225, 28, 225]
    assert len(waits) == 3
    assert "Tilt the phone up by 7.0 degrees" in said[0]
    assert "Swivel the phone to the right by 1.6" in said[1]
    assert "cannot find the disc" in said[2]
    assert all("Distance: 221 cm" in said[at] for at in (0, 1, 3))


def test_gives_up_after_many_photos() -> None:
    assert aim.line_up(lambda _: None, lambda: None, lambda _: None, (28, 225), FAR, "fr") is None


def save(path: Path, light: Floats) -> Path:
    Image.fromarray(np.uint8(np.clip(light, 0, 1) ** (1 / 2.2) * 255)).convert("RGB").save(path, quality=95)
    return path


def test_photo_tells_where_the_disc_is_and_a_shadow(tmp_path: Path) -> None:
    # Without 100 columns on the left, the disc is 50 pixels, or 24 mm, left of the middle.
    light = 0.45 * Camera((1200, 1600)).photo((0.0, 0.0, FAR), 100, 0.6)[:, 100:]
    even = aim.aimed(save(tmp_path / "even.jpg", light), FAR, 100)
    assert even is not None
    assert even.x == pytest.approx(-24, abs=2)
    assert even.y == pytest.approx(0, abs=3)
    assert even.shade < 0.2
    light[:, :700] *= 0.4
    half = aim.aimed(save(tmp_path / "half.jpg", light), FAR, 100)
    assert half is not None
    assert half.shade > aim.SHADE
    assert aim.aimed(tmp_path / "even.jpg", FAR, 225) is None  # a sheet of the wrong size is something else


class Screen:
    """A phone that only knows its size and level."""

    def __init__(self, levels: list[str]) -> None:
        self.levels, self.taps, self.asked = levels, [], 0

    def __call__(self, *words: str, seconds: float = 0) -> str:
        match words:
            case ("adb", "shell", "wm", "size"):
                return "Physical size: 1440x3168\n"
            case ("adb", "shell", "dumpsys", "window"):
                return "  mCurrentFocus=Window{1 u0 camera.app/Main}\n"
            case ("adb", "shell", "input", "tap", x, y):
                self.taps.append((int(x), int(y)))
                return ""
            case ("adb", "shell", "dumpsys", "sensorservice"):
                self.asked += 1
                return self.levels[min(self.asked, len(self.levels)) - 1]
            case _:
                raise AssertionError(f"not allowed: {words}")


def sensor(tilt: float) -> str:
    x, z = -9.81 * np.cos(np.radians(tilt)), -9.81 * np.sin(np.radians(tilt))
    row = f"\n\t 1 (ts=1.5, wall=12:00:00.1) {x:.3f}, 0.000, {z:.3f}, "
    return f"gravity  Non-wakeup: last 10 events{row * 10}\nother"


def phone(tmp_path: Path, levels: list[str]) -> tuple[session.Phone, Screen]:
    screen = Screen(levels)
    device = session.Device(
        name="Phone", folder="phone", series="jpeg", how="phone", steps=[session.Step(225)], app="camera.app"
    )
    device.screen = [832, 0, 2752, 1440]
    return session.Phone(device, tmp_path, screen), screen


def test_focus_is_on_the_disc(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(session.time, "sleep", lambda _: None)
    one, screen = phone(tmp_path, [])
    one.zoom = 225
    one.focus()
    one.disc = (20.0, 0.0)  # 20 mm to the right, at 5.65 pixels for each
    one.focus()
    one.disc = (900.0, 0.0)  # out of view
    one.focus()
    assert screen.taps == [(720, 1375), (720, 1262), (720, 1375)]


def test_waits_until_the_phone_was_moved_and_is_still(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(session.time, "sleep", lambda _: None)
    one, screen = phone(tmp_path, [sensor(at) for at in (-6, -6, -6, -4, -2, 0, 1)])
    assert one.level() == pytest.approx((-6, 0), abs=0.05)
    one.wait()
    assert screen.asked == 12  # six readings after the last change
    assert one.level() == pytest.approx((1, 0), abs=0.05)


def at(shown: float, says: float, away: float = FAR, digital: float = 1.5, zoom: float = 34.8) -> aim.Analysis:
    """The Samsung lens of 6.5 mm, which shows 23.8 mm without digital zoom."""
    width = 43.27 * away / shown
    shot: Shot = {"seconds": 0.01, "aperture": 2.0, "iso": 400}
    one = Seen(Path("a.jpg"), "finished", 12, 8, says, shot, "", width, 0.0, 0.4, None, None, 6.5, digital)
    where = check.spot(one, one, zoom, FAR, 1.0, [check.Lens(6.5, 23.8, 1.0)])
    return aim.Analysis(aim.Aimed(0.0, 0.0, width, 0.0), where)


def test_a_rounded_focal_length_does_not_move_the_tripod() -> None:
    # 34 mm in the file and 35.7 on the chart looked like 2104 mm, and the voice asked to move back.
    assert aim.move(at(35.7, 34), FAR, 34.8) is None
    assert "Distance: 221 cm." in aim.values(at(35.7, 34), FAR, 34.8, "en")
    rough = at(35.7, 34, digital=0.0)
    assert aim.move(rough, FAR, 34.8) is None
    assert "Distance: about 210 cm, not certain." in aim.values(rough, FAR, 34.8, "en")
    assert "Distance : environ 210 cm, incertaine." in aim.values(rough, FAR, 34.8, "fr")


@pytest.mark.parametrize(
    ("one", "what", "much"),
    [
        (at(35.7, 34, away=2100), "back", 11),
        (at(35.7, 34, away=2320), "closer", 11),
        (at(35.7, 34, away=2000, digital=0.0), "back", 31),
        (at(35.7, 34, away=2500, digital=0.0), "closer", 17),
    ],
)
def test_a_wrong_distance_still_moves_the_tripod(one: aim.Analysis, what: str, much: float) -> None:
    todo = aim.move(one, FAR, 34.8)
    assert todo is not None
    assert todo.what == what
    assert todo.much == pytest.approx(much, abs=1)


def test_a_wrong_zoom_is_not_taken_for_a_wrong_distance() -> None:
    # The file says 27 mm at every zoom, and the chart shows 27.5 instead of 35.9.
    one = at(27.5, 27, digital=0.0, zoom=35.9)
    assert aim.move(one, FAR, 35.9) is None
    assert "Distance: unknown." in aim.values(one, FAR, 35.9, "en")
    assert "set the zoom" in check.wrong(one.spot, FAR, 35.9, None)[0]
