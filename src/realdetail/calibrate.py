"""Puts one camera in the right place, without a test plan, or checks photos that exist.

It takes photos with the same loop as `shoot`, and has no limits of its own: they are those of
`check.py`. So a camera that passes here also passes there.
"""

import shutil
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from tempfile import mkdtemp

from realdetail import chart, check, compare, photos, profiles, session, settings, teardown
from realdetail.cameras import DIAGONAL
from realdetail.conditions import AWAY, CLIPPED
from realdetail.outside import Problem
from realdetail.stance import Seen

UNEVEN = 0.25  # stops between two sides of the chart, from which on the light is worth a look
Say = Callable[[str], None]


@dataclass(frozen=True)
class Wish:
    """What the person asked for. What is left out comes from the earlier session, or is the default."""

    distance: float | None = None
    lux: float | None = None
    paper: str = "a4"
    ref: Path | None = None
    camera: str = ""
    zoom: float | None = None
    voice: str | None = None


@dataclass(frozen=True)
class Target:
    """Where the camera should be: always straight in front of the disc."""

    distance: float
    lux: float | None = None
    paper: str = "a4"
    earlier: compare.StepMetrics | None = None  # how it stood in the earlier session


@dataclass(frozen=True)
class Metric:
    """One line of the table. Its status is OK, WARN, FAIL, UNKNOWN, or nothing if it is only told."""

    label: str
    unit: str
    current: float | None
    target: float | None
    status: str
    earlier: float | None = None


@dataclass(frozen=True)
class Evaluation:
    """What one photo says about the setup."""

    photo: str
    state: str  # PASS, ADJUST, UNSURE or LOST
    metrics: list[Metric]
    todo: list[str]

    @property
    def passed(self) -> bool:
        return self.state == "PASS"

    def as_json(self) -> dict[str, object]:
        return asdict(self) | {"passed": self.passed}


LOST = "the middle sheet was not found: point the camera at it, and clear the view"
UNSURE = (
    "angle and place are not known, because too little of the middle sheet is clear: clear the view, and check again"
)


def aim_for(wish: Wish, camera: str, zoom: float, lenses: Sequence[check.Lens] = ()) -> Target:
    """The target, with distance and light of an earlier session if one is named."""
    distance = wish.distance if wish.distance is not None else 2210.0
    if wish.ref is None:
        return Target(distance, wish.lux, wish.paper)
    name = wish.camera or camera
    side = compare.load_side(wish.ref, compare.Query(camera=name, distance=distance, paper=wish.paper, lenses=lenses))
    near = min(side.steps, key=lambda step: abs(step.zoom / zoom - 1), default=None)
    if near is None or abs(near.zoom / zoom - 1) > check.ZOOMED:
        raise Problem(f"{wish.ref} has no photos of {name or 'a camera'} near {zoom:g} mm")
    planned = side.planned_distance or distance
    # The estimate has the same error for the same lens, or none if the lens was measured, so it is the
    # better target, unless the file names the focal length of a whole lens for a cropped photo.
    there = near.distance_est
    was = there if there is not None and abs(there / planned - 1) < check.ZOOMED else planned
    return Target(
        wish.distance if wish.distance is not None else was,
        wish.lux if wish.lux is not None or near.lux is None else float(f"{near.lux:.2g}"),
        wish.paper,
        near,
    )


def far(here: check.Spot, zoom: float) -> float | None:
    """The distance in mm, or None if the photo was not taken at this zoom."""
    if here.distance is not None:
        return here.distance
    return None if abs(here.zoom / zoom - 1) > check.ZOOMED else here.width * zoom / DIAGONAL


def placed(off: float | None, here: check.Spot) -> str:
    """The status of the distance. WARN if only a rough focal length can be the reason that it is off."""
    return within(off, AWAY, "FAIL" if within(off, check.allowed(here, AWAY)) == "FAIL" else "WARN")


def within(value: float | None, limit: float, bad: str = "FAIL") -> str:
    if value is None:
        return "UNKNOWN"
    return "OK" if abs(value) <= limit else bad


def table(one: Seen, here: check.Spot, target: Target, zoom: float) -> list[Metric]:
    """All values, judged by the limits of the check that `shoot` makes."""
    away, reach = far(here, zoom), here.distance or target.distance
    across, down = check.beside(here, reach) or (None, None)
    place = check.leeway(here, reach)
    left, top = one.sides or (None, None)
    zoomed = "FAIL" if here.distance is None and away is None else "OK"
    off = None if away is None else away / target.distance - 1
    lit = ""
    if here.lux is not None and target.lux is not None:
        lit = "OK" if 1 / check.OTHER <= here.lux / target.lux <= check.OTHER else "FAIL"
    found = [
        Metric("Zoom, if the distance is right", "mm", here.zoom, zoom, zoomed),
        Metric("Distance", "mm", away, target.distance, placed(off, here)),
        Metric("Distance may be off by", "%", None if away is None else here.vague * 100, None, ""),
        Metric("Place, right of the disc", "mm", here.right, 0, within(here.right, place)),
        Metric("Place, below the disc", "mm", here.below, 0, within(here.below, place)),
        Metric("Points right of the disc", "°", across, 0, within(across, check.POINTED)),
        Metric("Points below the disc", "°", down, 0, within(down, check.POINTED)),
        Metric("Yaw / sideways", "°", here.sideways, 0, ""),
        Metric("Pitch / upright", "°", here.upright, 0, ""),
        Metric("Roll", "°", here.roll, 0, within(here.roll, check.ROLLED)),
        # Only known if all five sheets are in view.
        Metric("Light, left against right", "stops", left, 0, "" if left is None else within(left, UNEVEN, "WARN")),
        Metric("Light, top against bottom", "stops", top, 0, "" if top is None else within(top, UNEVEN, "WARN")),
        Metric("Lux", "lux", here.lux, target.lux, lit),
        Metric("White paper", "%", here.paper * 100, None, "FAIL" if here.paper >= CLIPPED else "OK"),
    ]
    was = target.earlier
    if was is None:
        return found
    before = {
        "Zoom, if the distance is right": was.zoom,
        "Distance": was.distance_est,
        "Place, right of the disc": was.right,
        "Place, below the disc": was.below,
        "Yaw / sideways": was.sideways,
        "Pitch / upright": was.upright,
        "Roll": was.roll,
        "Lux": was.lux,
    }
    return [replace(metric, earlier=before.get(metric.label)) for metric in found]


def evaluate(both: tuple[Seen, Seen], here: check.Spot, target: Target, zoom: float) -> Evaluation:
    """Judges one photo. What is not known does not pass."""
    todo = check.wrong(here, target.distance, zoom, target.lux)
    known = check.beside(here, target.distance) is not None
    state = "ADJUST" if todo else "PASS" if known else "UNSURE"
    return Evaluation(both[0].path.name, state, table(both[0], here, target, zoom), todo or ([] if known else [UNSURE]))


def number(value: float | None, unit: str) -> str:
    if value is None:
        return "—"
    return f"{value:.0f}" if unit in ("mm", "lux", "%") else f"{value:+.2f}"


def render(found: Evaluation) -> str:
    """One photo as a Markdown table, and what to do."""
    lines = [f"## {found.photo}: **{found.state}**", ""]
    if found.metrics:
        earlier = any(one.earlier is not None for one in found.metrics)
        heads = ["", "Now", "Target", *(["Earlier"] if earlier else []), "Status"]
        lines += [f"| {' | '.join(heads)} |", f"|---|{'---:|' * (len(heads) - 2)}---|"]
        for one in found.metrics:
            values = [one.current, one.target, *([one.earlier] if earlier else [])]
            cells = [f"{one.label} ({one.unit})", *(number(value, one.unit) for value in values), one.status]
            lines.append(f"| {' | '.join(cells)} |")
        lines.append("")
    return "\n".join([*lines, *(f"- **To do:** {line}" for line in found.todo)]).rstrip()


@contextmanager
def workplace() -> Generator[Path]:
    """A folder for photos that are only a check. It stays if removing one of them failed."""
    folder = Path(mkdtemp(prefix="realdetail-"))
    try:
        yield folder / "calibration"
    except teardown.Doubt as doubt:
        raise Problem(f"stopped removing photos, because {doubt}") from None
    finally:
        if any(file.suffix.lower() in photos.RAW | photos.FINISHED for file in folder.rglob("*")):
            print(f"some check photos could not be removed, and may still be on the camera. Their copies: {folder}")
        else:
            shutil.rmtree(folder)


def chosen(profile: str) -> session.Device:
    """The camera of a profile, or the connected one. Its check photos never stay on it."""
    name = profile or profiles.detected(*profiles.connected())
    return replace(session.device({"profile": name}), keep=False)


def live(profile: str, wish: Wish, once: bool, say: Say, show: Callable[[Evaluation], None]) -> list[Evaluation]:
    """Guides the person until the camera stands right, as `shoot` does. Returns the last check."""
    device = chosen(profile)
    if device.how == "hand":
        raise Problem(f"{device.name} is used by hand: take a photo, and check it with --path")
    if wish.voice is not None:
        device.voice = wish.voice
    zoom = device.steps[0].zoom
    target = aim_for(wish, device.folder, zoom, device.lenses)
    last: list[Evaluation] = []

    def judge(both: tuple[Seen, Seen], here: check.Spot) -> None:
        last[:] = [evaluate(both, here, target, zoom)]
        show(last[0])

    with workplace() as folder:
        plan = session.Plan(folder, [device], distance=target.distance, paper=target.paper, lux=target.lux)
        camera = session.reach(plan, device)
        session.begin(device, camera)
        if not once:
            session.calibrate(plan, device, camera, say)
        session.examine(plan, device, camera, say, anyway=False, show=judge, once=once)
    return last


def replay(path: Path, wish: Wish, profile: str, show: Callable[[Evaluation], None]) -> list[Evaluation]:
    """Checks photos that exist, and changes nothing. RAW and finished files of one shot count as one."""
    if not path.exists():
        raise Problem(f"there is no {path}")
    if path.is_file():
        shots = [[path]]
    else:
        folders = [path, *sorted(folder for folder in path.rglob("*") if folder.is_dir())]
        shots = [files for folder in folders if folder.name != ".measured" for files in session.shots(folder)]
    if not shots:
        raise Problem(f"{path} holds no photos")
    device = session.device({"profile": profile}) if profile else None
    found = []
    for files in shots:
        both = session.seen_in(files)
        one = Evaluation(files[0].name, "LOST", [], [LOST])
        if both is not None:
            zoom = wish.zoom or (device.steps[0].zoom if device else both[0].focal)
            if not zoom:
                raise Problem(f"{files[0].name} does not say its zoom: add --zoom")
            lenses = device.lenses if device else []
            target = aim_for(wish, device.folder if device else "", zoom, lenses)
            here = check.spot(*both, zoom, target.distance, chart.PAPERS[target.paper].size, lenses)
            one = evaluate(both, here, target, zoom)
        show(one)
        found.append(one)
    return found


def attempt(profile: str, distance: float, paper: str, say: Say) -> bool:
    """Takes one photo at each step of a profile, and says whether the camera did what the profile says."""
    device = chosen(profile)
    if device.how == "hand":
        raise Problem(f"{device.name} is used by hand: there is nothing to try")
    good = True
    with workplace() as folder:
        plan = session.Plan(folder, [device], distance=distance, paper=paper)
        camera = session.reach(plan, device)
        session.begin(device, camera)
        there = folder.with_name(folder.name + "-check") / device.folder
        there.mkdir(parents=True)
        for step in device.steps:
            camera.prepare(step)
            files = camera.shoot(there)
            try:
                why = settings.problem(files, device.files, device.bits)
                both = session.seen_in(files)
            finally:
                camera.discard(files, say)
            if both is None:
                why = why or "the middle sheet was not found, so the zoom is not known"
            else:
                zoom = check.spot(*both, step.zoom, distance, chart.PAPERS[paper].size).zoom
                say(f"{step.zoom:g} mm: the chart shows {zoom:.1f} mm, and the file says {both[0].focal:g} mm")
                say(f"{step.zoom:g} mm: true focal length {both[0].glass:g} mm, digital zoom {both[0].digital:g}")
                if abs(zoom / step.zoom - 1) > session.ZOOM:
                    why = why or "wrong zoom, or the camera is not at this distance"
            if why:
                say(f"{step.zoom:g} mm: {why}")
                good = False
    return good
