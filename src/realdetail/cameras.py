"""Compares cameras: one folder of chart photos for each gives report.html, report.md and all-values.csv.

FOLDER/names.json may describe the cameras, in the order of their colours:
{"folder of a camera": {"name": "...", "lenses": [24, 85], "changes lenses": true}}
`lenses` are the real focal lengths of a phone, whose other photos are cropped, or "zoom" for a
camera with one real lens. A camera that "changes lenses" gets one line for each lens that its
files name. Cameras without photos are listed as still to come. FOLDER/notes.md may hold
remarks, one on each line starting with "- ". FOLDER/light.json may give the light on the wall in
lux, for everything or for some folders: {"": 80, "a camera/jpeg-outside": 20000}.

Changing this file keeps the remembered measurements, because photos.py does the measuring.
"""

import csv
import functools
import hashlib
import json
import pickle
import re
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from realdetail import chart, page, photos, sharpness
from realdetail.photos import COLUMNS, CURVES, FINISHED, LINES, RAW, REAL, SMALL, VALUES
from realdetail.raw import exif

ROUND = re.compile(r"\d.*|round-\d+")  # folders that say when or at what zoom a photo was taken, not how
STABLE = 0.05  # rounds of a test may differ this much
DIAGONAL = 43.27  # mm, of the full-frame sensor that "35 mm equivalent" refers to


def series(path, folder):
    """Folders between the camera and the photo, such as jpeg-pro-mode, without numbers."""
    return " ".join(part for part in path.relative_to(folder).parts[1:-1] if not ROUND.fullmatch(part))


def lens(path):
    """What the file says: equivalent focal length or 0, name and zoom range of the lens, and the exposure."""
    try:
        if path.suffix.lower() in RAW:
            tags = exif(path)
        else:
            from PIL import Image
            from pillow_heif import register_heif_opener

            register_heif_opener()
            with Image.open(path) as image:
                tags = image.getexif().get_ifd(34665)
        found = tags.get(41989)
        reach = [round(float(mm), 1) for mm in (tags.get(42034) or ())[:2]]
        name = str(tags.get(42036) or "").strip("\0 ")
        speed = tags.get(34855)
        shot = {
            "seconds": float(tags.get(33434) or 0),
            "aperture": round(float(tags.get(33437) or 0), 1),
            "iso": int((speed[0] if isinstance(speed, tuple) else speed) or 0),
        }
        return float(found[0] if isinstance(found, tuple) else found or 0), name, reach, shot
    except OSError, SyntaxError, TypeError, ValueError, ZeroDivisionError:
        return 0.0, "", [], {"seconds": 0, "aperture": 0, "iso": 0}


def focal_length(written, seen, lenses=()):
    """What the file says if the photo agrees; some files leave out the camera's own zoom.

    `seen` depends on the exact distance, so it can be some percent wrong. Then it is the
    real lens in `lenses` that is almost the same, if there is one.
    """
    if abs(written / seen - 1) < 0.12:
        return written
    return next((mm for mm in lenses if abs(mm / seen - 1) < 0.04), seen)


def lux_of(path, light):
    """The light of the longest folder in `light` that holds the photo, or None."""
    fits = [folder for folder in light if not folder or path.is_relative_to(folder)]
    return light[max(fits, key=len)] if fits else None


def grouped(results, distance):
    """Photos with the same camera, lens, kind, size and focal length."""
    groups = defaultdict(list)
    for item in sorted(results, key=lambda r: str(r["path"])):
        focal = focal_length(item["stated"], DIAGONAL * distance / item["seen"], item["lenses"])
        for key in groups:
            same = key[:3] == (item["cam"], item["kind"], round(item["megapixels"])) and key[4] == item["series"]
            if same and abs(focal / key[3] - 1) < 0.05:
                groups[key].append(item)
                break
        else:
            key = (item["cam"], item["kind"], round(item["megapixels"]), focal, item["series"])
            groups[key].append(item)
    return groups


NOT_MEASURING = (
    "__init__.py",
    "cameras.py",
    "main.py",
    "session.py",
    "site.py",
)  # changes to these keep the remembered results


def known(job, *paths):
    """The result of `job` on these photos, kept beside them until a photo or this program changes."""
    paths = [Path(path) for path in paths]
    code = [p for p in sorted(Path(__file__).parent.glob("*.py")) if p.name not in NOT_MEASURING]
    program = hashlib.sha256(b"".join(p.read_bytes() for p in code))
    for path in paths:
        about = path.stat()
        program.update(f"{path} {about.st_size} {about.st_mtime_ns} ".encode())
    kept = paths[0].parent / ".measured" / f"{job.__name__}-{program.hexdigest()[:24]}"
    if kept.exists():
        return pickle.loads(kept.read_bytes())
    result = job(*paths)
    kept.parent.mkdir(exist_ok=True)
    part = kept.with_suffix(".part")
    part.write_bytes(pickle.dumps(result))
    part.replace(kept)
    return result


def workers(files):
    """How many photos to measure at once: large ones need several GB of memory each."""
    from PIL import Image
    from pillow_heif import register_heif_opener

    register_heif_opener()
    for path in files:
        try:
            if path.suffix.lower() in FINISHED:
                with Image.open(path) as image:
                    large = image.width * image.height > 3e7
            else:
                large = path.suffix.lower() == ".arw"
        except OSError:
            continue
        if large:
            return 2
    return 4


def report(folder, distance):
    """Measures everything in `folder`, and writes report.html, report.md and all-values.csv there."""
    names = known_cameras(folder)
    light = json.loads((folder / "light.json").read_text()) if (folder / "light.json").exists() else {}
    files = [p for p in sorted(folder.rglob("*")) if p.suffix.lower() in RAW | FINISHED]
    with ProcessPoolExecutor(max_workers=workers(files)) as pool:
        results = list(pool.map(functools.partial(known, photos.measure), files))
        for item in results:
            item["camera"] = item["path"].relative_to(folder).parts[0]
            item["series"] = series(item["path"], folder)
            item["stated"], item["lens"], item["reach"], item["shot"] = lens(item["path"])
            item["lux"] = lux_of(item["path"].relative_to(folder), light)
            about = names.get(item["camera"], {})
            item["lenses"] = about["lenses"] if isinstance(about.get("lenses"), list) else []
            # On a camera that changes lenses, every lens is compared on its own.
            changes = about.get("changes lenses")
            item["cam"] = f"{item['camera']} {item['lens'] or 'unknown lens'}" if changes else item["camera"]
        good = [item for item in results if "values" in item]
        groups = sorted(grouped(good, distance).items(), key=lambda g: (g[0][1], g[0][3] // 4, g[0][0], g[0][2]))
        pairs = {
            key: pool.submit(known, photos.noise_of, *(i["path"] for i in items[-2:]))
            for key, items in groups
            if len(items) > 1 and items[-1]["values"]
        }
        grains = {key: job.result() for key, job in pairs.items()}
    rows = [row(key, items, grains.get(key)) for key, items in groups]
    problems = [item for item in results if "problem" in item]
    marks = [{"doubt": doubtful(r), "limit": [n for n in SHARPNESS if at_limit(r, n)]} for r in rows]
    write(folder, [r | mark for r, mark in zip(rows, marks, strict=True)], problems, COLUMNS | REAL, names)
    rows = [r for r in rows if r["values"]["centre"] is not None or r["values"]["real"] is not None]
    text = "\n".join(document(rows, problems, folder))
    (folder / "report.md").write_text(text)
    with (folder / "all-values.csv").open("w", newline="") as file:
        writer = csv.writer(file)
        start = ["camera", "lens", "series", "kind", "megapixels", "focal", "photos", "spread", "scale"]
        writer.writerow([*start[:-2], "spread %", "px/mm", "seconds", "aperture", "iso", *VALUES.values()])
        for r in rows:
            writer.writerow(
                [*(r[name] for name in start), *r["shot"].values(), *(r["values"].get(name) for name in VALUES)]
            )
    return text


def unstable(items, score):
    """Whether the rounds of a test differ by more than STABLE: the camera changes its mind."""
    rounds = defaultdict(list)
    for item in items:
        number = next((part for part in item["path"].parts if part.startswith("round-")), "")
        if item["values"].get(score):
            rounds[number].append(item["values"][score])
    typical = [float(np.median(values)) for values in rounds.values()]
    return len(typical) > 1 and max(typical) / min(typical) - 1 > STABLE


def row(key, items, grain):
    cam, kind, megapixels, focal, series_name = key
    values = {}
    for name in VALUES:
        known = [item["values"][name] for item in items if item["values"].get(name) is not None]
        # Corners must have been measured in most of the photos.
        values[name] = float(np.median(known)) if len(known) * 2 > len(items) else None
    values |= {name: grain[name] if grain else None for name in ("grain", "blotches", "colour noise")}
    # Small sheets, as in ultra-wide photos, give only real detail.
    score = "real" if all(item["values"].get("real") for item in items if item["values"]) else "centre"
    scores = [item["values"][score] for item in items if item["values"].get(score)] or [1.0]
    typical = min(items, key=lambda item: abs((item["values"].get(score) or 0) - np.median(scores)))
    curves = [item["curves"] for item in items if item.get("curves")]
    names = [name for name in CURVES if curves and all(name in one for one in curves)]
    return {
        "cam": cam,
        "camera": items[0]["camera"],
        "lens": next((item["lens"] for item in items if item["lens"]), ""),
        "reach": next((item["reach"] for item in items if item["reach"]), []),
        "series": series_name,
        "kind": kind,
        "megapixels": megapixels,
        "focal": round(focal),
        "photos": len(items),
        "spread": round(100 * (max(scores) / min(scores) - 1), 1),
        "range": [min(scores), max(scores)] if score == "real" else None,
        "unstable": unstable(items, score),
        "scale": round(float(np.median([item["scale"] for item in items])), 2),
        "smoothed": bool(grain and grain["smoothed"]),
        "crop": typical["crop"],
        "corners": typical.get("corners") or next((i["corners"] for i in items if i.get("corners")), None),
        "shot": typical["shot"],
        "lux": typical["lux"],
        "view": typical["view"],
        "hung": typical.get("hung"),
        "lines": typical["lines"],
        "curves": {name: np.median([one[name] for one in curves], axis=0).round(4).tolist() for name in names},
        "values": values,
    }


SHARPNESS = ("centre", "corners", "worst", "peaked", "finest", "texture", "real")
DIGITS = {"grain": 2, "fringes": 2, "distortion": 1, "dark": 1, "halo": 1, "false": 1}
DIGITS |= {"colour noise": 2, "blotches": 1}


def at_limit(r, name):
    """Whether a sharpness is the most that the pixels can hold, so that the true value is higher or unknown."""
    value = r["values"].get(name)
    return name in SHARPNESS and value is not None and value >= 0.995 * r["lines"] / 2


def cell(r, name):
    value = r["values"].get(name)
    mark = "*" if name == "grain" and r["smoothed"] else "+" if at_limit(r, name) else ""
    return "-" if value is None else f"{value:.{DIGITS.get(name, 0)}f}{mark}"


def doubtful(r):
    return r["scale"] < SMALL or r["photos"] < 2 or r["spread"] > 15 or r["unstable"]


def label(r):
    doubt = " (?)" if doubtful(r) else ""
    return f"{r['focal']} | {r['cam']} {r['series']}{doubt}"


def table(rows, columns, last=()):
    """A markdown table; `last` has further titles and the keys of their values."""
    lines = [f"| mm | Camera | {' | '.join([*columns.values(), *(title for title, _ in last)])} |"]
    lines.append("|---" * (len(columns) + len(last) + 2) + "|")
    for r in rows:
        cells = [cell(r, name) for name in columns] + [str(r[key]) for _, key in last]
        lines.append(f"| {label(r)} | {' | '.join(cells)} |")
    return [*lines, ""]


def curves(rows):
    lines = [f"| mm | Camera | Contrast of | {' | '.join(map(str, LINES))} |", "|---" * (len(LINES) + 3) + "|"]
    for r in rows:
        for name, title in CURVES.items():
            lines.append(f"| {label(r)} | {title} | {' | '.join(cell(r, f'{name} {at}') for at in LINES)} |")
    return [*lines, ""]


def processing(rows):
    """What changes from RAW to the finished photo, where a camera has both for one lens."""
    names = ("centre", "corners", "texture", "real", "grain", "colour noise", "blotches")
    lines = []
    for r in rows:
        same = [o for o in rows if o["kind"] == "RAW" and o["cam"] == r["cam"]]
        same = [o for o in same if abs(o["focal"] / r["focal"] - 1) < 0.05]
        if r["kind"] == "RAW" or not same:
            continue
        raw = min(same, key=lambda o: abs(o["megapixels"] - r["megapixels"]))
        cells = []
        for name in names:
            before, after = raw["values"].get(name), r["values"].get(name)
            cells.append(f"x{after / before:.2f}" if before and after else "-")
        lines.append(f"| {label(r)} | {' | '.join(cells)} |")
    if not lines:
        return []
    titles = " | ".join((COLUMNS | REAL)[name] for name in names)
    return [f"| mm | Camera | {titles} |", "|---" * (len(names) + 2) + "|", *lines, ""]


def document(rows, problems, folder):
    lines = ["# Camera comparison", "", "Sharpness is in LW/PH (line widths per picture height): higher is better.", ""]
    for kind, title in (
        ("RAW", "RAW: lens and sensor"),
        ("finished", "Finished photos (HEIF or JPEG): everything the camera does"),
    ):
        chosen = [r for r in rows if r["kind"] == kind]
        if chosen:
            lines += [f"## {title}", ""]
            lines += table(chosen, COLUMNS, (("MP", "megapixels"), ("Photos", "photos"), ("Spread %", "spread")))
            lines += ["### Real or fake detail, halos, colours, noise and lens faults", "", *table(chosen, REAL)]
            lines += [f"### Whole curves: contrast in % at {LINES[0]} to {LINES[-1]} LW/PH", "", *curves(chosen)]
    changes = processing(rows)
    if changes:
        lines += ["## What processing does: finished photo compared with RAW", "", *changes]
    lines += [
        "- mm: 35 mm equivalent. What the file says, or measured from how much of the wall is visible.",
        "- +: the most that the pixels of the photo can hold. The true value is not known.",
        "- MTF50P: like MTF50, but less flattered by sharpening.",
        "- Texture: random printed dots compared with what was printed.",
        "- Real detail up to: at finer sizes, less than half of what the photo shows was really printed.",
        "  The rest is noise or invented. RAW files of a colour mosaic read lower than developed ones.",
        "- Texture kept: contrast of random dots compared with edges. Software that smooths away detail, or",
        "  sharpens only edges, gives less than the RAW file of the same lens. Printing costs a little too.",
        "- Halo strength and width: bright lines that sharpening draws around edges; 0 is honest.",
        "  Width is in thousandths of the picture height, only when the strength is over 3%.",
        "- False colours: colour in the black and white dots, in finished photos only.",
        "- Sideways vs upright: the difference in sharpness in the centre. Over 15% can be shake or a lens fault.",
        "- Left vs right, top vs bottom: positive means that the first is sharper. A camera that is not exactly",
        "  straight in front of the wall also causes this.",
        "- No sharpness can be higher than the number of pixels in the height. MTF10 often reaches it.",
        "- Grain: noise of the plain wall, for equal size and brightness. *: smoothed by software.",
        "- Blotches: 1 is fine grain; higher means that noise was smeared into larger spots.",
        "- Corners are those of the chart, not always of the photo. Dark corners include uneven light on the wall.",
        "- (?): uncertain, because the chart was small, there was one photo, or the photos differ by over 15%.",
        "- Finished photos have unknown contrast curves, so their numbers are less exact than those of RAW files.",
    ]
    if problems:
        lines += ["", "Not measured:"]
        lines += [f"- {item['path'].relative_to(folder)}: {item['problem']}" for item in problems]
    return [*lines, ""]


def printed():
    """The same part as it was printed."""
    left, top, width, height = (round(side * page.DOTS) for side in page.PIECE)
    sheet = chart.sheet(page.DOTS * 4).astype(np.float32) / 255
    rows, columns = (side // 4 * 4 for side in sheet.shape)
    sheet = sheet[:rows, :columns].reshape(rows // 4, 4, columns // 4, 4).mean((1, 3))
    y, x = sheet.shape[0] // 2 + top, sheet.shape[1] // 2 + left
    return page.jpeg(sheet[y : y + height, x : x + width] * 0.9)


def known_cameras(folder):
    file = Path(folder) / "names.json"
    return json.loads(file.read_text()) if file.exists() else {}


def lines_of(rows, names):
    """One line of the page for each camera, or for each lens of a camera that changes lenses."""
    for camera in dict.fromkeys([*names, *(r["camera"] for r in rows)]):
        about = names.get(camera, {"name": camera.replace("-", " ")})
        mine = [r for r in rows if r["camera"] == camera]
        for name in dict.fromkeys(r["cam"] for r in mine) or [camera]:
            glass = next((r["lens"] for r in mine if r["cam"] == name), "") if about.get("changes lenses") else ""
            yield {"id": name, "name": about["name"], "lenses": about.get("lenses", "zoom"), "lens": glass}


def write(folder, rows, problems, titles, names):
    """Writes report.html."""
    folder = Path(folder)
    file = folder / "notes.md"
    notes = [line[2:] for line in file.read_text().splitlines() if line[:2] == "- "] if file.exists() else []
    data = {
        "cameras": list(lines_of(rows, names)),
        "grid": sharpness.GRID.tolist(),
        "rows": rows,
        "notes": notes,
        "problems": [
            f"{names.get(p['camera'], {}).get('name', p['camera'])}, {p['path'].name}: {p['problem']}" for p in problems
        ],
        "titles": titles,
        "printed": printed(),
    }
    text = json.dumps(data, ensure_ascii=False, default=float).replace("<", "\\u003c")
    template = Path(__file__).with_name("page.html").read_text()
    (folder / "report.html").write_text(template.replace("/*DATA*/null", text))
