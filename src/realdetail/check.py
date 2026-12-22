# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy>=2", "scipy>=1.14", "rawpy>=0.24", "pillow>=11"]
# ///
"""Runs the steps of the camera check. The camera is reached only through `cdb`."""

import argparse
import json
import math
import subprocess
import sys
import time
from datetime import datetime
from fractions import Fraction
from pathlib import Path

HOME = Path.home() / ".cdb" / "checks"
REPO = Path(__file__).resolve().parents[4]
ORDER = ["dark", "flat", "flat-moved", "sharp", "controls"]
# Settings that would hide faults or change between photos.
PLAIN = [
    "file-format=raw",
    "slot-recording=both",
    "drive=single",
    "interval=off",
    "flash-compensation=0",
    "long-exposure-nr=off",
    "silent=off",
    "shutter-type=mechanical",
    "aps-c=off",
    "steadyshot=off",
]


class Stop(Exception):
    """A step that cannot go on, with what the person can do about it."""


def cdb(*arguments, seconds=60):
    binary = next(
        (p for p in (REPO / "target/release/cdb", REPO / "target/release/cdb.exe") if p.exists()), None
    )
    if not binary:
        raise Stop("cdb is not built: run `cargo build --release` in the repository")
    done = subprocess.run([binary, *arguments], capture_output=True, text=True, timeout=seconds)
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


def change(*assignments):
    """Sets what the camera accepts now, and returns what it does not."""
    refused = []
    for assignment in assignments:
        name, wanted = assignment.split("=", 1)
        if value(name) != wanted:
            try:
                cdb("set", assignment)
            except Stop as problem:
                refused.append(f"{assignment} ({problem})")
    return refused


def require(*assignments):
    refused = change(*assignments)
    if refused:
        raise Stop("the camera did not accept " + "; ".join(refused))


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

    def record(self, step, results):
        self.data["steps"][step] = results
        self.save()
        for item in results:
            print(f"[{item['status']}] {item['title']}: {item['text']}")

    def shoot(self, name, count=1):
        """Takes photos and returns their paths. Autofocus photos may take a second try."""
        folder = self.folder / name
        before = set(folder.glob("*"))
        cdb("shoot", str(folder), "--count", str(count), seconds=60 + 45 * count)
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


def manual():
    if value("mode") != "manual":
        raise Stop("turn the mode dial on top of the camera to M")


def start():
    link = HOME / "current"
    if link.exists():
        raise Stop(f"a check is already running in {link.read_text().strip()}: use `finish` first")
    manual()
    battery = prop("Total Battery Remaining")
    if battery is not None and 0 <= battery < 30:
        raise Stop(f"the battery is at {battery}%: charge it first")
    if ask("get", "aperture")["aperture"]["access"] != "rw":
        raise Stop("aperture is locked: turn the ring on the lens to A")
    folder = HOME / datetime.now().strftime("%Y-%m-%d-%H%M%S")
    folder.mkdir(parents=True)
    cdb("config", "save", str(folder / "before.toml"))
    session = Session(folder)
    session.data["lens"] = prop("Lens Model Name")
    session.save()
    link.write_text(str(folder))
    refused = change(*PLAIN)
    require("file-format=raw", "long-exposure-nr=off")
    print(f"Ready. Lens: {session.data['lens']}. Battery: {battery}%. Folder: {folder}")
    for item in refused:
        print(f"Note: could not set {item}")


def remaining():
    return [prop(f"Media SLOT{slot} Remaining number shots") for slot in (1, 2)]


def dark(session):
    import analysis as a

    require("focus-mode=manual", "iso=100", "shutter-speed=1/125")
    before = remaining()
    short = [load(p) for p in session.shoot("dark", 2)]
    if max(float(frame.mean()) for frame in short) > 0.01:
        raise Stop("light is reaching the sensor: put the lens cap on")
    results = [a.banding(short), a.noise(short)]
    require("iso=1600", "shutter-speed=10s")
    long = [load(p) for p in session.shoot("dark", 3)]
    leak, glow = a.light_leak(long)
    picture(glow, session.folder / "light-leak.png")
    results += [a.hot_pixels(long), leak]
    time.sleep(3)
    used = [b - n for b, n in zip(before, remaining())]
    good = all(count > 0 for count in used)
    text = f"shots left went down by {used[0]} on card 1 and {used[1]} on card 2 after 5 photos"
    results.append(a.result(a.OK if good else a.LOOK, "Both cards are written", text))
    session.record("dark", results)


def expose(session, name, aperture, iso, target=0.35):
    """Finds a shutter speed that makes the wall mid-bright, and returns that photo."""
    import numpy as np

    require(f"aperture={aperture}", f"iso={iso}")
    speed = nearest_speed(1 / 30)
    for _ in range(4):
        require(f"shutter-speed={speed}")
        frame = load(session.shoot(name)[0])
        level = float(np.percentile(frame[::7, ::7], 90))
        if 0.15 <= level <= 0.7:
            return frame, speed
        # A nearly white photo hides how bright the wall is, so go down in big steps.
        factor = 1 / 16 if level > 0.7 else target / max(level, 0.002)
        following = nearest_speed(seconds_of(speed) * factor)
        if following == speed:
            break
        speed = following
    raise Stop(f"the wall is too {'dark' if level < 0.15 else 'bright'} at f/{aperture}: change the light")


def flat(session):
    import analysis as a

    require("focus-mode=manual")
    narrow, slow = expose(session, "flat", 16, 100)
    wide, quick = expose(session, "flat", 2.8, 100)
    expected = 2 * math.log2(16 / 2.8) + math.log2(seconds_of(quick) / seconds_of(slow))
    results = [a.shading(wide, narrow), a.aperture_accuracy(wide, narrow, expected)]
    results.append(a.dead_pixels([wide, narrow]))
    # Same light in less time, so that the shutter moves as a narrow slit.
    gain = seconds_of(quick) / (1 / 2000)
    isos = [c for c in ask("explain", "iso")["choices"] if c.isdigit() and 100 <= int(c) <= 12800]
    iso = min(isos, key=lambda c: abs(math.log2(int(c) / (100 * gain))))
    require(f"iso={iso}", "shutter-speed=1/2000")
    results.append(a.shutter([load(p) for p in session.shoot("flat", 3)], wide))
    # The first photos may have been trials: keep the one that was used.
    import numpy as np

    np.save(session.folder / "flat.npy", narrow)
    session.record("flat", results)


def flat_moved(session):
    import analysis as a
    import numpy as np

    kept = session.folder / "flat.npy"
    if not kept.exists():
        raise Stop("run `flat` first")
    second, _ = expose(session, "flat-moved", 16, 100)
    outcome, spots, marks = a.dust(np.load(kept), second)
    picture(spots, session.folder / "dust.png", marks)
    session.record("flat-moved", [outcome])


def sharp(session):
    import analysis as a

    require("focus-mode=af-s", "focus-area=center")
    _, _ = expose(session, "sharp", 2.8, 100, 0.25)
    focused = [load(p) for p in session.shoot("sharp", 3)]
    results = [a.autofocus(focused)]
    # Manual focus keeps the distance autofocus found, for all four photos.
    require("focus-mode=manual")
    wide = [load(p) for p in session.shoot("sharp", 2)]
    speed = seconds_of(value("shutter-speed"))
    require("aperture=8", f"shutter-speed={nearest_speed(speed * (8 / 2.8) ** 2)}")
    narrow = [load(p) for p in session.shoot("sharp", 2)]
    results.append(a.lens(wide, narrow))
    session.record("sharp", results)


def controls(session):
    import analysis as a

    names = {"aperture": "front dial", "shutter-speed": "rear dial"}
    first = {name: value(name) for name in names}
    moved = set()
    print("Watching the dials for 40 seconds.", flush=True)
    end = time.monotonic() + 40
    while time.monotonic() < end and len(moved) < len(names):
        now = ask("get", *names)
        moved |= {name for name in names if now[name]["value"] != first[name]}
        time.sleep(0.3)
    results = []
    for name, dial in names.items():
        text = f"{name} {'changed' if name in moved else 'did not change'}"
        results.append(a.result(a.OK if name in moved else a.LOOK, dial.capitalize(), text))
    session.record("controls", results)


def note(session, status, title, text):
    """Adds something the person saw."""
    import analysis as a

    seen = [n for n in session.data["steps"].get("seen", []) if n["title"] != title]
    session.record("seen", [*seen, a.result(status, title, text)])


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


def finish(session):
    manual()
    before = str(session.folder / "before.toml")
    cdb("config", "apply", before)
    left = cdb("config", "diff", before).strip()
    if left != "nothing to change":
        raise Stop(f"some settings are not back yet:\n{left}")
    lines = [f"# Camera check, {session.folder.name[:10]}", "", f"Lens: {session.data.get('lens')}", ""]
    for step in [*ORDER, "seen"]:
        if step not in session.data["steps"]:
            lines.append(f"- not done: {step}")
        for item in session.data["steps"].get(step, []):
            lines.append(f"- **{item['status']}** {item['title']}: {item['text']}")
    lines += ["", f"{session.data.get('photos', 0)} test photos are on the cards; delete them on the camera."]
    report = session.folder / "report.md"
    report.write_text("\n".join(lines) + "\n")
    (session.folder / "flat.npy").unlink(missing_ok=True)
    (HOME / "current").unlink()
    print(report.read_text())
    print(f"All settings are back as they were. Report: {report}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    steps = parser.add_subparsers(dest="step", required=True)
    for name in ("selftest", "start", *ORDER, "status", "finish"):
        steps.add_parser(name)
    seen = steps.add_parser("note", help="add something the person saw")
    seen.add_argument("status", choices=["ok", "look", "problem"])
    seen.add_argument("title")
    seen.add_argument("text")
    options = parser.parse_args()
    actions = {
        "dark": dark,
        "flat": flat,
        "flat-moved": flat_moved,
        "sharp": sharp,
        "controls": controls,
        "finish": finish,
    }
    if options.step == "selftest":
        import selftest

        return 0 if selftest.main() else 1
    if options.step == "start":
        start()
    elif options.step == "note":
        note(current(), options.status, options.title, options.text)
    elif options.step == "status":
        session = current()
        print(session.folder, json.dumps(session.data["steps"], indent=2))
    else:
        session = current()
        if options.step not in ("finish",):
            manual()
        actions[options.step](session)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Stop as problem:
        sys.exit(f"stopped: {problem}")
