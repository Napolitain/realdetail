"""Runs a test plan: takes the photos of every step, checks each one at once, and can go on later.

The plan is a TOML file; `examples/plan.toml` explains it. Photos go to
FOLDER/camera/series/round-N/step/, so a step that has all its photos is not taken again.
"""

import json
import subprocess
import time
import tomllib
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, cast

import numpy as np

from realdetail import chart, faults, photos, sharpness
from realdetail.cameras import DIAGONAL
from realdetail.raw import load
from realdetail.shapes import Look, Unmeasured

TRIES = 3  # for one photo, before asking the person
ZOOM = 0.05  # how far the zoom of a photo may be from the plan
SOFTER = 0.75  # least edge sharpness, compared with the best photo of the step
MOVED = 0.25  # change of brightness that counts as something new in the view
TOLERANCE = {"light": 0.05, "distance": 0.01, "tilt": 1.0, "real": 0.03}
PHONE_PHOTOS = "/sdcard/DCIM"


class Problem(Exception):
    """Something the person has to solve."""


@dataclass
class Step:
    """One zoom step of a camera."""

    zoom: float
    taps: list[list[int]] = field(default_factory=list)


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


@dataclass
class Plan:
    """What to photograph, how often, and where the photos go."""

    folder: Path
    cameras: list[Device]
    photos: int = 5
    rounds: int = 2
    distance: float = 2210
    paper: str = "a4"


def read(path: Path) -> Plan:
    """The plan in a file, or a Problem that says what is wrong with it."""
    data = tomllib.loads(path.read_text())
    try:
        devices = [Device(**one | {"steps": [Step(**step) for step in one["steps"]]}) for one in data.pop("camera")]
        folder = Path(data.pop("folder")).expanduser()
        plan = Plan(folder=folder, cameras=devices, **data)
    except (KeyError, TypeError) as wrong:
        raise Problem(f"{path.name} is not a complete plan: {wrong}") from None
    for device in devices:
        if device.how not in ("phone", "sony", "hand"):
            raise Problem(f"{device.name}: `how` must be phone, sony or hand")
        if device.how == "phone" and not device.app:
            raise Problem(f"{device.name}: `app` must name the camera app, so that nothing else is tapped")
        if Path(device.folder).name != device.folder or Path(device.series).name != device.series:
            raise Problem(f"{device.name}: `folder` and `series` must be plain names")
    if plan.photos < 1 or plan.rounds < 1 or plan.paper not in chart.PAPERS:
        raise Problem("`photos` and `rounds` must be at least 1, and `paper` one that realdetail prints")
    return plan


def run(*words: str, seconds: float = 120) -> str:
    """The answer of another program."""
    try:
        done = subprocess.run(words, capture_output=True, text=True, timeout=seconds, check=False)
    except FileNotFoundError:
        raise Problem(f"{words[0]} is not installed") from None
    except subprocess.TimeoutExpired:
        raise Problem(f"{words[0]} does not answer: check the cable, and unlock the device") from None
    if done.returncode:
        raise Problem(f"{words[0]}: {(done.stderr or done.stdout).strip()}")
    return done.stdout


class Shooter(Protocol):
    """Anything that takes photos: it gets ready for a step, and puts the files of one photo in a folder."""

    def prepare(self, step: Step) -> None: ...

    def shoot(self, folder: Path) -> list[Path]: ...


class Phone:
    """An Android phone. Only its camera app is tapped, and photos are only listed and copied."""

    def __init__(self, device: Device, adb: Callable[..., str] = run) -> None:
        self.device, self.adb = device, adb

    def tap(self, x: int, y: int) -> None:
        """Taps the camera app, and nothing if another app or the lock screen is in front."""
        front = self.adb("adb", "shell", "dumpsys", "window")
        if not any("mCurrentFocus" in line and self.device.app in line for line in front.splitlines()):
            raise Problem(f"open the camera app on {self.device.name}, and keep the screen on")
        self.adb("adb", "shell", "input", "tap", str(x), str(y))

    def listed(self) -> dict[str, int]:
        """Sizes of all photos, by path."""
        found = self.adb("adb", "shell", f"find {PHONE_PHOTOS} -type f -exec stat -c '%s %n' {{}} +")
        lines = [line.split(" ", 1) for line in found.splitlines()]
        kinds = photos.RAW | photos.FINISHED
        return {
            parts[1]: int(parts[0]) for parts in lines if len(parts) == 2 and Path(parts[1]).suffix.lower() in kinds
        }

    def prepare(self, step: Step) -> None:
        for x, y in step.taps:
            self.tap(x, y)
            time.sleep(1)

    def shoot(self, folder: Path) -> list[Path]:
        """Takes one photo and copies its files once the phone has finished writing them."""
        before, last = self.listed(), {}
        if self.device.shutter:
            self.tap(*self.device.shutter)
        else:
            self.adb("adb", "shell", "input", "keyevent", "25")
        for _ in range(40):
            time.sleep(0.7)
            new = {path: size for path, size in self.listed().items() if path not in before and size}
            if new and new == last:
                for path in new:
                    self.adb("adb", "pull", "-a", path, str(folder / Path(path).name))
                return [folder / Path(path).name for path in new]
            last = new
        raise Problem(f"{self.device.name} took no photo")


class Sony:
    """A camera reached only through cdb, which puts all settings back after each photo."""

    def __init__(self, device: Device, cdb: Callable[..., str] = run) -> None:
        self.device, self.cdb = device, cdb

    def prepare(self, step: Step) -> None:
        """The zoom ring needs a hand."""

    def shoot(self, folder: Path) -> list[Path]:
        before = set(folder.iterdir())
        words = ["cdb", "shoot", str(folder), "--count", "1"]
        self.cdb(*words, *(["--with", *self.device.settings] if self.device.settings else []))
        return sorted(set(folder.iterdir()) - before)


class Hand:
    """Any other camera: the person takes the photos and copies them into the folder."""

    def __init__(self, device: Device) -> None:
        self.device = device

    def prepare(self, step: Step) -> None:
        """Nothing to do from here."""

    def shoot(self, folder: Path) -> list[Path]:
        raise Problem(f"take the photos with {self.device.name} and copy them to {folder}")


def reach(device: Device) -> Shooter:
    makers: dict[str, Callable[[Device], Shooter]] = {"phone": Phone, "sony": Sony, "hand": Hand}
    return makers[device.how](device)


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
    if others and float(np.abs(one["tiny"] - others[0]["tiny"]).max()) > MOVED:
        return "something moved into the view, or the camera moved"
    return ""


def checked(files: list[Path]) -> Path | None:
    """The file of a photo to look at: the finished one, which is the quickest to read."""
    ready = [file for file in files if file.suffix.lower() in photos.RAW | photos.FINISHED]
    return min(ready, key=lambda file: file.suffix.lower() in photos.RAW, default=None)


def taken(folder: Path) -> list[Path]:
    """One file for each photo in a folder."""
    by: dict[str, list[Path]] = {}
    for file in sorted(folder.iterdir()):
        if file.is_file():
            by.setdefault(file.stem, []).append(file)
    return [file for files in by.values() if (file := checked(files)) is not None]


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
    good = [kept(file) for file in taken(folder)]
    if len(good) >= plan.photos:
        return
    camera.prepare(step)
    failed = 0
    while len(good) < plan.photos:
        files = camera.shoot(folder)
        file = checked(files)
        one, why = judged(file, good, step.zoom, distance)
        if one is not None and not why:
            good.append(one)
            failed = 0
            say(f"{device.name} {step.zoom:g} mm: photo {len(good)} of {plan.photos}")
            continue
        aside = plan.folder.with_name(plan.folder.name + "-not-used") / device.folder / folder.parent.name / folder.name
        aside.mkdir(parents=True, exist_ok=True)
        for bad in files:
            bad.rename(aside / bad.name)
        failed += 1
        say(f"{device.name} {step.zoom:g} mm: again, because {why}")
        if failed == TRIES:
            raise Problem(f"{device.name} at {step.zoom:g} mm failed {TRIES} times: {why}")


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


def go(
    plan: Plan, only: str = "", say: Callable[[str], None] = print, connect: Callable[[Device], Shooter] = reach
) -> None:
    """Takes everything that is missing, for all cameras or `only` one. Rounds come one after the other."""
    chosen = [device for device in plan.cameras if only in ("", device.folder)]
    if not chosen:
        raise Problem(f"no camera of the plan has the folder {only}")
    for device in chosen:
        camera = connect(device)
        if device.reference:
            say(f"{device.name}: checking light, distance and sharpness")
            if different := reference(plan, device, camera, time.strftime("%Y-%m-%d-%H%M%S")):
                raise Problem("the setup differs from the first session. " + "; ".join(different))
            say("The setup is the same as in the first session.")
        for number in range(1, plan.rounds + 1):
            for step in device.steps:
                folder = plan.folder / device.folder / device.series / f"round-{number}" / f"{step.zoom:g}"
                photograph(plan, device, step, folder, camera, say)
        say(f"{device.name}: done, you can take it off the tripod")
