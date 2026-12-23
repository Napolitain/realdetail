"""Sharpness of an Android phone, from RAW photos of the same chart.

The phone is reached only through `adb`, and only to list and copy photos and to press
the shutter with a volume key. Nothing on it is changed or deleted.
"""

import subprocess
import time
from pathlib import Path

from stop import Stop

FOLDERS = "/sdcard/DCIM /sdcard/Pictures"
SHUTTER = "25"  # Volume down, which takes a photo in most camera apps.
DIAGONAL = 43.27  # mm, of the full-frame sensor that "35 mm equivalent" refers to
PHOTOS = 3


def adb(*arguments, seconds=60):
    try:
        done = subprocess.run(["adb", *arguments], capture_output=True, text=True, timeout=seconds, check=False)
    except FileNotFoundError:
        raise Stop("adb is not installed: install Android platform-tools") from None
    except subprocess.TimeoutExpired:
        raise Stop("the phone does not answer: unlock it and check the cable") from None
    if done.returncode:
        raise Stop(f"adb {arguments[0]}: {done.stderr.strip() or done.stdout.strip()}")
    return done.stdout


def connect():
    """Checks that exactly one phone is ready, and returns its model."""
    states = [line.split()[1] for line in adb("devices").splitlines()[1:] if len(line.split()) > 1]
    if not states:
        raise Stop("no phone found: connect it by USB and turn on USB debugging in Developer options")
    if len(states) > 1:
        raise Stop("more than one Android device is connected: leave only the phone to test")
    if states[0] == "unauthorized":
        raise Stop("unlock the phone and accept 'Allow USB debugging'")
    if states[0] != "device":
        raise Stop(f"the phone is {states[0]}: unplug it and connect it again")
    names = [adb("shell", "getprop", f"ro.product.{key}").strip() for key in ("manufacturer", "model")]
    return " ".join(name for name in names if name) or "phone"


def listed():
    """Sizes of all photos on the phone, by path."""
    command = f"find {FOLDERS} -type f \\( -iname '*.dng' -o -iname '*.jp*g' -o -iname '*.hei*' \\)"
    found = adb("shell", f"{command} -exec stat -c '%s %n' {{}} + 2>/dev/null || true")
    lines = (line.split(" ", 1) for line in found.splitlines())
    return {parts[1]: int(parts[0]) for parts in lines if len(parts) == 2 and parts[0].isdigit()}


def shoot(folder):
    """Takes one photo and copies its RAW file here."""
    before = listed()
    adb("shell", "input", "keyevent", SHUTTER)
    sizes, others = {}, False
    for wait in (12, 60):
        end = time.monotonic() + wait
        while time.monotonic() < end:
            time.sleep(1)
            new = {path: size for path, size in listed().items() if path not in before}
            raw = {path: size for path, size in new.items() if path.lower().endswith(".dng") and size}
            others = others or len(new) > len(raw)
            # Copy only once the phone has finished writing it.
            if raw and raw == sizes:
                path = max(raw)
                folder.mkdir(parents=True, exist_ok=True)
                target = folder / Path(path).name
                if target.exists():
                    raise Stop(f"{target} already exists")
                adb("pull", path, str(target), seconds=180)
                return target
            sizes = raw
        if others:
            raise Stop("the phone saved a photo but no RAW file: choose Pro mode and turn on RAW")
        if wait == 12:
            print("The volume key took no photo. Tap the shutter on the phone, with a 2 second timer.", flush=True)
    raise Stop("no new photo appeared: open the camera app in Pro mode with RAW on")


def exif(path):
    """The tags of a DNG file, without decoding the photo."""
    from PIL.TiffImagePlugin import ImageFileDirectory_v2

    with open(path, "rb") as file:
        first = ImageFileDirectory_v2(file.read(8))
        file.seek(first.next)
        first.load(file)
        tags = dict(first)
        if 34665 in tags:
            file.seek(0)
            second = ImageFileDirectory_v2(file.read(8))
            file.seek(tags[34665])
            second.load(file)
            tags |= dict(second)
    return tags


def details(tags, chosen, share=0.8):
    """Aperture, equivalent focal length, and width of the sensor in mm.

    `share` is width by diagonal: 0.8 for the 4:3 sensors of phones.

    Some phones leave out the equivalent focal length: then it is the `chosen` lens.
    """

    def number(tag):
        found = tags.get(tag)
        found = found[0] if isinstance(found, tuple) else found
        return float(found) if found else 0.0

    aperture, real, equivalent = number(33437), number(37386), number(41989) or float(chosen)
    if not (aperture and real):
        raise Stop("the RAW file does not say its aperture and focal length, so its sensor size is unknown")
    return {
        "aperture": f"{aperture:.2f}".rstrip("0").rstrip("."),
        "focal": equivalent,
        "seconds": number(33434),
        "sensor": real / equivalent * DIAGONAL * share,
    }


def with_green(frame, green):
    """Keeps the green of every pixel next to a photo that has it, for finer measurements."""
    import numpy as np

    class Developed(np.ndarray):
        green = colours = None

    photo = frame.view(Developed)
    photo.green = green
    return photo


def mosaic(image, pattern, black, white, flip):
    """Brightness from 0 to 1, upright, and always starting with a red pixel."""
    import numpy as np

    image = image.astype(np.float32)
    if image.ndim == 3:
        # Already developed into colours: keep one colour for each pixel, like a sensor.
        image = (image[..., :3] - np.float32(black[:3])) / (white - np.float32(black[:3]))
        full = image[..., 1]
        flat = full.copy()
        flat[0::2, 0::2], flat[1::2, 1::2] = image[0::2, 0::2, 0], image[1::2, 1::2, 2]
        rows, columns = (side // 2 * 2 for side in flat.shape)
        if flip == 3:
            # Turned around, the colours start with blue: lay them out again instead.
            return mosaic(np.ascontiguousarray(image[::-1, ::-1]), None, [0, 0, 0], 1.0, 0)
        return with_green(flat[:rows, :columns], full[:rows, :columns])
    else:
        if pattern is None or pattern.shape != (2, 2):
            raise Stop("this RAW file has an unusual colour layout that cannot be measured")
        for row in (0, 1):
            for column in (0, 1):
                level = black[pattern[row, column]]
                image[row::2, column::2] = (image[row::2, column::2] - level) / (white - level)
    if flip == 3:
        rows, columns = image.shape
        image = image[::-1, ::-1]
        pattern = np.array([[pattern[(rows - 1 - r) % 2, (columns - 1 - c) % 2] for c in (0, 1)] for r in (0, 1)])
    row, column = np.argwhere(pattern == 0)[0]
    if pattern[1 - row, 1 - column] != 2:
        raise Stop("this RAW file has an unusual colour layout that cannot be measured")
    image = image[row:, column:]
    return image[: image.shape[0] // 2 * 2, : image.shape[1] // 2 * 2]


def load(path, chosen):
    """The photo and what the file says about the lens."""
    import rawpy

    tags = exif(path)
    about = details(tags, chosen)
    try:
        with rawpy.imread(str(path)) as raw:
            image = raw.raw_image_visible
            black = list(raw.black_level_per_channel)
            white = float(raw.white_level)
            if image.ndim == 3:
                # Developed photos can be stored much darker than they are: BaselineExposure (DNG tag 50730)
                # says by how many stops. iPhones store them 7 times darker.
                white /= 2 ** max(float(tags.get(50730) or 0), 0)
            frame = mosaic(image, raw.raw_pattern, black, white, raw.sizes.flip)
    except rawpy.LibRawError as problem:
        raise Stop(f"cannot read {Path(path).name}: {problem}") from None
    return frame, about


def lens(session, focal, files=(), far=False, centre=False):
    """Measures one lens of the phone, from new photos or from `files`."""
    import analysis as a
    import chart
    import extras
    import numpy as np
    import sharpness

    name = f"lens-{focal}"
    if name not in session.order():
        raise Stop(f"{focal} mm is not part of this check: {', '.join(session.order())}")
    if not files:
        connect()
    taken, frames, edges, count = [], [], [], len(files) or PHOTOS
    for number in range(count):
        frame, about = load(files[number] if files else shoot(session.folder / name), focal)
        if not files:
            session.data["photos"] = session.data.get("photos", 0) + 1
            session.save()
        if abs(about["focal"] / focal - 1) > 0.1:
            raise Stop(f"the phone used its {about['focal']:.0f} mm lens or zoom instead of {focal} mm")
        level = float(np.percentile(frame[::7, ::7], 90))
        if not 0.04 < level < 0.9:
            way = "bright: lower" if level >= 0.9 else "dark: raise"
            raise Stop(f"the photo is too {way} the exposure (EV) by 1 on the phone")
        green = a.planes(frame)[1]
        found = chart.locate_middle(green) if centre else chart.locate(green)
        if centre and not found:
            raise Stop("the middle sheet is not clearly visible: point the phone at it")
        moves = [] if centre else chart.guide(found, green.shape, focal, chart.FAR if far else chart.NEAR)
        if moves:
            raise Stop("the phone is not in the right place yet: " + "; ".join(moves))
        taken.append(sharpness.measure(frame, found, about["sensor"], edges))
        frames = [*frames, frame][-2:]
    aperture = about["aperture"]
    limits = {aperture: sharpness.limit(aperture, frame.shape[1], about["sensor"])}
    fringes = {} if centre else a.color_fringes(frame, chart.windows(found, green.shape))
    results, table = a.lens(taken, {}, limits, fringes, focal, centre)
    if table:
        results.append(a.sharpened([edge["peak"] for edge in edges], focal))
    extra = None
    if table and len(frames) == 2 and about["seconds"]:
        extra = extras.collect(frames, found, about["seconds"], edges, fringes)
    for item in results:
        item["phone"] = True
    session.data.setdefault("sharpness", {})[str(focal)] = {
        "limits": {aperture: round(limits[aperture], 1)},
        "measured": table,
        "extra": extra,
        "share": None if centre else chart.share(found, green),
        "height": about["sensor"] * frame.shape[0] / frame.shape[1],
    }
    session.record(name, results)
