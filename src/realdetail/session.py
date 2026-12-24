"""Runs a test plan: takes the photos of every step, checks each one at once, and can go on later.

The plan is a TOML file; `examples/plan.toml` explains it. Photos go to
FOLDER/camera/series/round-N/step/, so a step that has all its photos is not taken again.
"""

import json
import shlex
import subprocess
import time
import tomllib
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, cast

import numpy as np

from realdetail import chart, check, faults, photos, settings, sharpness, stance, teardown
from realdetail.cameras import DIAGONAL
from realdetail.raw import load
from realdetail.shapes import Look, Unmeasured
from realdetail.stance import Seen

TRIES = 3  # for one photo, before asking the person
ZOOM = 0.05  # how far the zoom of a photo may be from the plan
SOFTER = 0.75  # least edge sharpness, compared with the best photo of the step
WAITS = 40  # times 0.7 s, for the files of one photo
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
    files: list[str] = field(default_factory=list)  # what each photo must give: raw, heif, jpeg
    bits: int = 0  # least bits for each colour of a HEIF
    keep: bool = False  # leave the photos on the phone, or save them on the card too


@dataclass
class Plan:
    """What to photograph, how often, and where the photos go."""

    folder: Path
    cameras: list[Device]
    photos: int = 5
    rounds: int = 2
    distance: float = 2210
    paper: str = "a4"
    lux: float | None = None  # if given, a check stops when the light is very different


def read(path: Path) -> Plan:
    """The plan in a file, or a Problem that says what is wrong with it."""
    data = tomllib.loads(path.read_text())
    try:
        devices = [Device(**one | {"steps": [Step(**step) for step in one["steps"]]}) for one in data.pop("camera")]
        folder = Path(data.pop("folder")).expanduser()
        plan = Plan(folder=folder, cameras=devices, **data)
    except (KeyError, TypeError) as wrong:
        raise Problem(f"{path.name} is not a complete plan: {wrong}") from None
    if not all(device.steps for device in devices):
        raise Problem("every camera needs at least one step")
    for device in devices:
        # From the longest zoom to the widest: there it shows most if the camera points a little wrong.
        device.steps.sort(key=lambda step: -step.zoom)
        if device.how not in ("phone", "sony", "hand"):
            raise Problem(f"{device.name}: `how` must be phone, sony or hand")
        if device.how == "phone" and not device.app:
            raise Problem(f"{device.name}: `app` must name the camera app, so that nothing else is tapped")
        if not set(device.files) <= settings.KINDS.keys():
            raise Problem(f"{device.name}: `files` can hold {', '.join(settings.KINDS)}")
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

    def __init__(self, device: Device, test: Path, adb: Callable[..., str] = run) -> None:
        self.device, self.adb = device, adb
        self.folders = [test, *(test.with_name(test.name + end) for end in ("-not-used", "-reference", "-check"))]
        self.ledger = test / device.folder / "copied-from-phone.jsonl"

    def tap(self, x: int, y: int) -> None:
        """Taps the camera app, and nothing if another app or the lock screen is in front."""
        front = self.adb("adb", "shell", "dumpsys", "window")
        if not any("mCurrentFocus" in line and self.device.app in line for line in front.splitlines()):
            raise Problem(f"open the camera app on {self.device.name}, and keep the screen on")
        self.adb("adb", "shell", "input", "tap", str(x), str(y))

    def listed(self) -> dict[str, tuple[int, int]]:
        """Size and time of all photos, by path."""
        found = self.adb("adb", "shell", f"find {PHONE_PHOTOS} -type f -exec stat -c '%s %Y %n' {{}} +")
        lines = [line.split(" ", 2) for line in found.splitlines()]
        kinds = photos.RAW | photos.FINISHED
        return {
            parts[2]: (int(parts[0]), int(parts[1]))
            for parts in lines
            if len(parts) == 3 and Path(parts[2]).suffix.lower() in kinds
        }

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
        for x, y in step.taps:
            self.tap(x, y)
            time.sleep(1)

    def shoot(self, folder: Path) -> list[Path]:
        """Takes one photo and copies its files once the phone has finished writing them."""
        before, last = self.listed(), {}
        start, zone = self.clock()
        if self.device.shutter:
            self.tap(*self.device.shutter)
        else:
            self.adb("adb", "shell", "input", "keyevent", "25")
        for turn in range(WAITS):
            time.sleep(0.7)
            new = {path: about for path, about in self.listed().items() if path not in before and about[0]}
            # RAW files often come some seconds after the finished photo.
            complete = not settings.missing([Path(path) for path in new], self.device.files) or turn == WAITS - 1
            if new and new == last and complete:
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
        """Removes a photo that was only a check, on the phone and then here."""
        if not self.device.keep:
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
        self.device, self.cdb = device, cdb

    def prepare(self, step: Step) -> None:
        """The zoom ring needs a hand."""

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
    if device.how == "phone":
        return Phone(device, plan.folder)
    return Sony(device) if device.how == "sony" else Hand(device)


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


def place(plan: Plan, device: Device, number: int, step: Step) -> Path:
    """The folder for one step in one round."""
    return plan.folder / device.folder / device.series / f"round-{number}" / f"{step.zoom:g}"


def missing(plan: Plan, device: Device) -> bool:
    """Whether any photo of a camera is still to be taken."""
    folders = [place(plan, device, number, step) for number in range(1, plan.rounds + 1) for step in device.steps]
    return any(not folder.exists() or len(taken(folder)) < plan.photos for folder in folders)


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


def examine(plan: Plan, device: Device, camera: Shooter, say: Callable[[str], None], anyway: bool) -> None:
    """Checks distance, angle and light with one photo at the longest zoom, and says what it found.

    Stops if something should be put right first, unless `anyway`.
    """
    files = try_out(plan, device, camera, say)
    if not files:
        return
    try:
        why = settings.problem(files, device.files, device.bits)
        both = seen_in(files)
    finally:
        camera.discard(files, say)
    zoom = device.steps[0].zoom
    if why:
        raise Problem(f"{device.name} is not set up for the plan: {why}")
    if both is None:
        raise Problem(f"{device.name}: the middle sheet was not found at {zoom:g} mm: point the camera at it")
    here = check.spot(*both, zoom, plan.distance, chart.PAPERS[plan.paper].size)
    lines = check.announced(here, plan.distance, zoom)
    first = plan.folder.with_name(plan.folder.name + "-reference") / "checks.json"
    changes = check.remembered(first, f"{device.folder} {device.series} {zoom:g}", here)
    for line in lines + [f"compared with its first check: {change}" for change in changes]:
        say(f"{device.name}: {line}")
    if found := check.wrong(here, plan.distance, zoom, plan.lux):
        if not anyway:
            raise Problem(f"{device.name}: {'; '.join(found)}. Start again after that, or use --anyway")
        say(f"{device.name}: going on, although {'; '.join(found)}")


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
    if missing(plan, device):
        examine(plan, device, camera, say, anyway)
    if device.reference:
        say(f"{device.name}: checking light, distance and sharpness")
        if different := reference(plan, device, camera, time.strftime("%Y-%m-%d-%H%M%S")):
            raise Problem("the setup differs from the first session. " + "; ".join(different))
        say("The setup is the same as in the first session.")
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
