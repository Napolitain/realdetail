"""Runs a test plan: takes the photos of every step, checks each one at once, and can go on later.

The plan is a TOML file; `examples/plan.toml` explains it. Photos go to
FOLDER/camera/series/round-N/step/, so a step that has all its photos is not taken again.
"""

import json
import re
import shlex
import time
import tomllib
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field, fields
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Protocol, cast

import numpy as np

from realdetail import aim, burst, chart, check, faults, photos, profiles, settings, sharpness, stance, teardown
from realdetail.cameras import DIAGONAL
from realdetail.outside import Person, Problem, confirm, run
from realdetail.raw import load
from realdetail.shapes import Look, Unmeasured
from realdetail.stance import Seen

FOCUS = 1.5  # seconds for the camera to focus after a tap
OPENED = 3  # seconds for the camera app to start
CHOSEN = 0.5  # seconds after each touch that chooses the mode
TRIES = 3  # for one photo, before asking the person
ZOOM = 0.05  # how far the zoom of a photo may be from the plan
SOFTER = 0.75  # least edge sharpness, compared with the best photo of the step
WAITS = 60  # looks at the phone, 0.6 s apart, for the files of one photo
STEADY = 6  # looks without a change: a vivo replaces its quick first version after up to 2.6 s
CALM = 10  # the same for a single photo, whose looks are only 0.4 s apart
AROUND = 220  # mm around the disc of the middle sheet
MOVED = 0.25  # change of brightness that counts as something new in the view
TOLERANCE = {"light": 0.05, "distance": 0.01, "tilt": 1.0, "real": 0.03}
PHONE_PHOTOS = "/sdcard/DCIM"
KINDS = {str: "text", float: "a number", int: "a whole number", bool: "true or false", list: "a list"}


@dataclass
class Step:
    """One zoom step of a camera."""

    zoom: float
    taps: list[list[int]] = field(default_factory=list)  # [x, y], or a swipe: [x, y, to x, to y, milliseconds]
    ask: str = ""  # what the person has to do first, if the camera cannot do it by itself


@dataclass
class Device:
    """A camera of the plan. `how` is phone (adb), sony (cdb) or hand."""

    name: str
    folder: str
    how: str
    steps: list[Step]
    series: str = "finished"
    app: str = ""
    shutter: list[int] = field(default_factory=list)
    settings: list[str] = field(default_factory=list)
    reference: bool = False
    files: list[str] = field(default_factory=list)  # what each photo must give: raw, heif, jpeg
    bits: int = 0  # least bits for each colour of a HEIF
    screen: list[int] = field(default_factory=list)  # live picture in a turned screenshot: left, top, right, bottom
    turns: bool = False  # the screen turns with the phone: touches then use the same places as `screen`
    voice: str = ""  # en or fr: also speaks while the setup is calibrated
    keep: bool = False  # leave the photos on the phone, or save them on the card too
    match_model: str = ""  # part of the name of the model: only such a camera is used
    match_manufacturer: str = ""
    start: str = ""  # package/activity that opens the camera app
    setup: list[list[int]] = field(default_factory=list)  # taps for the right mode. Repeating them must be harmless
    ask: list[str] = field(default_factory=list)  # what the person has to do before anything else
    saves: str = burst.FOLDER  # where the phone puts its photos
    lenses: list[check.Lens] = field(default_factory=list)  # measured once, for an exact distance


@dataclass
class Plan:
    """What to photograph, how often, and where the photos go."""

    folder: Path
    cameras: list[Device]
    photos: int = 5
    rounds: int = 1
    distance: float = 2210
    paper: str = "a4"
    lux: float | None = None  # if given, a check stops when the light is very different


def filled[T: (Device, Step, check.Lens)](found: T, values: Mapping[str, object]) -> T:
    """Sets what a file says, or raises a Problem if a name or a kind of value is wrong."""
    known = {one.name for one in fields(found)}
    for name, value in values.items():
        if name not in known:
            raise Problem(f"`{name}` is not known for a camera, step or lens")
        kind = type(getattr(found, name))
        if not isinstance(value, (int, float) if kind is float else kind):
            raise Problem(f"`{name}` must be {KINDS[kind]}")
        setattr(found, name, value)
    return found


def tables(value: object) -> list[dict[str, object]]:
    """The steps or lenses in a file."""
    rows = value if isinstance(value, list) else []
    return [{str(key): one for key, one in row.items()} for row in rows if isinstance(row, dict)]


def picked(steps: list[Step], zooms: object) -> list[Step]:
    """Only the steps that a plan wants, or all if it does not say."""
    if zooms is None:
        return steps
    known: dict[object, Step] = {step.zoom: step for step in steps}
    wanted: list[object] = list(zooms) if isinstance(zooms, list) else [zooms]
    if lacking := [zoom for zoom in wanted if zoom not in known]:
        raise Problem(f"`zooms` names steps that the profile does not have: {lacking}")
    return [known[zoom] for zoom in wanted]


def measured(value: object) -> list[check.Lens]:
    """The measured lenses of a camera, or a Problem if one is not complete."""
    lenses = [filled(check.Lens(), one) for one in tables(value)]
    if not all(min(lens.glass, lens.shows, lens.digital) > 0 for lens in lenses):
        raise Problem("every lens needs its `glass`, `shows` and `digital`")
    return lenses


def device(values: Mapping[str, object], folder: Path = profiles.FOLDER) -> Device:
    """One camera of a plan. If it names a profile, its own values replace those of the profile."""
    values = dict(values)
    if name := values.pop("profile", ""):
        values = profiles.load(str(name), folder) | values
    if lacking := {"name", "folder", "how", "steps"} - values.keys():
        raise Problem(f"a camera has no {' and no '.join(f'`{one}`' for one in sorted(lacking))}")
    steps = [filled(Step(0.0), one) for one in tables(values.pop("steps"))]
    if not all(step.zoom > 0 for step in steps):
        raise Problem("every step needs its `zoom` in mm")
    steps = picked(steps, values.pop("zooms", None))
    # From the longest zoom to the widest: there it shows most if the camera points a little wrong.
    steps.sort(key=lambda step: -step.zoom)
    lenses = measured(values.pop("lenses", None))
    found = filled(Device("", "", "", steps, lenses=lenses), values)
    if why := mistake(found) or mistouch(found):
        raise Problem(f"{found.name}: {why}")
    return found


def mistake(device: Device) -> str:
    """What is wrong with a camera of a plan, or nothing."""
    if not device.steps:
        return "every camera needs at least one step"
    if device.how not in ("phone", "sony", "hand"):
        return "`how` must be phone, sony or hand"
    if device.how == "phone" and not device.app:
        return "`app` must name the camera app, so that nothing else is tapped"
    if not set(device.files) <= settings.KINDS.keys():
        return f"`files` can hold {', '.join(settings.KINDS)}"
    if Path(device.folder).name != device.folder or Path(device.series).name != device.series:
        return "`folder` and `series` must be plain names"
    return ""


def mistouch(device: Device) -> str:
    """What is wrong with how a phone is operated, or nothing."""
    touches = [*device.setup, *(tap for step in device.steps for tap in step.taps)]
    if any(len(touch) not in (2, 5) for touch in touches):
        return "a tap is [x, y], and a swipe [x, y, to x, to y, milliseconds]"
    if device.start and device.start.partition("/")[0] != device.app.partition("/")[0]:
        return "`start` must open the same app as `app`"
    if not f"{device.saves}/".startswith(teardown.ROOT) or ".." in Path(device.saves).parts:
        return f"`saves` must be a folder in {teardown.ROOT}"
    return ""


def read(path: Path) -> Plan:
    """The plan in a file, or a Problem that says what is wrong with it."""
    data = tomllib.loads(path.read_text())
    try:
        devices = [device(one) for one in data.pop("camera")]
        folder = Path(data.pop("folder")).expanduser()
        plan = Plan(folder=folder, cameras=devices, **data)
    except (KeyError, TypeError) as wrong:
        raise Problem(f"{path.name} is not a complete plan: {wrong}") from None
    if plan.photos < 1 or plan.rounds < 1 or plan.paper not in chart.PAPERS:
        raise Problem("`photos` and `rounds` must be at least 1, and `paper` one that realdetail prints")
    return plan


def erase(files: list[Path]) -> None:
    """Deletes photos here that were only a check."""
    for file in files:
        file.unlink(missing_ok=True)


class Shooter(Protocol):
    """Anything that takes photos: it gets ready for a step, and puts the files of one photo in a folder."""

    def prepare(self, step: Step) -> None: ...

    def shoot(self, folder: Path) -> list[Path]: ...

    def discard(self, files: list[Path], say: Callable[[str], None]) -> None: ...

    def finish(self, say: Callable[[str], None]) -> None: ...


class Phone:
    """An Android phone. Only its camera app is tapped. Of its photos, only those that this
    program took are ever removed, by the rules of teardown.py."""

    def __init__(self, device: Device, test: Path, adb: Callable[..., str] = run, distance: float = 2210) -> None:
        self.device, self.adb, self.distance, self.person = device, adb, distance, Person()
        self.zoom = 0.0  # of the step that is being taken
        self.tall = 0  # pixels of the longer side of the screen
        self.disc = (0.0, 0.0)  # mm of the disc from the middle of a photo, found by the calibration
        self.folders = [test, *(test.with_name(test.name + end) for end in ("-not-used", "-reference", "-check"))]
        self.ledger = test / device.folder / "copied-from-phone.jsonl"

    def in_front(self) -> bool:
        """Whether the camera app is in front, and not another app or the lock screen."""
        windows = self.adb("adb", "shell", "dumpsys", "window")
        return any("mCurrentFocus" in line and self.device.app in line for line in windows.splitlines())

    def tap(self, *touch: int) -> None:
        """Taps or swipes in the camera app, and nothing if another app or the lock screen is in front."""
        if not self.in_front():
            raise Problem(f"open the camera app on {self.device.name}, and keep the screen on")
        self.adb("adb", "shell", "input", *burst.gesture(touch).split())

    def open(self) -> None:
        """Opens the camera app in the right mode, if the plan says how."""
        if self.device.start and not self.in_front():
            self.adb("adb", "shell", "am", "start", "-n", self.device.start)
            time.sleep(OPENED)
        for touch in self.device.setup:
            self.tap(*touch)
            time.sleep(CHOSEN)

    def listed(self) -> dict[str, tuple[int, int]]:
        """Size and time of all photos, by path. Hidden folders only hold unfinished ones on some phones."""
        found = self.adb(
            "adb", "shell", f"find {PHONE_PHOTOS} -type f -not -path '*/.*' -exec stat -c '%s %Y %n' {{}} +"
        )
        lines = [line.split(" ", 2) for line in found.splitlines()]
        kinds = photos.RAW | photos.FINISHED
        return {
            parts[2]: (int(parts[0]), int(parts[1]))
            for parts in lines
            if len(parts) == 3 and Path(parts[2]).suffix.lower() in kinds
        }

    def spot(self, zoom: float) -> tuple[int, int]:
        """Where to touch the screen to focus on the disc, or on the middle before the disc is known."""
        left, top, right, bottom = self.device.screen
        x, y = (left + right) / 2, (top + bottom) / 2
        dense = float(np.hypot(right - left, bottom - top)) / (DIAGONAL * self.distance / zoom)
        across, down = x + self.disc[0] * dense, y + self.disc[1] * dense
        if left < across < right and top < down < bottom:
            x, y = across, down
        if self.device.turns:
            return round(x), round(y)
        if not self.tall:
            self.tall = max(int(side) for side in re.findall(r"\d+", self.adb("adb", "shell", "wm", "size"))[-2:])
        return round(y), self.tall - 1 - round(x)  # `screen` is turned, and touches are upright

    def focus(self) -> None:
        """Taps the disc of the middle sheet."""
        if self.device.screen:
            self.tap(*self.spot(self.zoom))
            time.sleep(FOCUS)

    def shoot_all(
        self, wanted: list[tuple[Path, Step, int]], careful: bool
    ) -> tuple[list[tuple[Path, list[Path]]], str]:
        """Takes many photos in one go, for each folder a number at one zoom, and then copies all.

        If `careful`, each photo waits until the one before is saved. Returns the folder and files of
        each photo, and why it stopped early.
        """
        series = [
            burst.Series(str(at), step.taps, self.spot(step.zoom), count) for at, (_, step, count) in enumerate(wanted)
        ]
        before, zone = self.listed(), self.clock()[1]
        script = burst.script(self.device.app, self.device.shutter, series, careful, self.device.saves)
        answer = self.adb("adb", "shell", script, seconds=900)
        taken_now, why = burst.shots(answer)
        new = self.finished(before)
        groups: list[tuple[Path, dict[str, tuple[int, int]], burst.Shot]] = []
        stems: set[str] = set()
        for shot in taken_now:
            stem = Path(shot.file).stem
            if stem in stems:
                continue
            stems.add(stem)
            about = {path: value for path, value in new.items() if Path(path).stem == stem}
            if about:
                folder = wanted[int(shot.name)][0]
                groups.append((folder, about, shot))
        return self.copied_all(groups, zone), why

    def finished(self, before: dict[str, tuple[int, int]]) -> dict[str, tuple[int, int]]:
        """All new photos, once none of them has changed for some seconds."""
        last, same = None, 0
        for _ in range(WAITS):
            new = {path: about for path, about in self.listed().items() if path not in before and about[0]}
            same = same + 1 if new == last else 0
            if same >= STEADY:
                break
            last = new
            time.sleep(0.5)
        return last or {}

    def copied_all(
        self, groups: list[tuple[Path, dict[str, tuple[int, int]], burst.Shot]], zone: str
    ) -> list[tuple[Path, list[Path]]]:
        """Copies all photos at once, compares both copies, and writes down what was copied."""
        if not groups:
            return []
        paths = [path for _, about, _ in groups for path in about]
        words = " ".join(shlex.quote(path) for path in paths)
        there = {
            line.split(maxsplit=1)[1].strip(): line.split(maxsplit=1)[0]
            for line in self.adb("adb", "shell", f"sha256sum {words}").splitlines()
        }
        serial = self.serial()
        first = max((entry.shot for entry in teardown.read(self.ledger)), default=0) + 1
        entries: list[teardown.Copied] = []
        done: list[tuple[Path, list[Path]]] = []
        with TemporaryDirectory(dir=groups[0][0]) as staging:
            self.adb("adb", "pull", "-a", *paths, staging, seconds=600)
            for number, (folder, about, shot) in enumerate(groups, first):
                files = []
                for path, (size, modified) in about.items():
                    file = folder / Path(path).name
                    if file.exists():
                        raise Problem(f"{file} is already there, and is not replaced")
                    digest = teardown.digest(Path(staging) / file.name)
                    if digest != there.get(path):
                        raise Problem(f"{file.name} was not copied correctly: check the cable, and start again")
                    (Path(staging) / file.name).rename(file)
                    files.append(file)
                    entries.append(
                        teardown.Copied(serial, number, path, size, modified, digest, shot.before, shot.after, zone)
                    )
                done.append((folder, files))
        teardown.write(self.ledger, entries)
        return done

    def wait(self) -> None:
        """Returns once the phone was moved and is still again, or after a while."""
        self.disc = (0.0, 0.0)  # where it should be after the movement
        start, last, still = self.level(), None, 0
        for _ in range(60):
            time.sleep(0.5)
            now = self.level()
            if now is None or start is None:
                continue
            moved = max(abs(a - b) for a, b in zip(now, start, strict=True)) > 0.2
            still = still + 1 if last and max(abs(a - b) for a, b in zip(now, last, strict=True)) < 0.06 else 0
            last = now
            if still >= (5 if moved else 20):
                return

    def level(self) -> tuple[float, float] | None:
        """Tilt and level from the gravity sensor that the camera app already uses."""
        _, found, rest = self.adb("adb", "shell", "dumpsys", "sensorservice").partition("gravity  Non-wakeup: last")
        rows = [re.findall(r"-?\d+\.\d+(?=,)", line)[-3:] for line in rest.split("\n\t")[1:11]] if found else []
        known = [[float(value) for value in row] for row in rows if len(row) == 3]
        if not known:
            return None
        x, y, z = np.mean(known[-4:], axis=0)
        return float(np.degrees(np.arcsin(-z / np.sqrt(x * x + y * y + z * z)))), float(np.degrees(np.arctan2(-y, -x)))

    def clock(self) -> tuple[int, str]:
        """Seconds and time zone of the phone, whose clock may differ from the one here."""
        seconds, zone = self.adb("adb", "shell", "date '+%s %z'").split()
        return int(seconds), zone

    def serial(self) -> str:
        return self.adb("adb", "get-serialno").strip()

    def hashed(self, path: str) -> str:
        """SHA-256 of a file on the phone, read there and now."""
        return self.adb("adb", "shell", f"sha256sum {shlex.quote(path)}").split(maxsplit=1)[0]

    def delete(self, path: str) -> None:
        self.adb("adb", "shell", f"rm {shlex.quote(path)}")

    def prepare(self, step: Step) -> None:
        self.person.get_ready(step, step.ask)
        self.zoom = step.zoom
        for touch in step.taps:
            self.tap(*touch)
            time.sleep(1)

    def shoot(self, folder: Path) -> list[Path]:
        """Focuses on the middle sheet, takes one photo and copies its files once they are finished."""
        self.focus()
        before, last, same = self.listed(), {}, 0
        start, zone = self.clock()
        if self.device.shutter:
            self.tap(*self.device.shutter)
        else:
            self.adb("adb", "shell", "input", "keyevent", "25")
        for turn in range(WAITS):
            time.sleep(0.1)
            new = {path: about for path, about in self.listed().items() if path not in before and about[0]}
            # RAW files often come some seconds after the finished photo.
            complete = not settings.missing([Path(path) for path in new], self.device.files) or turn == WAITS - 1
            same = same + 1 if new and new == last else 0
            if same >= CALM and complete:
                return self.copied(new, folder, start, zone)
            last = new
        raise Problem(f"{self.device.name} took no photo")

    def copied(self, new: dict[str, tuple[int, int]], folder: Path, start: int, zone: str) -> list[Path]:
        """Copies the files of one shot, compares both copies, and writes down what was copied."""
        end, serial = self.clock()[0], self.serial()
        shot = max((entry.shot for entry in teardown.read(self.ledger)), default=0) + 1
        entries: list[teardown.Copied] = []
        files: list[Path] = []
        for path, (size, modified) in new.items():
            file = folder / Path(path).name
            if file.exists():
                raise Problem(f"{file} is already there, and is not replaced")
            self.adb("adb", "pull", "-a", path, str(file))
            digest = teardown.digest(file)
            if digest != self.hashed(path):
                file.unlink()
                raise Problem(f"{Path(path).name} was not copied correctly: check the cable, and start again")
            entries.append(teardown.Copied(serial, shot, path, size, modified, digest, start, end, zone))
            files.append(file)
        teardown.write(self.ledger, entries)
        return files

    def remove(self, say: Callable[[str], None], names: set[str] | None = None) -> int:
        """Removes photos of this test from the phone, all or some, if the computer has identical copies."""
        serial = self.serial()
        entries = [entry for entry in teardown.read(self.ledger) if entry.phone == serial]
        some = {entry.path for entry in entries if names is None or Path(entry.path).name in names}
        count, stay = teardown.remove(entries, self.folders, self.listed, self.hashed, self.delete, some)
        for path, why in stay.items():
            say(f"{self.device.name}: {path} stays, because {why}")
        return count

    def discard(self, files: list[Path], say: Callable[[str], None]) -> None:
        """Removes a photo that was only a check, on the phone and then here. `keep` is for the test's photos."""
        self.remove(say, {file.name for file in files})
        erase(files)

    def finish(self, say: Callable[[str], None]) -> None:
        """Removes the photos of this test from the phone, if the computer has identical copies."""
        if self.device.keep:
            say(f"{self.device.name}: its photos stay on it, as the plan says")
            return
        count = self.remove(say)
        say(f"{self.device.name}: removed {count} files of this test from it, after comparing them with the copies")


class Sony:
    """A camera reached only through cdb, which puts all settings back after each photo."""

    def __init__(self, device: Device, cdb: Callable[..., str] = run) -> None:
        self.device, self.cdb, self.person = device, cdb, Person()

    def prepare(self, step: Step) -> None:
        """The zoom ring needs a hand."""
        self.person.get_ready(step, step.ask)

    def shoot(self, folder: Path) -> list[Path]:
        before = set(folder.iterdir())
        words = ["cdb", "shoot", str(folder), "--count", "1"]
        if not self.device.keep:
            words.append("--only-computer")
        self.cdb(*words, *(["--with", *self.device.settings] if self.device.settings else []))
        return sorted(set(folder.iterdir()) - before)

    def discard(self, files: list[Path], say: Callable[[str], None]) -> None:
        erase(files)

    def finish(self, say: Callable[[str], None]) -> None:
        """Nothing to remove: photos were not saved on the card, where cdb never deletes."""
        where = "are also on its card, as the plan says" if self.device.keep else "were saved only on this computer"
        say(f"{self.device.name}: its photos {where}")


class Hand:
    """Any other camera: the person takes the photos and copies them into the folder."""

    def __init__(self, device: Device) -> None:
        self.device = device

    def prepare(self, step: Step) -> None:
        """Nothing to do from here."""

    def shoot(self, folder: Path) -> list[Path]:
        raise Problem(f"take the photos with {self.device.name} and copy them to {folder}")

    def discard(self, files: list[Path], say: Callable[[str], None]) -> None:
        """Nothing: every photo here was copied by the person, for the test."""

    def finish(self, say: Callable[[str], None]) -> None:
        """Nothing: this program cannot reach the camera."""
        say(f"{self.device.name}: its photos are still on it")


def reach(plan: Plan, device: Device) -> Shooter:
    """The camera of a plan. If the plan names its model, no other one is used."""
    if device.how == "hand":
        return Hand(device)
    ask = profiles.reached(device.how, device.match_model, device.match_manufacturer) if device.match_model else run
    if device.how == "sony":
        return Sony(device, ask)
    return Phone(device, plan.folder, ask, plan.distance / chart.PAPERS[plan.paper].size)


def begin(device: Device, camera: Shooter) -> None:
    """Opens the camera app, and has the person do what the camera cannot do by itself."""
    if isinstance(camera, Phone):
        camera.open()
    for text in device.ask:
        Person().must(f"{device.name}: {text}")


def look(path: Path) -> Look:
    """A quick check of one photo: where the chart is, how sharp and light it is, and a tiny copy."""
    frame = load(path) if path.suffix.lower() in photos.RAW else photos.finished(path)
    middle = chart.locate_middle(faults.planes(frame)[1])
    if middle is None:
        raise Problem("the middle sheet was not found")
    corner, scale, along = sharpness.layout(frame, middle)
    sides = sharpness.measure(frame, middle, 1).get("centre")
    height, width = (side // 40 * 40 for side in frame.shape)
    tiny = np.asarray(frame[:height, :width]).reshape(40, height // 40, 40, width // 40).mean((1, 3))
    return {
        "seen": float(np.hypot(*frame.shape)) / scale,
        "tilt": float(np.degrees(np.arctan2(along[1], along[0]))),
        "sharp": faults.level(sides) if sides is not None else None,
        "light": float(np.median(faults.paper(frame, corner["centre"], scale))),
        "tiny": tiny / np.median(tiny),
    }


def changed(one: Look, other: Look) -> float:
    """The largest change between two photos in a quarter of the area around the middle sheet. Further
    out, moving shadows of trees and people beside the chart do not spoil a photo."""
    reach = max(2, min(20, round(40 * AROUND / (0.8 * one["seen"]))))
    near = (one["tiny"] - other["tiny"])[20 - reach : 20 + reach, 20 - reach : 20 + reach]
    return float(np.abs(near.reshape(2, reach, 2, reach).mean((1, 3))).max())


def wrong(one: Look, others: Sequence[Look], zoom: float, distance: float) -> str:
    """Why a photo should be taken again, or nothing."""
    taken = DIAGONAL * distance / one["seen"]
    if abs(taken / zoom - 1) > ZOOM:
        return f"it was taken at {taken:.0f} mm instead of {zoom:g} mm"
    if one["light"] > 0.95:
        return "the paper is too bright"
    best = max((other["sharp"] or 0.0 for other in others), default=0.0)
    if 0 < (one["sharp"] or 0.0) < SOFTER * best:
        return "it is blurred"
    if others and changed(one, others[0]) > MOVED:
        return "something moved into the view, or the camera moved"
    return ""


def checked(files: list[Path]) -> Path | None:
    """The file of a photo to look at: the finished one, which is the quickest to read."""
    ready = [file for file in files if file.suffix.lower() in photos.RAW | photos.FINISHED]
    return min(ready, key=lambda file: file.suffix.lower() in photos.RAW, default=None)


def shots(folder: Path) -> list[list[Path]]:
    """The files of each photo in a folder."""
    by: dict[str, list[Path]] = {}
    for file in sorted(folder.iterdir()):
        if file.is_file():
            by.setdefault(file.stem, []).append(file)
    return [files for files in by.values() if checked(files) is not None]


def taken(folder: Path) -> list[Path]:
    """One file for each photo in a folder."""
    return [file for files in shots(folder) if (file := checked(files)) is not None]


def set_aside(plan: Plan, device: Device, folder: Path, files: list[Path]) -> None:
    """Moves a bad photo out of the test, without deleting it."""
    aside = plan.folder.with_name(plan.folder.name + "-not-used") / device.folder / folder.parent.name / folder.name
    aside.mkdir(parents=True, exist_ok=True)
    for bad in files:
        if (aside / bad.name).exists():
            raise Problem(f"{aside / bad.name} is already there, and is not replaced")
        bad.rename(aside / bad.name)


def kept(file: Path) -> Look:
    """The quick check of a photo from an earlier run."""
    try:
        return look(file)
    except Problem as problem:
        raise Problem(f"{file}: {problem}. Move it away and start again") from None


def judged(file: Path | None, good: Sequence[Look], zoom: float, distance: float) -> tuple[Look | None, str]:
    """The quick check of a new photo, and why it should be taken again, or nothing."""
    if file is None:
        return None, "no photo was saved"
    try:
        one = look(file)
    except Problem as problem:
        return None, str(problem)
    return one, wrong(one, good, zoom, distance)


def photograph(
    plan: Plan, device: Device, step: Step, folder: Path, camera: Shooter, say: Callable[[str], None]
) -> None:
    """Takes the photos of one step that are still missing. Bad ones are set aside, not deleted."""
    folder.mkdir(parents=True, exist_ok=True)
    distance = plan.distance / chart.PAPERS[plan.paper].size
    for files in shots(folder):
        if why := settings.problem(files, device.files, device.bits):
            raise Problem(f"{files[0]}: {device.name} is not set up for the plan: {why}")
    good = [kept(file) for file in taken(folder)]
    if len(good) >= plan.photos:
        return
    camera.prepare(step)
    failed = 0
    while len(good) < plan.photos:
        files = camera.shoot(folder)
        if why := settings.problem(files, device.files, device.bits):
            set_aside(plan, device, folder, files)
            raise Problem(f"{device.name} is not set up for the plan: {why}")
        file = checked(files)
        one, why = judged(file, good, step.zoom, distance)
        if one is not None and not why:
            good.append(one)
            failed = 0
            say(f"{device.name} {step.zoom:g} mm: photo {len(good)} of {plan.photos}")
            continue
        set_aside(plan, device, folder, files)
        failed += 1
        say(f"{device.name} {step.zoom:g} mm: again, because {why}")
        if failed == TRIES:
            raise Problem(f"{device.name} at {step.zoom:g} mm failed {TRIES} times: {why}")


def batches(wanted: Sequence[tuple[Path, Step, int]]) -> list[list[tuple[Path, Step, int]]]:
    """What can be taken without the person: a new batch starts at each step that needs a hand."""
    found: list[list[tuple[Path, Step, int]]] = []
    for one in wanted:
        if not found or one[1].ask:
            found.append([])
        found[-1].append(one)
    return found


def photograph_all(plan: Plan, device: Device, camera: Phone, say: Callable[[str], None]) -> None:
    """Takes all missing photos in one go, and checks them quickly afterwards. Only bad ones are taken again."""
    distance = plan.distance / chart.PAPERS[plan.paper].size
    steps = [(place(plan, device, number, step), step) for number in range(1, plan.rounds + 1) for step in device.steps]
    for folder, _ in steps:
        folder.mkdir(parents=True, exist_ok=True)
    careful = False
    for _ in range(TRIES + 2):
        wanted = [(folder, step, lack) for folder, step in steps if (lack := plan.photos - len(taken(folder))) > 0]
        if not wanted:
            return
        say(f"{device.name}: taking {sum(lack for _, _, lack in wanted)} photos in one go")
        began = time.monotonic()
        done, why = [], ""
        for batch in batches(wanted):
            camera.person.get_ready(batch[0][1], batch[0][1].ask)
            some, why = camera.shoot_all(batch, careful)
            camera.person.at = batch[-1][1]
            done += some
            if why:
                break
        say(f"{device.name}: {len(done)} photos taken and copied in {time.monotonic() - began:.0f} s")
        bad, hurried = review(plan, device, [(folder, step) for folder, step, _ in wanted], distance, say)
        say(f"{device.name}: checked, {bad} to take again")
        if hurried and not careful:
            careful = True
            say(f"{device.name}: it skipped the processing of {hurried} photos, so waiting for each to be saved")
        if why:
            raise Problem(f"{device.name}: {why}. Start again to go on")
    raise Problem(f"{device.name}: some photos stay bad after several tries")


def glance(file: Path | None) -> Look | str:
    """The quick check of one photo, or what is wrong with it."""
    if file is None:
        return "no photo was saved"
    try:
        return look(file)
    except Problem as problem:
        return str(problem)


def size(files: list[Path]) -> int:
    """Bytes of the finished photo, or of RAW without one."""
    file = checked(files)
    return file.stat().st_size if file is not None else 0


def review(
    plan: Plan, device: Device, steps: list[tuple[Path, Step]], distance: float, say: Callable[[str], None]
) -> tuple[int, int]:
    """Checks the photos of some steps, several at once, and sets bad ones aside. Returns how
    many, and how many of them the phone did not process."""
    photos_of = [(folder, step, files) for folder, step in steps for files in shots(folder)]
    with ProcessPoolExecutor(max_workers=4) as pool:
        looks = list(pool.map(glance, [checked(files) for _, _, files in photos_of]))
    good: dict[Path, list[Look]] = {}
    bad = hurried = 0
    usual = {
        folder: float(np.median([size(files) for at, _, files in photos_of if at == folder] or [0]))
        for folder, _ in steps
    }
    for (folder, step, files), one in zip(photos_of, looks, strict=True):
        if why := settings.problem(files, device.files, device.bits):
            raise Problem(f"{files[0]}: {device.name} is not set up for the plan: {why}")
        why = one if isinstance(one, str) else wrong(one, good.get(folder, []), step.zoom, distance)
        if size(files) < usual[folder] / 2:
            why = "the phone saved only its quick version"
            hurried += 1
        if isinstance(one, str) or why:
            set_aside(plan, device, folder, files)
            say(f"{device.name} {step.zoom:g} mm: again, because {why}")
            bad += 1
        else:
            good.setdefault(folder, []).append(one)
    return bad, hurried


def place(plan: Plan, device: Device, number: int, step: Step) -> Path:
    """The folder for one step in one round."""
    return plan.folder / device.folder / device.series / f"round-{number}" / f"{step.zoom:g}"


def missing(plan: Plan, device: Device) -> bool:
    """Whether any photo of a camera is still to be taken."""
    folders = [place(plan, device, number, step) for number in range(1, plan.rounds + 1) for step in device.steps]
    return any(not folder.exists() or len(taken(folder)) < plan.photos for folder in folders)


def analyse(plan: Plan, device: Device, camera: Phone, zoom: float, say: Callable[[str], None]) -> aim.Analysis | None:
    """Takes one photo, reads angle, distance and light from it, and deletes it again."""
    folder = plan.folder.with_name(plan.folder.name + "-check") / device.folder
    folder.mkdir(parents=True, exist_ok=True)
    camera.prepare(next(step for step in device.steps if step.zoom == zoom))
    files = camera.shoot(folder)
    try:
        both, file = seen_in(files), checked(files)
        where = aim.aimed(file, camera.distance, zoom) if file is not None and both is not None else None
    finally:
        camera.discard(files, say)
    if both is None or where is None:
        return None
    camera.disc = (where.x, where.y)
    return aim.Analysis(where, check.spot(*both, zoom, plan.distance, chart.PAPERS[plan.paper].size, device.lenses))


def calibrate(plan: Plan, device: Device, camera: Shooter, say: Callable[[str], None]) -> None:
    """Guides the person with photos at the longest zoom until the phone stands right, before the check."""
    if not isinstance(camera, Phone) or not device.screen:
        return
    language, tell = device.voice or "en", aim.speaker(device.voice, say)
    longest = device.steps[0].zoom
    wide = min((step.zoom for step in device.steps), key=lambda zoom: abs(zoom - 28))
    if any(step.ask for step in device.steps if step.zoom in (wide, longest)):
        wide = longest  # Nobody should have to zoom by hand for each photo.
    tell(aim.TEXTS[language]["start"])

    def photo(zoom: float) -> aim.Analysis | None:
        return analyse(plan, device, camera, zoom, say)

    if aim.line_up(photo, camera.wait, tell, (wide, longest), camera.distance, language) is None:
        raise Problem(f"{device.name}: the calibration took too long. Start again")
    tell(aim.TEXTS[language]["done"])


def try_out(plan: Plan, device: Device, camera: Shooter, say: Callable[[str], None]) -> list[Path]:
    """One photo at the longest zoom that is only a check, or one that the person already took by hand."""
    step = device.steps[0]
    if device.how == "hand":
        folder = place(plan, device, 1, step)
        return next(iter(shots(folder)), []) if folder.exists() else []
    folder = plan.folder.with_name(plan.folder.name + "-check") / device.folder
    folder.mkdir(parents=True, exist_ok=True)
    camera.prepare(step)
    say(f"{device.name}: one photo at {step.zoom:g} mm to check the setup. It is deleted again")
    return camera.shoot(folder)


def seen_in(files: list[Path]) -> tuple[Seen, Seen] | None:
    """What a shot tells: from its finished photo, and from its RAW file for the light if there is one."""
    ready = [file for file in files if file.suffix.lower() in photos.RAW | photos.FINISHED]
    ready.sort(key=lambda file: file.suffix.lower() in photos.RAW)
    known = [one for one in map(stance.look, ready) if one is not None]
    return (known[0], known[-1]) if known else None


def examined(
    plan: Plan,
    device: Device,
    camera: Shooter,
    say: Callable[[str], None],
    show: Callable[[tuple[Seen, Seen], check.Spot], None],
) -> tuple[check.Spot | None, str, bool]:
    """Where the camera stands, what to put right, and whether the person may choose to go on anyway."""
    files = try_out(plan, device, camera, say)
    if not files:
        return None, "", True
    try:
        why = settings.problem(files, device.files, device.bits)
        both = seen_in(files)
    finally:
        camera.discard(files, say)
    zoom = device.steps[0].zoom
    if why:
        return None, f"it is not set up for the plan: {why}", False
    if both is None:
        return None, f"the middle sheet was not found at {zoom:g} mm: point the camera at it", False
    here = check.spot(*both, zoom, plan.distance, chart.PAPERS[plan.paper].size, device.lenses)
    show(both, here)
    return here, "; ".join(check.wrong(here, plan.distance, zoom, plan.lux)), True


def examine(
    plan: Plan,
    device: Device,
    camera: Shooter,
    say: Callable[[str], None],
    anyway: bool,
    show: Callable[[tuple[Seen, Seen], check.Spot], None] | None = None,
    once: bool = False,
) -> check.Spot | None:
    """Checks distance, angle and light with one photo at the longest zoom, and says what it found.

    If something should be put right, it waits for the person and checks again, until all is right. It
    stops instead if nobody is at the keyboard, or if `once`, and goes on if `anyway`.
    """

    def announce(_: tuple[Seen, Seen], here: check.Spot) -> None:
        for line in check.announced(here, plan.distance, device.steps[0].zoom):
            say(f"{device.name}: {line}")

    while True:
        here, found, optional = examined(plan, device, camera, say, show or announce)
        if not found:
            return here
        if optional and anyway:
            say(f"{device.name}: going on, although {found}")
            return here
        # Photos taken by hand are already here, and would only be read again.
        if once or device.how == "hand" or not confirm(f"{device.name}: {found}."):
            raise Problem(f"{device.name}: {found}. Start again after that{', or use --anyway' if optional else ''}")


def remember(plan: Plan, device: Device, here: check.Spot, say: Callable[[str], None]) -> None:
    """Compares the place of a camera with its first check, which becomes the one to compare with."""
    first = plan.folder.with_name(plan.folder.name + "-reference") / "checks.json"
    for change in check.remembered(first, f"{device.folder} {device.series} {device.steps[0].zoom:g}", here):
        say(f"{device.name}: compared with its first check: {change}")


def reference(plan: Plan, device: Device, camera: Shooter, name: str) -> list[str]:
    """Compares one photo of the reference camera with the first session. Returns what is different."""
    folder = plan.folder.with_name(plan.folder.name + "-reference") / name
    folder.mkdir(parents=True, exist_ok=True)
    file = checked(taken(folder) or camera.shoot(folder))
    if file is None:
        raise Problem("the reference camera saved no photo")
    seen, whole = look(file), photos.measure(file)
    if isinstance(whole, Unmeasured):
        raise Problem(f"the reference photo cannot be measured: {whole.problem}")
    real = whole["values"].get("real") or 0.0
    if not real:
        raise Problem(f"the reference photo cannot be measured: {whole.get('problem', 'the dots are not clear')}")
    now = {"light": seen["light"], "distance": 1 / seen["seen"], "tilt": seen["tilt"], "real": real}
    kept = folder.parent / "reference.json"
    if not kept.exists():
        kept.write_text(json.dumps(now, indent=4) + "\n")
        return []
    return differences(now, cast("dict[str, float]", json.loads(kept.read_text())))


def differences(now: dict[str, float], first: dict[str, float]) -> list[str]:
    """What is further from the first session than allowed."""
    found = []
    for name, allowed in TOLERANCE.items():
        if name == "tilt":
            if abs(now[name] - first[name]) > allowed:
                found.append(f"tilt: {now[name] - first[name]:+.1f} degrees (up to {allowed:g} allowed)")
        elif abs(now[name] / first[name] - 1) > allowed:
            found.append(f"{name}: {100 * (now[name] / first[name] - 1):+.1f}% (up to {100 * allowed:g}% allowed)")
    return found


def serve(plan: Plan, device: Device, camera: Shooter, say: Callable[[str], None], anyway: bool) -> None:
    """Checks the setup, takes everything that is missing with one camera, and tidies up."""
    if better := settings.advice(device.files, device.bits):
        say(f"{device.name}: {better}")
    lacking = missing(plan, device)
    if lacking or device.reference:
        begin(device, camera)
    if lacking:
        calibrate(plan, device, camera, say)
        if here := examine(plan, device, camera, say, anyway):
            remember(plan, device, here, say)
    if device.reference:
        say(f"{device.name}: checking light, distance and sharpness")
        if different := reference(plan, device, camera, time.strftime("%Y-%m-%d-%H%M%S")):
            raise Problem("the setup differs from the first session. " + "; ".join(different))
        say("The setup is the same as in the first session.")
    if isinstance(camera, Phone) and device.screen:
        photograph_all(plan, device, camera, say)
        camera.finish(say)
        say(f"{device.name}: done, you can take it off the tripod")
        return
    for number in range(1, plan.rounds + 1):
        for step in device.steps:
            photograph(plan, device, step, place(plan, device, number, step), camera, say)
    camera.finish(say)
    say(f"{device.name}: done, you can take it off the tripod")


def go(
    plan: Plan,
    only: str = "",
    say: Callable[[str], None] = print,
    connect: Callable[[Plan, Device], Shooter] = reach,
    anyway: bool = False,
) -> None:
    """Takes everything that is missing, for all cameras or `only` one. Rounds come one after the other.

    If any photo is missing, a check of the setup comes first. Unless the setup is fine, it stops there,
    except with `anyway`. The photos of the test leave a phone only once all are taken and copied.
    """
    chosen = [device for device in plan.cameras if only in ("", device.folder)]
    if not chosen:
        raise Problem(f"no camera of the plan has the folder {only}")
    for device in chosen:
        try:
            serve(plan, device, connect(plan, device), say, anyway)
        except teardown.Doubt as doubt:
            raise Problem(f"{device.name}: stopped removing photos, because {doubt}") from None
