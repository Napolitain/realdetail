# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy>=2", "scipy>=1.14", "rawpy>=0.24", "pillow>=11", "pillow-heif>=0.20"]
# ///
"""Runs the steps of the camera check. The camera is reached only through `cdb`."""

import argparse
import json
import math
import re
import subprocess
import sys
import time
from datetime import datetime
from fractions import Fraction
from pathlib import Path

import phone
from stop import Stop

HOME = Path.home() / ".cdb" / "checks"
REPO = Path(__file__).resolve().parents[4]
KINDS = {
    "quick": "sensor, dust and the lens at both ends of its zoom",
    "full": "everything, with more photos and every zoom",
    "lens": "a lens you just bought or doubt",
    "sharpness": "only how sharp the lens and camera are together",
    "phone": "how sharp the lenses of an Android phone are; needs --zoom",
    "dust": "only whether the sensor needs cleaning",
}
# Used for every photo. The first lets shutter speed and aperture be set; the others
# would hide faults or change between photos. `cdb` puts them all back afterwards.
PLAIN = {
    "mode": "manual",
    "file-format": "raw",
    "slot-recording": "both",
    "drive": "single",
    "interval": "off",
    "long-exposure-nr": "off",
    "silent": "off",
    "shutter-type": "mechanical",
    "aps-c": "off",
    "steadyshot": "off",
    "focus-mode": "manual",
}
DIALS = ["aperture", "shutter-speed", "exposure-compensation", "iso"]


def cdb(*arguments, seconds=60):
    binary = next(
        (p for p in (REPO / "target/release/cdb", REPO / "target/release/cdb.exe") if p.exists()), None
    )
    if not binary:
        raise Stop("cdb is not built: run `cargo build --release` in the repository")
    done = subprocess.run([binary, *arguments], capture_output=True, text=True, timeout=seconds, check=False)
    if done.returncode:
        raise Stop(f"cdb {arguments[0]}: {done.stderr.strip() or done.stdout.strip()}")
    return done.stdout


def ask(*arguments):
    return json.loads(cdb("--json", *arguments))


def value(name):
    return ask("get", name)[name]["value"]


def prop(name):
    found = ask("props", name)
    return found[0]["current"] if found else None


def seconds_of(speed):
    return float(Fraction(speed.removesuffix("s")))


def nearest_speed(wanted):
    choices = [c for c in ask("explain", "shutter-speed")["choices"] if c[0].isdigit()]
    return min(choices, key=lambda c: abs(math.log2(seconds_of(c) / wanted)))


class Session:
    def __init__(self, folder):
        self.folder = folder
        self.file = folder / "results.json"
        self.data = json.loads(self.file.read_text()) if self.file.exists() else {"steps": {}}

    def save(self):
        self.file.write_text(json.dumps(self.data, indent=2))

    @property
    def kind(self):
        return self.data.get("kind", "quick")

    def zooms(self):
        """Focal lengths to test, from the lens name, such as 24-70mm or 85mm."""
        if self.data.get("zooms"):
            return self.data["zooms"]
        named = re.search(r"(\d+)(?:-(\d+))?mm", self.data.get("lens") or "")
        if not named:
            return []
        low, high = int(named[1]), int(named[2] or named[1])
        if low == high:
            return [low]
        between = [z for z in (24, 35, 50, 70, 100, 135, 200, 300, 400) if low * 1.15 < z < high / 1.15]
        return [low, high] if self.kind == "quick" else [low, *between, high]

    def order(self):
        """The steps of this kind of check."""
        lens = [f"lens-{zoom}" for zoom in self.zooms()]
        return {
            "quick": ["dark", "flat", "flat-moved", *lens, "seen"],
            "full": ["dark", "flat", "flat-moved", *lens, "front-dial", "rear-dial", "seen"],
            "lens": ["flat", *lens, "seen"],
            "sharpness": lens,
            "phone": lens,
            "dust": ["flat", "flat-moved"],
        }[self.kind]

    def record(self, step, results):
        import advice

        results = advice.confirm(results, self.data["steps"].get(step, []))
        self.data["steps"][step] = results
        self.save()
        for item in results:
            print(f"[{item['status']}, {item['sure']}] {item['title']}: {item['text']}")
            if advice.action(item):
                print(f"    To do: {advice.action(item)}")
        left = [name for name in self.order() if name not in self.data["steps"]]
        print(f"Steps left: {', '.join(left) or 'none, use finish'}")

    def shoot(self, name, count=1, **settings):
        """Takes photos with temporary settings and returns their paths."""
        folder = self.folder / name
        before = set(folder.glob("*"))
        chosen = PLAIN | {key.replace("_", "-"): value for key, value in settings.items()}
        pairs = [f"{key}={value}" for key, value in chosen.items()]
        cdb("shoot", str(folder), "--count", str(count), "--with", *pairs, seconds=90 + 45 * count)
        taken = sorted(set(folder.glob("*")) - before)
        raw = [path for path in taken if path.suffix.lower() == ".arw"]
        if len(raw) != count:
            raise Stop(f"expected {count} RAW photos in {folder}, found {len(raw)}")
        self.data["photos"] = self.data.get("photos", 0) + count
        self.save()
        return raw


def load(path):
    import numpy as np
    import rawpy

    with rawpy.imread(str(path)) as raw:
        size = raw.sizes
        top, left = getattr(size, "crop_top_margin", 0), getattr(size, "crop_left_margin", 0)
        height, width = getattr(size, "crop_height", 0), getattr(size, "crop_width", 0)
        image = raw.raw_image
        if 0 < height <= image.shape[0] - top and 0 < width <= image.shape[1] - left:
            image = image[top : top + height, left : left + width]
        black = float(np.mean(raw.black_level_per_channel))
        return (image.astype(np.float32) - black) / (float(raw.white_level) - black)


def current():
    link = HOME / "current"
    if not link.exists():
        raise Stop("no check is running: use `start` first")
    return Session(Path(link.read_text().strip()))


def start(kind, zooms=()):
    link = HOME / "current"
    if link.exists():
        raise Stop(f"a check is already running in {link.read_text().strip()}: use `finish` first")
    if kind == "phone":
        begin_phone(zooms)
        return
    battery = prop("Total Battery Remaining")
    if battery is not None and 0 <= battery < 30:
        raise Stop(f"the battery is at {battery}%: charge it first")
    if ask("get", "aperture")["aperture"]["access"] != "rw" and value("mode") == "aperture-priority":
        raise Stop("aperture is locked: turn the ring on the lens to A")
    session = create(kind, zooms, prop("Lens Model Name"))
    print(f"Ready. Lens: {session.data['lens']}. Battery: {battery}%. Folder: {session.folder}")
    print(f"Steps: {', '.join(session.order())}")


def create(kind, zooms, name):
    folder = HOME / datetime.now().strftime("%Y-%m-%d-%H%M%S")
    folder.mkdir(parents=True)
    session = Session(folder)
    session.data |= {"kind": kind, "zooms": list(zooms), "lens": name}
    session.save()
    (HOME / "current").write_text(str(folder))
    return session


def begin_phone(zooms):
    if not zooms:
        raise Stop("say which lenses to test, as 35 mm equivalents, such as --zoom 14 35 85")
    try:
        name = phone.connect()
    except Stop as problem:
        name = "phone"
        print(f"Only photos given with --files can be measured: {problem}")
    session = create("phone", zooms, name)
    print(f"Ready. Phone: {name}. Folder: {session.folder}")
    print(f"Steps: {', '.join(session.order())}")


def remaining():
    return [prop(f"Media SLOT{slot} Remaining number shots") for slot in (1, 2)]


def dark(session):
    import analysis as a

    before = remaining()
    short = [load(p) for p in session.shoot("dark", 2, iso=100, shutter_speed="1/125")]
    if max(float(frame.mean()) for frame in short) > 0.01:
        raise Stop("light is reaching the sensor: put the lens cap on")
    results = [a.banding(short), a.noise(short, 100)]
    full = session.kind == "full"
    for iso in (1600, 6400) if full else ():
        pair = session.shoot("dark", 2, iso=iso, shutter_speed="1/125")
        results.append(a.noise([load(p) for p in pair], iso))
    count = 5 if full else 3
    long = [load(p) for p in session.shoot("dark", count, iso=1600, shutter_speed="10s")]
    leak, glow = a.light_leak(long)
    picture(glow, session.folder / "light-leak.png")
    results += [a.hot_pixels(long), leak]
    time.sleep(3)
    used = [b - n for b, n in zip(before, remaining())]
    good = all(count > 0 for count in used)
    text = f"shots left went down by {used[0]} on card 1 and {used[1]} on card 2"
    results.append(a.result(a.OK if good else a.LOOK, "Both cards are written", text))
    session.record("dark", results)


def expose(session, name, aperture, target=0.35, **settings):
    """Finds a shutter speed that makes the wall mid-bright, and returns that photo."""
    import numpy as np

    # The last exposure in the same light tells what this one needs.
    known = session.data.get("light", {}).get(name.split("-")[0])
    speed = nearest_speed(known * float(aperture) ** 2 if known else 1 / 30)
    for _ in range(4):
        photo = session.shoot(name, aperture=aperture, iso=100, shutter_speed=speed, **settings)
        frame = load(photo[0])
        level = float(np.percentile(frame[::7, ::7], 90))
        if 0.15 <= level <= 0.7:
            light = seconds_of(speed) / float(aperture) ** 2 * target / level
            session.data.setdefault("light", {})[name.split("-")[0]] = light
            session.save()
            return frame, speed
        # A nearly white photo hides how bright the wall is, so go down in big steps.
        factor = 1 / 16 if level > 0.7 else target / max(level, 0.002)
        following = nearest_speed(seconds_of(speed) * factor)
        if following == speed:
            break
        speed = following
    raise Stop(f"the subject is too {'dark' if level < 0.15 else 'bright'} at f/{aperture}: change the light")


def averaged(session, name, first, speed, aperture):
    """In a full check, adds two photos to lower the noise."""
    if session.kind != "full":
        return first
    more = session.shoot(name, 2, aperture=aperture, iso=100, shutter_speed=speed)
    return (first + load(more[0]) + load(more[1])) / 3


def flat(session):
    import analysis as a
    import numpy as np

    narrow, slow = expose(session, "flat", 16)
    narrow = averaged(session, "flat", narrow, slow, 16)
    np.save(session.folder / "flat.npy", narrow)
    if session.kind == "dust":
        session.record("flat", [])
        return
    widest = min(ask("explain", "aperture")["choices"], key=float)
    wide, quick = expose(session, "flat", widest)
    expected = 2 * math.log2(16 / float(widest)) + math.log2(seconds_of(quick) / seconds_of(slow))
    results = [a.shading(wide, narrow), a.aperture_accuracy(wide, narrow, expected)]
    results.append(a.dead_pixels([wide, narrow]))
    # Same light in less time, so that the shutter moves as a narrow slit.
    gain = seconds_of(quick) / (1 / 2000)
    isos = [c for c in ask("explain", "iso")["choices"] if c.isdigit() and 100 <= int(c) <= 12800]
    iso = min(isos, key=lambda c: abs(math.log2(int(c) / (100 * gain))))
    fast = session.shoot("flat", 3, aperture=widest, iso=iso, shutter_speed="1/2000")
    results.append(a.shutter([load(p) for p in fast], wide))
    session.record("flat", results)


def flat_moved(session):
    import analysis as a
    import numpy as np

    kept = session.folder / "flat.npy"
    if not kept.exists():
        raise Stop("run `flat` first")
    second, speed = expose(session, "flat-moved", 16)
    second = averaged(session, "flat-moved", second, speed, 16)
    outcome, spots, marks = a.dust(np.load(kept), second)
    picture(spots, session.folder / "dust.png", marks)
    session.record("flat-moved", [outcome])


def zoom_now():
    return (prop("Zoom Distance") or 0) / 1000


def zoom(target):
    """Waits until the person has turned the zoom ring to `target` mm."""
    print(f"Turn the zoom ring to {target} mm. Watching for 60 seconds.", flush=True)
    end, steady = time.monotonic() + 60, 0
    while time.monotonic() < end:
        now = zoom_now()
        steady = steady + 1 if abs(now / target - 1) <= 0.03 else 0
        if steady >= 4:
            print(f"Good: {now:.0f} mm.")
            return
        time.sleep(0.3)
    raise Stop(f"the lens is at {zoom_now():.0f} mm instead of {target} mm")


def lens(session, focal, far=False, centre=False):
    """Photographs the chart at one zoom. Says how to move the camera if needed."""
    import analysis as a
    import chart
    import extras
    import sharpness

    now = zoom_now()
    if now and abs(now / focal - 1) > 0.05:
        raise Stop(f"the lens is at {now:.0f} mm: use `zoom {focal}` first")
    widest = min(ask("explain", "aperture")["choices"], key=float)
    name = f"lens-{focal}"
    focus = {"focus_mode": "af-s", "focus_area": "center"}
    frame, speed = expose(session, name, widest, 0.45, **focus)
    green = a.planes(frame)[1]
    found = chart.locate_middle(green) if centre else chart.locate(green)
    if centre and not found:
        raise Stop("the middle sheet is not clearly visible: point the camera at it")
    moves = [] if centre else chart.guide(found, green.shape, focal, chart.FAR if far else chart.NEAR)
    if moves:
        raise Stop("the camera is not in the right place yet: " + "; ".join(moves))

    def measure(paths, edges=None):
        return [sharpness.measure(load(path), found, details=edges) for path in paths]

    # Focus again for each photo: the best one shows the lens, the spread the autofocus.
    again = session.shoot(name, 1, aperture=widest, iso=100, shutter_speed=speed, **focus)
    again += session.shoot(name, 1, aperture=widest, iso=100, shutter_speed=speed, **focus)
    edges = {widest: []}
    focused = [sharpness.measure(frame, found, details=edges[widest]), *measure(again, edges[widest])]
    # Manual focus keeps the last distance; smaller apertures forgive small errors.
    others = {}
    for aperture in ("8",) if session.kind == "quick" else ("4", "5.6", "8", "11"):
        slower = nearest_speed(seconds_of(speed) * (float(aperture) / float(widest)) ** 2)
        pair = session.shoot(name, 2, aperture=aperture, iso=100, shutter_speed=slower)
        edges[aperture] = []
        others[aperture] = measure(pair, edges[aperture])
    fringes = {} if centre else a.color_fringes(load(pair[0]), chart.windows(found, green.shape))
    limits = {aperture: sharpness.limit(aperture, frame.shape[1]) for aperture in (widest, *others)}
    results, table = a.lens(focused, others, limits, fringes, focal, centre)
    extra = None
    if table:
        best = max(table, key=lambda aperture: table[aperture]["centre"])
        extra = extras.collect([load(path) for path in again], found, seconds_of(speed), edges[best], fringes)
    session.data.setdefault("sharpness", {})[str(focal)] = {
        "extra": extra,
        "share": None if centre else chart.share(found, green),
        "limits": {aperture: round(value, 1) for aperture, value in limits.items()},
        "measured": table,
        "height": chart.SENSOR * frame.shape[0] / frame.shape[1],
    }
    session.record(name, results)


def dial(session, step):
    """Waits for the person to turn a dial, then undoes what it changed."""
    import analysis as a

    saved = session.folder / "before-dial.toml"
    cdb("config", "save", str(saved))
    first = {name: value(name) for name in DIALS}
    print("Watching for 60 seconds.", flush=True)
    end, moved = time.monotonic() + 60, []
    while time.monotonic() < end and not moved:
        time.sleep(0.3)
        now = ask("get", *DIALS)
        moved = [name for name in DIALS if now[name]["value"] != first[name]]
    time.sleep(3)  # Let the person stop turning.
    cdb("config", "apply", str(saved))
    text = f"{', '.join(moved) or 'nothing'} changed"
    title = step.replace("-", " ").capitalize()
    session.record(step, [a.result(a.OK if moved else a.LOOK, title, text)])


def note(session, status, title, text):
    """Adds something the person saw."""
    import analysis as a

    seen = [n for n in session.data["steps"].get("seen", []) if n["title"] != title]
    session.data["steps"]["seen"] = [*seen, a.result(status, title, text, "seen by you")]
    session.save()
    print("Noted.")


def picture(image, path, marks=()):
    """Saves a strongly contrasted picture, with circles around the marks."""
    import numpy as np
    from PIL import Image, ImageDraw

    low, high = np.percentile(image, [0.5, 99.5])
    grey = np.clip((image - low) / max(high - low, 1e-6), 0, 1) * 255
    drawing = Image.fromarray(grey.astype("uint8")).convert("RGB").resize((1584, 1056))
    scale = 1584 / (image.shape[1] * 4)
    for x, y, _ in marks:
        x, y = x * scale, y * scale
        ImageDraw.Draw(drawing).ellipse((x - 14, y - 14, x + 14, y + 14), outline="red", width=2)
    drawing.save(path)


def previous(session):
    """The latest finished check made with the same lens."""
    for folder in sorted(HOME.glob("20*"), reverse=True):
        if folder.name < session.folder.name and (folder / "report.md").exists():
            data = json.loads((folder / "results.json").read_text())
            if data.get("lens") == session.data.get("lens"):
                return data
    return None


def finish(session):
    import advice

    order = session.order()
    done = [step for step in order if step in session.data["steps"]]
    missing = [step for step in order if step not in done]
    text = advice.report(session.folder.name, session.data, previous(session), done, missing)
    report = session.folder / "report.md"
    report.write_text(text)
    (session.folder / "flat.npy").unlink(missing_ok=True)
    (HOME / "current").unlink()
    print(text)
    print(f"Report: {report}")


def compare(names, zoom):
    """Puts two finished checks side by side: by default the latest Sony and phone ones."""
    import extras

    def comparable(folder):
        file = folder / "results.json"
        if not file.exists() or not (folder / "report.md").exists():
            return None
        data = json.loads(file.read_text())
        zooms = [z for z, entry in data.get("sharpness", {}).items() if entry.get("extra")]
        near = [z for z in zooms if abs(int(z) / zoom - 1) <= 0.1]
        return (data, min(near, key=lambda z: abs(int(z) - zoom))) if near else None

    if names:
        chosen = [comparable(HOME / name) for name in names]
    else:
        every = [found for folder in sorted(HOME.glob("20*"), reverse=True) if (found := comparable(folder))]
        phones = [found for found in every if found[0]["kind"] == "phone"]
        cameras = [found for found in every if found[0]["kind"] != "phone"]
        chosen = [next(iter(cameras), None), next(iter(phones), None)]
    if None in chosen:
        raise Stop(f"both need a finished check with a good measurement at about {zoom} mm")
    text = extras.compare(chosen[0][0], chosen[1][0], chosen[0][1], chosen[1][1])
    file = HOME / f"compare-{datetime.now().strftime('%Y-%m-%d-%H%M%S')}.md"
    file.write_text(text)
    print(text)
    print(f"Saved: {file}")
    return text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    steps = parser.add_subparsers(dest="step", required=True)
    for name in ("dark", "flat", "flat-moved", "front-dial", "rear-dial", "status", "finish"):
        steps.add_parser(name)
    tests = steps.add_parser("selftest", help="test this program without a camera")
    tests.add_argument("part", nargs="?", default="all", choices=["all", "measurements", "camera", "phone"])
    begin = steps.add_parser("start", help="begin a check")
    begin.add_argument("kind", choices=KINDS, help="; ".join(f"{k}: {v}" for k, v in KINDS.items()))
    begin.add_argument("--zoom", type=int, nargs="+", default=[], help="only these focal lengths")
    printed = steps.add_parser("chart", help="write the test chart to print")
    printed.add_argument("file", type=Path)
    steps.add_parser("zoom").add_argument("focal", type=int)
    fixed = steps.add_parser("lens")
    fixed.add_argument("focal", type=int)
    pocket = steps.add_parser("phone", help="measure one lens of an Android phone")
    pocket.add_argument("focal", type=int, help="its 35 mm equivalent")
    pocket.add_argument("--files", type=Path, nargs="+", default=[], help="RAW photos already on this computer")
    for one in (fixed, pocket):
        one.add_argument("--far", action="store_true", help="accept a chart that fills only half of the width")
        one.add_argument("--centre", action="store_true", help="measure only the middle sheet")
    folder = steps.add_parser("photos", help="measure a folder of chart photos, one folder for each camera")
    folder.add_argument("folder", type=Path)
    folder.add_argument("--distance", type=float, default=2210, help="mm from the lens to the wall")
    pair = steps.add_parser("compare", help="two finished checks side by side")
    pair.add_argument("zoom", type=int, help="35 mm equivalent, such as 35")
    pair.add_argument("--checks", nargs=2, default=[], help="names of their folders")
    seen = steps.add_parser("note", help="add something the person saw")
    seen.add_argument("status", choices=["ok", "look", "problem"])
    seen.add_argument("title")
    seen.add_argument("text")
    options = parser.parse_args()
    actions = {
        "dark": dark,
        "flat": flat,
        "flat-moved": flat_moved,
        "lens": lambda session: lens(session, options.focal, options.far, options.centre),
        "phone": lambda session: phone.lens(session, options.focal, options.files, options.far, options.centre),
        "front-dial": lambda session: dial(session, "front-dial"),
        "rear-dial": lambda session: dial(session, "rear-dial"),
        "finish": finish,
    }
    if options.step == "selftest":
        import selftest
        import simulate

        good = [selftest.main()] if options.part in ("all", "measurements") else []
        good += [simulate.main(options.part)] if options.part != "measurements" else []
        return 0 if all(good) else 1
    if options.step == "start":
        start(options.kind, options.zoom)
    elif options.step == "chart":
        import chart

        chart.make(options.file)
        print(f"Wrote {options.file}: instructions and five sheets, A4")
    elif options.step == "photos":
        import cameras

        print(cameras.report(options.folder.expanduser(), options.distance))
    elif options.step == "compare":
        compare(options.checks, options.zoom)
    elif options.step == "zoom":
        zoom(options.focal)
    elif options.step == "note":
        note(current(), options.status, options.title, options.text)
    elif options.step == "status":
        session = current()
        print(f"{session.kind} check in {session.folder}")
        for step in session.order():
            print(f"- {step}: {'done' if step in session.data['steps'] else 'to do'}")
    else:
        actions[options.step](current())
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Stop as problem:
        sys.exit(f"stopped: {problem}")
