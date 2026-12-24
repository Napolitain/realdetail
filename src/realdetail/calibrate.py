"""Live single-photo calibration loop driven by reusable camera profiles in `profiles/`."""

from __future__ import annotations

import json
import subprocess
import tomllib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from realdetail import aim, chart, check, compare, session, stance
from realdetail.cameras import DIAGONAL
from realdetail.conditions import CLIPPED
from realdetail.stance import Seen

OutputFormat = Literal["markdown", "json"]
Status = Literal["PASS", "WARN", "FAIL"]
DEFAULT_PROFILES_DIR = Path("profiles")


@dataclass(frozen=True)
class Tolerances:
    """Pass/fail thresholds for the calibration control loop."""

    distance: float = 0.04  # relative fraction (0.04 = ±4%)
    sideways: float = 1.0  # degrees
    upright: float = 1.0  # degrees
    roll: float = 2.0  # degrees
    lux_ratio: float = 4.0  # max multiplier vs target/reference lux
    position_mm: float = 50.0  # mm beside/above/below disc


@dataclass(frozen=True)
class Profile:
    """Flexible, plan.toml-compatible camera profile for adb, cdb, or manual calibration."""

    path: Path
    name: str
    folder: str
    how: str  # "phone" (adb), "sony" (cdb), or "hand"
    series: str = "calibration"
    match_model: str = ""
    match_manufacturer: str = ""
    app: str = ""
    distance: float = 2210.0
    paper: str = "a4"
    lux: float | None = None
    voice: str = ""
    shutter: list[int] = field(default_factory=list)
    screen: list[int] = field(default_factory=list)
    settings: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    bits: int = 0
    steps: list[session.Step] = field(default_factory=list)
    tolerances: Tolerances = field(default_factory=Tolerances)

    @property
    def calibration_zoom(self) -> float:
        return max((step.zoom for step in self.steps), default=50.0)

    def to_device(self) -> session.Device:
        """Builds a session.Device with keep=False so calibration shots are always removed."""
        steps = sorted(self.steps, key=lambda s: -s.zoom) or [session.Step(zoom=self.calibration_zoom)]
        return session.Device(
            name=self.name,
            folder=self.folder,
            how=self.how,
            steps=steps,
            series=self.series,
            app=self.app,
            shutter=list(self.shutter),
            settings=list(self.settings),
            files=list(self.files),
            bits=self.bits,
            screen=list(self.screen),
            voice=self.voice,
            keep=False,
        )


@dataclass(frozen=True)
class DetectedDevice:
    """A camera discovered over adb or cdb."""

    transport: str  # "adb" or "cdb"
    model: str
    manufacturer: str = ""


@dataclass(frozen=True)
class Target:
    """Target values to calibrate toward (defaults or a reference session)."""

    distance: float
    zoom: float
    sideways: float = 0.0
    upright: float = 0.0
    roll: float = 0.0
    right: float = 0.0
    below: float = 0.0
    lux: float | None = None


@dataclass(frozen=True)
class MetricCheck:
    """One measured calibration metric compared against its target."""

    label: str
    current: float | None
    target: float | None
    delta: float | None
    unit: str
    status: Status


@dataclass(frozen=True)
class Evaluation:
    """Full result of evaluating one calibration photo."""

    photo: str
    chart_found: bool
    passed: bool
    metrics: list[MetricCheck]
    move: str
    issues: list[str]


def _float_val(raw: object, default: float) -> float:
    return float(raw) if isinstance(raw, (int, float)) and not isinstance(raw, bool) else default


def _int_list(raw: object) -> list[int]:
    if not isinstance(raw, list):
        return []
    return [int(x) for x in raw if isinstance(x, (int, float)) and not isinstance(x, bool)]


def _str_list(raw: object) -> list[str]:
    if not isinstance(raw, list):
        return []
    return [str(x) for x in raw]


def _parse_steps(raw: object) -> list[session.Step]:
    if not isinstance(raw, list):
        return []
    steps: list[session.Step] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        zoom = item.get("zoom")
        if not isinstance(zoom, (int, float)) or isinstance(zoom, bool):
            continue
        raw_taps = item.get("taps", [])
        taps = [_int_list(t) for t in raw_taps if isinstance(t, list)] if isinstance(raw_taps, list) else []
        steps.append(session.Step(zoom=float(zoom), taps=taps))
    return steps


def _parse_tolerances(raw: object) -> Tolerances:
    if not isinstance(raw, dict):
        return Tolerances()
    return Tolerances(
        distance=_float_val(raw.get("distance"), 0.04),
        sideways=_float_val(raw.get("sideways"), 1.0),
        upright=_float_val(raw.get("upright"), 1.0),
        roll=_float_val(raw.get("roll"), 2.0),
        lux_ratio=_float_val(raw.get("lux_ratio"), 4.0),
        position_mm=_float_val(raw.get("position_mm"), 50.0),
    )


def load_profile(path: Path) -> Profile:
    """Loads one TOML camera profile."""
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    how = str(data.get("how", "phone"))
    if how not in ("phone", "sony", "hand"):
        raise ValueError(f"{path.name}: `how` must be phone, sony, or hand")
    lux_raw = data.get("lux")
    lux = float(lux_raw) if isinstance(lux_raw, (int, float)) and not isinstance(lux_raw, bool) else None
    bits_raw = data.get("bits", 0)
    bits = int(bits_raw) if isinstance(bits_raw, (int, float)) and not isinstance(bits_raw, bool) else 0
    return Profile(
        path=path,
        name=str(data.get("name", path.stem)),
        folder=str(data.get("folder", path.stem)),
        how=how,
        series=str(data.get("series", "calibration")),
        match_model=str(data.get("match_model", "")),
        match_manufacturer=str(data.get("match_manufacturer", "")),
        app=str(data.get("app", "")),
        distance=_float_val(data.get("distance"), 2210.0),
        paper=str(data.get("paper", "a4")),
        lux=lux,
        voice=str(data.get("voice", "")),
        shutter=_int_list(data.get("shutter")),
        screen=_int_list(data.get("screen")),
        settings=_str_list(data.get("settings")),
        files=_str_list(data.get("files")),
        bits=bits,
        steps=_parse_steps(data.get("steps")),
        tolerances=_parse_tolerances(data.get("tolerances")),
    )


def load_profiles(directory: Path = DEFAULT_PROFILES_DIR) -> list[Profile]:
    """Loads all valid TOML camera profiles from a directory."""
    if not directory.is_dir():
        return []
    return [load_profile(path) for path in sorted(directory.glob("*.toml"))]


def _run_probe(cmd: list[str]) -> str | None:
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=5, check=False)
    except FileNotFoundError, subprocess.TimeoutExpired, OSError:
        return None
    return done.stdout if done.returncode == 0 else None


def detect_connected() -> list[DetectedDevice]:
    """Detects connected Android phones (adb) and Sony cameras (cdb)."""
    found: list[DetectedDevice] = []
    adb_out = _run_probe(["adb", "devices"])
    if adb_out is not None:
        for line in adb_out.splitlines()[1:]:
            parts = line.split()
            if len(parts) >= 2 and parts[1] == "device":
                model = (_run_probe(["adb", "-s", parts[0], "shell", "getprop", "ro.product.model"]) or "").strip()
                maker = (
                    _run_probe(["adb", "-s", parts[0], "shell", "getprop", "ro.product.manufacturer"]) or ""
                ).strip()
                if model or maker:
                    found.append(DetectedDevice(transport="adb", model=model, manufacturer=maker))
    cdb_out = _run_probe(["cdb", "status"])
    if cdb_out is not None and cdb_out.strip():
        model = cdb_out.strip().splitlines()[0][:80]
        found.append(DetectedDevice(transport="cdb", model=model, manufacturer="Sony"))
    return found


def match_profile(device: DetectedDevice, profiles: list[Profile]) -> Profile | None:
    """Matches a detected device against loaded profiles."""
    want_how = "sony" if device.transport == "cdb" else "phone"
    model_l = device.model.lower()
    maker_l = device.manufacturer.lower()
    for profile in profiles:
        if profile.how != want_how:
            continue
        p_model = profile.match_model.lower()
        p_maker = profile.match_manufacturer.lower()
        model_ok = bool(p_model) and p_model in model_l
        maker_ok = not p_maker or p_maker in maker_l
        if model_ok and maker_ok:
            return profile
    for profile in profiles:
        if profile.how == want_how and want_how == "sony":
            return profile
    return None


def target_from_reference(ref_dir: Path, camera: str, fallback: Target, paper: str) -> Target:
    """Builds calibration targets from the closest zoom step in a reference session."""
    query = compare.Query(camera=camera, distance=fallback.distance, paper=paper)
    side = compare.load_side(ref_dir, query)
    if not side.steps:
        return fallback
    closest = min(side.steps, key=lambda s: abs(s.zoom - fallback.zoom))
    return Target(
        distance=closest.distance_est or side.planned_distance or fallback.distance,
        zoom=closest.zoom,
        sideways=closest.sideways if closest.sideways is not None else fallback.sideways,
        upright=closest.upright if closest.upright is not None else fallback.upright,
        roll=closest.roll if closest.roll is not None else fallback.roll,
        right=float(closest.right) if closest.right is not None else fallback.right,
        below=float(closest.below) if closest.below is not None else fallback.below,
        lux=closest.lux if closest.lux is not None else fallback.lux,
    )


def _check_abs(label: str, current: float | None, target: float, tol: float, unit: str) -> MetricCheck:
    if current is None:
        return MetricCheck(label, None, target, None, unit, "WARN")
    delta = current - target
    status: Status = "PASS" if abs(delta) <= tol else "FAIL"
    return MetricCheck(label, current, target, delta, unit, status)


def _check_ratio(label: str, current: float | None, target: float | None, max_ratio: float, unit: str) -> MetricCheck:
    if current is None or target is None or target <= 0 or current <= 0:
        return MetricCheck(label, current, target, None, unit, "WARN")
    ratio = current / target
    status: Status = "PASS" if (1.0 / max_ratio) <= ratio <= max_ratio else "FAIL"
    return MetricCheck(label, current, target, current - target, unit, status)


def evaluate_seen(
    photo_name: str,
    seen: Seen,
    target: Target,
    size: float,
    tolerances: Tolerances,
) -> Evaluation:
    """Evaluates one Seen photo against target setup values and tolerances."""
    spot = check.spot(seen, seen, target.zoom, target.distance, size)
    dist_est = spot.distance if spot.distance is not None else seen.focal * seen.width * size / DIAGONAL
    dist_current = dist_est if seen.focal > 0 else None
    lr = seen.sides[0] if seen.sides is not None else None
    tb = seen.sides[1] if seen.sides is not None else None
    metrics = [
        _check_ratio("Distance", dist_current, target.distance, 1.0 + tolerances.distance, "mm"),
        _check_abs("Yaw / sideways", spot.sideways, target.sideways, tolerances.sideways, "°"),
        _check_abs("Pitch / upright", spot.upright, target.upright, tolerances.upright, "°"),
        _check_abs("Roll / tilt", spot.roll, target.roll, tolerances.roll, "°"),
        _check_abs("Pos left/right", spot.right, target.right, tolerances.position_mm, "mm"),
        _check_abs("Pos up/bottom", spot.below, target.below, tolerances.position_mm, "mm"),
        _check_abs("Light L/R", lr, 0.0, 0.25, "stops"),
        _check_abs("Light T/B", tb, 0.0, 0.25, "stops"),
        _check_ratio("Lux", spot.lux, target.lux, tolerances.lux_ratio, "lux"),
        MetricCheck("Paper", spot.paper * 100.0, None, None, "%", "FAIL" if spot.paper >= CLIPPED else "PASS"),
    ]
    move_text = check.move(spot, spot.distance or target.distance)
    issues = check.wrong(spot, target.distance, target.zoom, target.lux)
    # Light unevenness is reported as a warning without blocking geometry calibration.
    hard_fail = any(m.status == "FAIL" and m.label not in ("Light L/R", "Light T/B") for m in metrics)
    adjusted = [
        MetricCheck(
            m.label,
            m.current,
            m.target,
            m.delta,
            m.unit,
            "WARN" if m.label in ("Light L/R", "Light T/B") and m.status == "FAIL" else m.status,
        )
        for m in metrics
    ]
    return Evaluation(
        photo=photo_name,
        chart_found=True,
        passed=not hard_fail and not move_text,
        metrics=adjusted,
        move=move_text,
        issues=issues,
    )


def evaluate_photo(
    path: Path,
    target: Target,
    paper: str,
    tolerances: Tolerances,
) -> Evaluation:
    """Loads one photo file and evaluates it for calibration."""
    seen = stance.look(path)
    if seen is None:
        return Evaluation(
            photo=path.name,
            chart_found=False,
            passed=False,
            metrics=[],
            move=aim.TEXTS["en"]["lost"],
            issues=["chart not found"],
        )
    size = chart.PAPERS[paper].size
    return evaluate_seen(path.name, seen, target, size, tolerances)


def _fmt_num(val: float | None, unit: str, signed: bool = False) -> str:
    if val is None:
        return "—"
    if unit in ("mm", "lux", "%"):
        return f"{val:+.0f}" if signed else f"{val:.0f}"
    return f"{val:+.2f}" if signed else f"{val:.2f}"


def render_evaluation(ev: Evaluation, output_format: OutputFormat = "markdown") -> str:
    """Renders one calibration evaluation as Markdown or JSON."""
    if output_format == "json":
        return json.dumps(asdict(ev), indent=2)
    state = "PASS" if ev.passed else ("LOST" if not ev.chart_found else "ADJUST")
    lines = [f"## Calibration: {ev.photo} — **{state}**", ""]
    if ev.metrics:
        lines.extend(
            [
                "| Metric | Current | Target | Delta | Status |",
                "|---|---:|---:|---:|---|",
            ]
        )
        for m in ev.metrics:
            signed = m.unit in ("°", "stops") or m.label.startswith("Pos ")
            cur = _fmt_num(m.current, m.unit, signed=signed)
            tgt = _fmt_num(m.target, m.unit, signed=signed)
            dlt = _fmt_num(m.delta, m.unit, signed=True)
            lines.append(f"| {m.label} | {cur} | {tgt} | {dlt} | {m.status} |")
        lines.append("")
    if ev.move:
        lines.append(f"**Next move:** {ev.move}")
    if ev.issues:
        lines.extend(["", "Issues:"])
        lines.extend(f"- {item}" for item in ev.issues)
    return "\n".join(lines).rstrip()


def run_live(
    profile: Profile,
    target: Target,
    max_tries: int,
    once: bool,
    output_format: OutputFormat,
) -> int:
    """Runs the live single-photo calibration loop over adb or cdb, always deleting calibration shots."""
    device = profile.to_device()
    with TemporaryDirectory(prefix="realdetail-cal-") as tmp:
        plan = session.Plan(
            folder=Path(tmp),
            cameras=[device],
            photos=1,
            rounds=1,
            distance=target.distance,
            paper=profile.paper,
            lux=target.lux,
        )
        camera = session.reach(plan, device)
        cal_step = next(
            (s for s in device.steps if abs(s.zoom - target.zoom) < 1e-3),
            session.Step(zoom=target.zoom),
        )
        camera.prepare(cal_step)
        attempts = 1 if once else max_tries
        for attempt in range(1, attempts + 1):
            shot_dir = Path(tmp) / f"shot-{attempt}"
            shot_dir.mkdir(parents=True, exist_ok=True)
            files = camera.shoot(shot_dir)
            try:
                chosen = session.checked(files)
                ev = (
                    evaluate_photo(chosen, target, profile.paper, profile.tolerances)
                    if chosen is not None
                    else Evaluation("none", False, False, [], aim.TEXTS["en"]["lost"], ["no photo saved"])
                )
            finally:
                session.erase(files)
            print(render_evaluation(ev, output_format))
            if ev.passed:
                return 0
            if not once and attempt < attempts:
                try:
                    input("Adjust the camera and press Enter for the next calibration photo (Ctrl-C to stop)... ")
                except EOFError, KeyboardInterrupt:
                    return 1
        return 1


def replay_path(
    path: Path,
    target: Target,
    paper: str,
    tolerances: Tolerances,
    output_format: OutputFormat,
) -> int:
    """Evaluates one photo or every photo in a folder."""
    files = (
        [path]
        if path.is_file()
        else sorted(p for p in path.rglob("*") if p.is_file() and p.suffix.lower() in compare.IMAGE_SUFFIXES)
    )
    if not files:
        print(f"No photos found in {path}")
        return 1
    results = [evaluate_photo(file, target, paper, tolerances) for file in files]
    if output_format == "json":
        print(json.dumps([asdict(r) for r in results], indent=2))
    else:
        for ev in results:
            print(render_evaluation(ev, "markdown"))
            print()
    return 0 if all(r.passed for r in results) else 1
