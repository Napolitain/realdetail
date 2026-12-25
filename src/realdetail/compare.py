"""Compares or checks setup and quality metrics across sessions, cameras, series, or photos."""

from __future__ import annotations

import csv
import json
import pickle
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from statistics import median
from typing import Literal

from realdetail import changes, chart, check, conditions, photos, stance
from realdetail.cameras import COARSER, DIAGONAL, FINER, TALL
from realdetail.conditions import lux as calc_lux
from realdetail.stance import Seen

OutputFormat = Literal["markdown", "json", "csv"]
Section = Literal["all", "setup", "quality", "changes"]

QUALITY_COLUMNS: tuple[tuple[str, str], ...] = (
    ("Real detail up to", "Real detail"),
    ("MTF50 centre", "MTF50 ctr"),
    ("MTF50 corners", "MTF50 crn"),
    ("MTF50 worst corner", "MTF50 worst"),
    ("MTF50P centre", "MTF50P"),
    ("MTF10 centre", "MTF10"),
    ("Texture MTF50", "Tex MTF50"),
    ("Texture kept %", "Tex kept %"),
    ("Halo strength %", "Halo %"),
    ("Grain %", "Grain %"),
    ("Fringes ‰", "Fringes ‰"),
    ("Distortion %", "Dist %"),
    ("Dark corners, stops", "Vignette"),
    ("False colours %", "False col %"),
    ("Colour noise %", "Col noise %"),
    ("Blotches x", "Blotches x"),
    ("spread %", "Spread %"),
)

IMAGE_SUFFIXES = photos.RAW | {".jpg", ".jpeg", ".heic", ".heif", ".hif", ".png", ".tif", ".tiff"}


@dataclass(frozen=True)
class StepMetrics:
    """Normalized setup metrics for one camera/series/zoom step."""

    camera: str
    series: str
    zoom: float
    width: float
    photos: int
    distance_est: float | None
    sideways: float | None
    upright: float | None
    unsure: float | None
    roll: float | None
    right: int | None
    below: int | None
    lux: float | None
    paper: float | None
    lr_stops: float | None
    tb_stops: float | None


@dataclass(frozen=True)
class SideData:
    """All setup and quality data loaded for one side of a check or comparison."""

    label: str
    root: Path
    planned_distance: float | None
    steps: list[StepMetrics]
    quality: list[dict[str, str]]
    doubts: list[str]


@dataclass(frozen=True)
class Query:
    """Filters and options for a check or comparison."""

    camera: str = ""
    series: str = ""
    zoom_min: float | None = None
    zoom_max: float | None = None
    distance: float = 2210.0
    paper: str = "a4"
    tolerance: float = 0.08
    only: Section = "all"
    lenses: Sequence[check.Lens] = ()  # if given, only distances that they make exact count


def parse_zoom_range(text: str) -> tuple[float | None, float | None]:
    """Parses 'MIN:MAX', ':MAX', 'MIN:', or 'EXACT' into a (min, max) tuple."""
    raw = text.strip()
    if not raw:
        return None, None
    if ":" not in raw:
        value = float(raw)
        return value, value
    low_str, high_str = raw.split(":", 1)
    low = float(low_str) if low_str.strip() else None
    high = float(high_str) if high_str.strip() else None
    return low, high


def _matches_filter(text: str, needle: str) -> bool:
    return not needle or needle.lower() in text.lower()


def _in_zoom_range(zoom: float, zoom_min: float | None, zoom_max: float | None) -> bool:
    if zoom_min is not None and zoom < zoom_min:
        return False
    return not (zoom_max is not None and zoom > zoom_max)


def _float_or_none(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str) and value.strip():
        try:
            return float(value)
        except ValueError:
            return None
    return None


def _int_or_none(value: object) -> int | None:
    parsed = _float_or_none(value)
    return round(parsed) if parsed is not None else None


def _load_seen(path: Path, camera: str, series: str) -> list[Seen]:
    """Loads deduplicated Seen records from cache pickles, falling back to stance.look."""
    if path.is_file():
        one = stance.look(path)
        return [one] if one is not None else []
    by_photo: dict[Path, Seen] = {}
    caches = sorted(path.rglob(".measured/setup-*"), key=lambda p: p.stat().st_mtime)
    for cache_file in caches:
        try:
            obj: object = pickle.loads(cache_file.read_bytes())
        except Exception:
            continue
        if isinstance(obj, Seen) and _matches_seen(obj, path, camera, series):
            by_photo[obj.path] = obj
    if by_photo:
        return list(by_photo.values())
    return _scan_images(path, camera, series)


def _matches_seen(item: Seen, root: Path, camera: str, series: str) -> bool:
    try:
        rel = item.path.relative_to(root).as_posix()
    except ValueError:
        rel = item.path.as_posix()
    return _matches_filter(rel, camera) and _matches_filter(rel, series)


def _scan_images(folder: Path, camera: str, series: str) -> list[Seen]:
    results: list[Seen] = []
    for candidate in sorted(folder.rglob("*")):
        if not candidate.is_file() or candidate.suffix.lower() not in IMAGE_SUFFIXES:
            continue
        rel = candidate.relative_to(folder).as_posix()
        if not (_matches_filter(rel, camera) and _matches_filter(rel, series)):
            continue
        found = stance.look(candidate)
        if found is not None:
            results.append(found)
    return results


def _distances(items: Sequence[Seen], query: Query, size: float) -> list[float]:
    """The distance in mm of each photo that tells it."""
    found = []
    for item in items:
        focal = item.focal
        if query.lenses:
            # Remembered values from before the lens was read do not have it.
            glass, digital = (item.glass, item.digital) if item.glass else stance.zoomed(item.path)
            zoom = DIAGONAL * query.distance / (item.width * size)
            known = check.measured(item._replace(glass=glass, digital=digital), query.lenses, zoom)
            focal = known[0] if known else 0.0
        if focal > 0:
            found.append(focal * item.width * size / DIAGONAL)
    return found


def _enrich_from_seen(
    width: float,
    seen: list[Seen],
    query: Query,
    size: float,
) -> tuple[float | None, float | None, float | None]:
    """Estimates distance (mm) and left/right, top/bottom light stops from matching Seen items."""
    tol = max(5.0, width * 0.03)
    matched = [item for item in seen if abs(item.width - width) <= tol]
    dists = _distances(matched, query, size)
    lr_vals = [item.sides[0] for item in matched if item.sides is not None]
    tb_vals = [item.sides[1] for item in matched if item.sides is not None]
    return (
        float(median(dists)) if dists else None,
        float(median(lr_vals)) if lr_vals else None,
        float(median(tb_vals)) if tb_vals else None,
    )


def _steps_from_setup_json(
    data: dict[str, object],
    seen: list[Seen],
    query: Query,
    size: float,
) -> list[StepMetrics]:
    raw_steps = data.get("steps")
    if not isinstance(raw_steps, list):
        return []
    out: list[StepMetrics] = []
    for raw in raw_steps:
        if not isinstance(raw, dict):
            continue
        cam = str(raw.get("camera", ""))
        ser = str(raw.get("series", ""))
        if not (_matches_filter(cam, query.camera) and _matches_filter(ser, query.series)):
            continue
        zoom = _float_or_none(raw.get("zoom"))
        if zoom is None or not _in_zoom_range(zoom, query.zoom_min, query.zoom_max):
            continue
        width = _float_or_none(raw.get("width")) or 0.0
        dist_est, lr, tb = _enrich_from_seen(width, seen, query, size)
        out.append(
            StepMetrics(
                camera=cam,
                series=ser,
                zoom=zoom,
                width=width,
                photos=_int_or_none(raw.get("photos")) or 0,
                distance_est=dist_est,
                sideways=_float_or_none(raw.get("sideways")),
                upright=_float_or_none(raw.get("upright")),
                unsure=_float_or_none(raw.get("unsure")),
                roll=_float_or_none(raw.get("roll")),
                right=_int_or_none(raw.get("right")),
                below=_int_or_none(raw.get("below")),
                lux=_float_or_none(raw.get("lux")),
                paper=_float_or_none(raw.get("paper")),
                lr_stops=lr,
                tb_stops=tb,
            )
        )
    return sorted(out, key=lambda s: s.zoom, reverse=True)


def _steps_from_seen(seen: list[Seen], root: Path, query: Query, size: float) -> list[StepMetrics]:
    groups: dict[tuple[str, str, float], list[Seen]] = defaultdict(list)
    for item in seen:
        parts = item.path.relative_to(root).parts if root.is_dir() else (root.stem,)
        cam = parts[0] if parts else root.name
        ser = parts[1] if len(parts) > 2 else ""
        zoom = round(item.focal, 1) if item.focal > 0 else round(item.width, 0)
        if not _in_zoom_range(zoom, query.zoom_min, query.zoom_max):
            continue
        groups[(cam, ser, zoom)].append(item)
    out: list[StepMetrics] = []
    for (cam, ser, zoom), items in groups.items():
        row = conditions.step(cam, ser, items, query.distance, size)
        dists = _distances(items, query, size)
        lr_vals = [x.sides[0] for x in items if x.sides is not None]
        tb_vals = [x.sides[1] for x in items if x.sides is not None]
        lux_vals = [val for x in items if (val := calc_lux(x)) is not None]
        out.append(
            StepMetrics(
                camera=cam,
                series=ser,
                zoom=row.zoom or zoom,
                width=float(median([x.width * size for x in items])),
                photos=len(items),
                distance_est=float(median(dists)) if dists else None,
                sideways=row.sideways,
                upright=row.upright,
                unsure=row.unsure,
                roll=row.roll,
                right=row.right,
                below=row.below,
                lux=float(median(lux_vals)) if lux_vals else None,
                paper=row.paper,
                lr_stops=float(median(lr_vals)) if lr_vals else None,
                tb_stops=float(median(tb_vals)) if tb_vals else None,
            )
        )
    return sorted(out, key=lambda s: s.zoom, reverse=True)


def _load_quality(folder: Path, query: Query) -> list[dict[str, str]]:
    csv_path = folder / "all-values.csv"
    if not csv_path.is_file():
        return []
    rows: list[dict[str, str]] = []
    with csv_path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            if not (
                _matches_filter(row.get("camera", ""), query.camera)
                and _matches_filter(row.get("series", ""), query.series)
            ):
                continue
            focal = _float_or_none(row.get("focal"))
            if focal is not None and not _in_zoom_range(focal, query.zoom_min, query.zoom_max):
                continue
            rows.append(row)
    return sorted(rows, key=lambda r: _float_or_none(r.get("focal")) or 0.0, reverse=True)


def load_side(path: Path, query: Query, label: str | None = None) -> SideData:
    """Loads setup and quality data for one session folder, camera folder, or photo."""
    resolved = path.expanduser()
    size = chart.PAPERS[query.paper].size
    seen = _load_seen(resolved, query.camera, query.series)
    setup_json = resolved / "setup.json"
    planned_distance: float | None = query.distance
    doubts: list[str] = []
    if setup_json.is_file():
        loaded: object = json.loads(setup_json.read_text(encoding="utf-8"))
        data: dict[str, object] = {str(k): v for k, v in loaded.items()} if isinstance(loaded, dict) else {}
        planned_distance = _float_or_none(data.get("distance")) or query.distance
        raw_doubts = data.get("doubts")
        if isinstance(raw_doubts, list):
            doubts = [str(d) for d in raw_doubts if _matches_filter(str(d), query.camera)]
        steps = _steps_from_setup_json(data, seen, query, size)
    else:
        steps = _steps_from_seen(seen, resolved, query, size)
    quality = _load_quality(resolved, query) if resolved.is_dir() else []
    name = label or _default_label(resolved, query)
    return SideData(
        label=name,
        root=resolved,
        planned_distance=planned_distance,
        steps=steps,
        quality=quality,
        doubts=doubts,
    )


def _default_label(path: Path, query: Query) -> str:
    bits = [path.name]
    if query.camera:
        bits.append(query.camera)
    if query.series:
        bits.append(query.series)
    return " / ".join(bits)


def _comparable[T](left: Sequence[T], right: Sequence[T], one: T, about: Callable[[T], Sequence[str]]) -> list[T]:
    """The rows of `left` that may be compared with `one`, a row of `right`.

    Two tests with the same cameras are compared camera by camera, and a series or kind that both have only
    with itself. If they have no camera in common, comparing different cameras is the purpose.
    """
    if not {about(row)[0] for row in left} & {about(row)[0] for row in right}:
        return list(left)
    found: list[T] = [row for row in left if about(row)[0] == about(one)[0]]
    others = [row for row in right if about(row)[0] == about(one)[0]]
    for at in range(1, len(about(one))):
        if {about(row)[at] for row in found} & {about(row)[at] for row in others}:
            found = [row for row in found if about(row)[at] == about(one)[at]]
    return found


def _about_step(step: StepMetrics) -> Sequence[str]:
    return step.camera, step.series


def _about_row(row: dict[str, str]) -> Sequence[str]:
    return [row.get(name, "") for name in ("camera", "lens", "kind", "series", "megapixels")]


def _pair_steps(
    left: list[StepMetrics],
    right: list[StepMetrics],
    tolerance: float,
) -> list[tuple[StepMetrics | None, StepMetrics]]:
    """Pairs each right step with the closest left step within tolerance."""
    pairs: list[tuple[StepMetrics | None, StepMetrics]] = []
    for r_step in right:
        best: StepMetrics | None = None
        if some := _comparable(left, right, r_step, _about_step):
            candidate = min(some, key=lambda l_step: abs(l_step.zoom - r_step.zoom))
            if r_step.zoom > 0 and abs(candidate.zoom - r_step.zoom) / r_step.zoom <= tolerance:
                best = candidate
        pairs.append((best, r_step))
    return pairs


def _pair_quality(
    left: list[dict[str, str]],
    right: list[dict[str, str]],
    tolerance: float,
) -> list[tuple[dict[str, str] | None, dict[str, str]]]:
    """Pairs each right quality row with the closest left quality row by focal length."""
    pairs: list[tuple[dict[str, str] | None, dict[str, str]]] = []
    for r_row in right:
        r_focal = _float_or_none(r_row.get("focal"))
        best: dict[str, str] | None = None
        some = _comparable(left, right, r_row, _about_row)
        if some and r_focal is not None and r_focal > 0:
            candidate = min(some, key=lambda row: abs((_float_or_none(row.get("focal")) or 0.0) - r_focal))
            c_focal = _float_or_none(candidate.get("focal")) or 0.0
            if abs(c_focal - r_focal) / r_focal <= tolerance:
                best = _on_same_wall(candidate, r_row)
        pairs.append((best, r_row))
    return pairs


def _on_same_wall(row: dict[str, str], other: dict[str, str]) -> dict[str, str]:
    """The values of `row`, counted over as many mm of wall as those of `other`. Older reports do not say how many."""
    mine, wanted = (_float_or_none(one.get(TALL)) for one in (row, other))
    if mine is None or wanted is None:
        return row
    changed = dict(row)
    for names, part in ((FINER, wanted / mine), (COARSER, mine / wanted)):
        for title in (photos.VALUES[name] for name in names):
            if (value := _float_or_none(row.get(title))) is not None:
                changed[title] = str(value * part)
    return changed


def _col_median(steps: list[StepMetrics], attr: str) -> float | None:
    values = [val for step in steps if (val := _float_or_none(getattr(step, attr))) is not None]
    return float(median(values)) if values else None


def _col_range(steps: list[StepMetrics], attr: str) -> tuple[float, float] | None:
    values = [val for step in steps if (val := _float_or_none(getattr(step, attr))) is not None]
    return (min(values), max(values)) if values else None


def _fmt(value: float | None, spec: str = ".2f", suffix: str = "") -> str:
    return "—" if value is None else f"{value:{spec}}{suffix}"


def _fmt_range(steps: list[StepMetrics], attr: str, spec: str = ".2f", suffix: str = "", scale: float = 1.0) -> str:
    bounds = _col_range(steps, attr)
    med = _col_median(steps, attr)
    if bounds is None or med is None:
        return "—"
    low, high = bounds[0] * scale, bounds[1] * scale
    if abs(high - low) < 1e-6:
        return f"{med * scale:{spec}}{suffix}"
    return f"{low:{spec}} to {high:{spec}}{suffix} (med {med * scale:{spec}}{suffix})"


def _fmt_delta(a: float | None, b: float | None, spec: str = "+.2f", suffix: str = "") -> str:
    if a is None or b is None:
        return "—"
    return f"{b - a:{spec}}{suffix}"


def _fmt_pair(a: float | None, b: float | None, spec: str = ".2f", suffix: str = "") -> str:
    return f"{_fmt(a, spec, suffix)} → {_fmt(b, spec, suffix)}"


def _build_takeaways(left: SideData | None, right: SideData) -> list[str]:
    notes: list[str] = []
    if left is not None:
        d_l, d_r = _col_median(left.steps, "distance_est"), _col_median(right.steps, "distance_est")
        if d_l is not None and d_r is not None and d_l > 0 and abs(d_r - d_l) / d_l > 0.01:
            pct = (d_r - d_l) / d_l * 100
            notes.append(f"Distance changed by {d_r - d_l:+.0f} mm ({pct:+.1f}%): {d_l:.0f} → {d_r:.0f} mm.")
        lux_l, lux_r = _col_median(left.steps, "lux"), _col_median(right.steps, "lux")
        if (
            lux_l is not None
            and lux_r is not None
            and lux_l > 0
            and lux_r > 0
            and (lux_r / lux_l >= 2.0 or lux_l / lux_r >= 2.0)
        ):
            notes.append(f"Light changed sharply: {lux_l:.0f} → {lux_r:.0f} lux ({lux_r / lux_l:.1f}x).")
        for attr, label in (("lr_stops", "Left/right light"), ("tb_stops", "Top/bottom light")):
            v_l, v_r = _col_median(left.steps, attr), _col_median(right.steps, attr)
            if v_l is not None and v_r is not None and abs(v_r - v_l) >= 0.2:
                notes.append(f"{label} shifted by {v_r - v_l:+.2f} stops ({v_l:+.2f} → {v_r:+.2f}).")
        for attr, label in (("sideways", "Yaw"), ("upright", "Pitch"), ("roll", "Roll")):
            v_l, v_r = _col_median(left.steps, attr), _col_median(right.steps, attr)
            if v_l is not None and v_r is not None and abs(v_r - v_l) >= 0.5:
                notes.append(f"{label} shifted by {v_r - v_l:+.2f}° ({v_l:+.2f}° → {v_r:+.2f}°).")
    for doubt in right.doubts:
        notes.append(f"{right.label}: {doubt}")
    return notes


SUMMARY_ROWS: tuple[tuple[str, str, str, str, float], ...] = (
    ("Distance (est.)", "distance_est", ".0f", " mm", 1.0),
    ("Yaw / sideways (°)", "sideways", "+.2f", "°", 1.0),
    ("Pitch / upright (°)", "upright", "+.2f", "°", 1.0),
    ("Roll / tilt (°)", "roll", "+.2f", "°", 1.0),
    ("Left/right pos (mm)", "right", "+.0f", " mm", 1.0),
    ("Up/bottom pos (mm)", "below", "+.0f", " mm", 1.0),
    ("Light L/R (stops)", "lr_stops", "+.2f", "", 1.0),
    ("Light T/B (stops)", "tb_stops", "+.2f", "", 1.0),
    ("Lux (est.)", "lux", ".0f", "", 1.0),
    ("Paper brightness", "paper", ".0f", "%", 100.0),
)


def _render_setup_markdown(left: SideData | None, right: SideData, tolerance: float) -> list[str]:
    lines: list[str] = ["### Setup — Overall summary", ""]
    if left is None:
        lines.extend(["| Metric | Value |", "|---|---|"])
        for label, attr, spec, suffix, scale in SUMMARY_ROWS:
            lines.append(f"| {label} | {_fmt_range(right.steps, attr, spec, suffix, scale)} |")
        lines.extend(["", "### Setup — Step-by-step", ""])
        lines.append(
            "| Zoom (mm) | Dist (mm) | Yaw (°) | Pitch (°) | Roll (°) | "
            "Pos R (mm) | Pos B (mm) | Lux | Paper | Light LR | Light TB |"
        )
        lines.append("|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
        for s in right.steps:
            paper = _fmt(s.paper * 100 if s.paper is not None else None, ".0f", "%")
            lines.append(
                f"| {s.zoom:.1f} | {_fmt(s.distance_est, '.0f')} | {_fmt(s.sideways, '+.2f')} | "
                f"{_fmt(s.upright, '+.2f')} | {_fmt(s.roll, '+.2f')} | {_fmt(s.right, '+.0f')} | "
                f"{_fmt(s.below, '+.0f')} | {_fmt(s.lux, '.0f')} | {paper} | "
                f"{_fmt(s.lr_stops, '+.2f')} | {_fmt(s.tb_stops, '+.2f')} |"
            )
        return lines

    lines.extend([f"| Metric | {left.label} | {right.label} | Delta |", "|---|---|---|---|"])
    for label, attr, spec, suffix, scale in SUMMARY_ROWS:
        med_l, med_r = _col_median(left.steps, attr), _col_median(right.steps, attr)
        delta_spec = spec if spec.startswith("+") else f"+{spec}"
        delta = _fmt_delta(
            med_l * scale if med_l is not None else None,
            med_r * scale if med_r is not None else None,
            delta_spec,
            suffix,
        )
        lines.append(
            f"| {label} | {_fmt_range(left.steps, attr, spec, suffix, scale)} | "
            f"{_fmt_range(right.steps, attr, spec, suffix, scale)} | {delta} |"
        )
    lines.extend(["", "### Setup — Step-by-step", ""])
    lines.append(
        "| Zoom (mm) | Dist (mm) | Yaw (°) | Pitch (°) | Roll (°) | "
        "Pos R (mm) | Pos B (mm) | Lux | Light LR | Light TB |"
    )
    lines.append("|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for s_l, s_r in _pair_steps(left.steps, right.steps, tolerance):
        z_txt = f"{s_l.zoom:.1f} → {s_r.zoom:.1f}" if s_l else f"— → {s_r.zoom:.1f}"
        lines.append(
            f"| {z_txt} | {_fmt_pair(s_l.distance_est if s_l else None, s_r.distance_est, '.0f')} | "
            f"{_fmt_pair(s_l.sideways if s_l else None, s_r.sideways, '+.2f')} | "
            f"{_fmt_pair(s_l.upright if s_l else None, s_r.upright, '+.2f')} | "
            f"{_fmt_pair(s_l.roll if s_l else None, s_r.roll, '+.2f')} | "
            f"{_fmt_pair(s_l.right if s_l else None, s_r.right, '+.0f')} | "
            f"{_fmt_pair(s_l.below if s_l else None, s_r.below, '+.0f')} | "
            f"{_fmt_pair(s_l.lux if s_l else None, s_r.lux, '.0f')} | "
            f"{_fmt_pair(s_l.lr_stops if s_l else None, s_r.lr_stops, '+.2f')} | "
            f"{_fmt_pair(s_l.tb_stops if s_l else None, s_r.tb_stops, '+.2f')} |"
        )
    return lines


def _active_quality_columns(
    left: SideData | None,
    right: SideData,
) -> list[tuple[str, str]]:
    rows = (left.quality if left is not None else []) + right.quality
    return [
        (key, header)
        for key, header in QUALITY_COLUMNS
        if any(_float_or_none(row.get(key)) is not None for row in rows)
    ]


def _fmt_quality(value: str | None) -> str:
    parsed = _float_or_none(value)
    if parsed is None:
        return "—"
    return f"{parsed:.0f}" if abs(parsed) >= 100 else f"{parsed:.2f}"


def _name(row: dict[str, str]) -> str:
    return f"{row.get('camera', '')} {row.get('series', '')}".strip()


def _render_quality_markdown(left: SideData | None, right: SideData, tolerance: float) -> list[str]:
    if not right.quality and (left is None or not left.quality):
        return ["### Quality", "", "No `all-values.csv` found; run `realdetail measure` to include quality metrics."]
    columns = _active_quality_columns(left, right)
    if not columns:
        return ["### Quality", "", "No populated quality metrics matched the filter."]
    header = "| Camera | Focal (mm) | " + " | ".join(label for _, label in columns) + " |"
    align = "|---|---:|" + "|".join("---:" for _ in columns) + "|"
    lines = ["### Quality — Step-by-step", "", header, align]
    if left is None:
        for row in right.quality:
            focal = _fmt(_float_or_none(row.get("focal")), ".0f")
            vals = " | ".join(_fmt_quality(row.get(key)) for key, _ in columns)
            lines.append(f"| {_name(row)} | {focal} | {vals} |")
        return lines
    for r_l, r_r in _pair_quality(left.quality, right.quality, tolerance):
        f_l = _fmt(_float_or_none(r_l.get("focal")) if r_l is not None else None, ".0f")
        f_r = _fmt(_float_or_none(r_r.get("focal")), ".0f")
        vals = " | ".join(
            f"{_fmt_quality(r_l.get(key) if r_l is not None else None)} → {_fmt_quality(r_r.get(key))}"
            for key, _ in columns
        )
        lines.append(f"| {_name(r_r)} | {f_l} → {f_r} | {vals} |")
    return lines


def render_markdown(left: SideData | None, right: SideData, query: Query) -> str:
    """Renders check or comparison results as concise Markdown tables."""
    title = f"## Setup & quality check: {right.label}" if left is None else f"## Compare: {left.label} → {right.label}"
    lines = [title, ""]
    if query.only in ("all", "setup"):
        if right.steps or (left is not None and left.steps):
            lines.extend(_render_setup_markdown(left, right, query.tolerance))
        else:
            lines.append("No matching chart photos found for setup metrics.")
        lines.append("")
    if query.only in ("all", "quality"):
        lines.extend(_render_quality_markdown(left, right, query.tolerance))
        lines.append("")
    takeaways = _build_takeaways(left, right)
    if takeaways:
        lines.extend(["### Takeaways", ""])
        lines.extend(f"- {note}" for note in takeaways)
    return "\n".join(lines).rstrip()


def render_json(left: SideData | None, right: SideData, query: Query) -> str:
    """Renders check or comparison results as JSON."""
    payload: dict[str, object] = {
        "mode": "check" if left is None else "compare",
        "only": query.only,
        "right": {
            "label": right.label,
            "steps": [asdict(s) for s in right.steps],
            "quality": right.quality,
            "doubts": right.doubts,
        },
        "takeaways": _build_takeaways(left, right),
    }
    if left is not None:
        payload["left"] = {
            "label": left.label,
            "steps": [asdict(s) for s in left.steps],
            "quality": left.quality,
            "doubts": left.doubts,
        }
    return json.dumps(payload, indent=2)


def render_csv(left: SideData | None, right: SideData, query: Query) -> str:
    """Renders step-by-step setup metrics as CSV."""
    import io

    buf = io.StringIO()
    fields = [
        "side",
        "camera",
        "series",
        "zoom",
        "distance_est",
        "sideways",
        "upright",
        "roll",
        "right",
        "below",
        "lux",
        "paper",
        "lr_stops",
        "tb_stops",
    ]
    writer = csv.DictWriter(buf, fieldnames=fields)
    writer.writeheader()
    sides = [(right.label, right.steps)] if left is None else [(left.label, left.steps), (right.label, right.steps)]
    for side_label, steps in sides:
        for s in steps:
            if query.only == "quality":
                continue
            writer.writerow(
                {
                    "side": side_label,
                    "camera": s.camera,
                    "series": s.series,
                    "zoom": s.zoom,
                    "distance_est": s.distance_est,
                    "sideways": s.sideways,
                    "upright": s.upright,
                    "roll": s.roll,
                    "right": s.right,
                    "below": s.below,
                    "lux": s.lux,
                    "paper": s.paper,
                    "lr_stops": s.lr_stops,
                    "tb_stops": s.tb_stops,
                }
            )
    return buf.getvalue().rstrip()


def run(
    paths: list[Path],
    cameras: list[str],
    series: str,
    zoom: str,
    distance: float,
    paper: str,
    tolerance: float,
    only: Section,
    output_format: OutputFormat,
) -> str:
    """Loads one or two sides and formats the resulting report."""
    if only == "changes":
        if len(paths) != 2 or cameras or series or zoom or output_format != "markdown":
            raise ValueError("--only changes needs two measured folders, and no filter or other format")
        return changes.document(*paths)
    zoom_min, zoom_max = parse_zoom_range(zoom)
    if len(paths) == 1 and len(cameras) == 2:
        q_left = Query(cameras[0], series, zoom_min, zoom_max, distance, paper, tolerance, only)
        q_right = Query(cameras[1], series, zoom_min, zoom_max, distance, paper, tolerance, only)
        left: SideData | None = load_side(paths[0], q_left, label=cameras[0])
        right = load_side(paths[0], q_right, label=cameras[1])
        active_query = q_right
    elif len(paths) == 2:
        cam = cameras[0] if cameras else ""
        active_query = Query(cam, series, zoom_min, zoom_max, distance, paper, tolerance, only)
        left = load_side(paths[0], active_query)
        right = load_side(paths[1], active_query)
    elif len(paths) == 1:
        cam = cameras[0] if cameras else ""
        active_query = Query(cam, series, zoom_min, zoom_max, distance, paper, tolerance, only)
        left = None
        right = load_side(paths[0], active_query)
    else:
        raise ValueError("give one path to check, or two paths (or one path with two --camera values) to compare")
    if output_format == "json":
        return render_json(left, right, active_query)
    if output_format == "csv":
        return render_csv(left, right, active_query)
    return render_markdown(left, right, active_query)
