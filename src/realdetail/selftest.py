"""Checks the measurements on made-up photos with and without planted faults."""

import struct
import tempfile
from pathlib import Path

import analysis as a
import chart
import numpy as np
import phone
import sharpness
from scipy import ndimage
from scipy.special import erf

SHAPE = (1600, 2400)


def write_dng(path, image, orientation, equivalent=35, stops=0):
    """A small RAW file whose colours start with green, red, as some phones write them.

    An image with three colours is written as already developed, `stops` too dark.
    """

    def table(entries, start):
        """One TIFF directory at `start`; long values follow it."""
        room, body, extra = start + 2 + 12 * len(entries) + 4, b"", b""
        for tag, kind, count, data in sorted(entries):
            if len(data) > 4:
                place = struct.pack("<I", room + len(extra))
                extra += data + b"\0" * (len(data) % 2)
            else:
                place = data.ljust(4, b"\0")
            body += struct.pack("<HHI", tag, kind, count) + place
        return struct.pack("<H", len(entries)) + body + b"\0" * 4 + extra

    def short(tag, *values):
        return tag, 3, len(values), struct.pack(f"<{len(values)}H", *values)

    def long(tag, value):
        return tag, 4, 1, struct.pack("<I", value)

    def ratio(tag, above, below):
        return tag, 5, 1, struct.pack("<II", above, below)

    height, width, *colours = image.shape
    matrix = b"".join(struct.pack("<ii", v, 1) for v in (1, 0, 0, 0, 1, 0, 0, 0, 1))
    model = b"Made up\0"
    main = [long(254, 0), long(256, width), long(257, height), short(258, 16), short(259, 1), short(262, 32803)]
    main += [(271, 2, 8, model), (272, 2, 8, model), long(273, 4096), short(274, orientation), short(277, 1)]
    main += [long(278, height), long(279, image.size * 2), long(34665, 2048), short(33421, 2, 2)]
    main += [(33422, 1, 4, bytes([1, 0, 2, 1])), (50706, 1, 4, bytes([1, 4, 0, 0])), (50708, 2, 8, model)]
    main += [short(50714, 64), short(50717, 1023), (50721, 10, 9, matrix)]
    if colours:
        main = [entry for entry in main if entry[0] not in (258, 262, 277, 33421, 33422, 50714)]
        main += [short(258, 16, 16, 16), short(262, 34892), short(277, 3)]
        main += [(50730, 10, 1, struct.pack("<ii", stops, 1))]
    about = [ratio(33437, 169, 100), ratio(37386, 817, 100)] + ([short(41989, equivalent)] if equivalent else [])
    data = (b"II*\0" + struct.pack("<I", 8) + table(main, 8)).ljust(2048, b"\0")
    data = (data + table(about, 2048)).ljust(4096, b"\0")
    path.write_bytes(data + image.astype("<u2").tobytes())


def developed_raw():
    """Phones can store developed photos too dark, and say by how much."""
    image = np.full((400, 600, 3), 60)
    image[100:200] = 120
    with tempfile.TemporaryDirectory() as home:
        path = Path(home) / "developed.dng"
        write_dng(path, image, 1, stops=2)
        frame = phone.load(path, 35)[0]
    return np.median(frame[:50]), np.median(frame[120:180])


def reads_raw(orientation):
    """Whether a RAW file comes back upright, from red, and with the right brightness."""
    # Green 0.5, red 0.8, blue 0.2, and one dark corner to tell which way is up.
    image = np.full((600, 800), 0.5)
    image[0::2, 1::2], image[1::2, 0::2] = 0.8, 0.2
    image[:100, :100] = 0
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "photo.dng"
        write_dng(path, np.round(64 + image * 959), orientation)
        frame, about = phone.load(path, 24)
    dark = frame[:40, :40] if orientation == 1 else frame[-40:, -40:]
    middle = frame[300:400, 300:400]
    colours = [middle[r::2, c::2].mean() for r, c in ((0, 0), (0, 1), (1, 0), (1, 1))]
    return (
        bool(np.allclose(colours, [0.8, 0.5, 0.5, 0.2], atol=0.002))
        and abs(float(dark.mean())) < 0.002
        and about["aperture"] == "1.69"
        and abs(about["sensor"] - 8.08) < 0.01
    )


def main():
    random = np.random.default_rng(7)
    checks = []

    def check(name, outcome, expected):
        checks.append(outcome["status"] in expected)
        print(f"{'pass' if checks[-1] else 'FAIL'}  {name}: {outcome['status']}, {outcome['text']}")

    fine, bad = (a.OK,), (a.LOOK, a.FAULT)

    def dark():
        return random.normal(0, 0.002, SHAPE).astype(np.float32)

    clean = [dark() for _ in range(3)]
    for frame in clean:  # Radiation: bright, but elsewhere each time.
        frame[random.integers(0, 1600, 80), random.integers(0, 2400, 80)] = 0.9
    check("good dark photos, pixels", a.hot_pixels(clean), fine)
    check("good dark photos, leak", a.light_leak(clean)[0], fine)
    check("good dark photos, lines", a.banding(clean), fine)
    ys, xs = random.integers(0, 1600, 80), random.integers(0, 2400, 80)
    faulty = [frame.copy() for frame in clean]
    glow = np.exp(-np.hypot(*np.mgrid[0:1600, 0:2400]) / 300) * 0.02
    for frame in faulty:
        frame[ys, xs] = 0.6
        frame += glow.astype(np.float32)
        frame[700] += 0.002
    check("stuck pixels", a.hot_pixels(faulty), bad)
    check("light leak", a.light_leak(faulty)[0], bad)
    check("line", a.banding(faulty), bad)

    y, x = np.mgrid[-1:1:1600j, -1:1:2400j]

    def wall(level=0.4, tilt=0.1, fall=0.0, marks=()):
        image = level * (1 + tilt * x) * (1 - fall * (x**2 + y**2) / 2)
        for column, row in marks:
            distance = np.hypot(*(np.mgrid[0:1600, 0:2400] - np.array([row, column])[:, None, None]))
            image *= 1 - 0.06 * np.exp(-((distance / 16) ** 4))
        return (image + random.normal(0, 0.004, SHAPE)).astype(np.float32)

    specks = [(500, 400), (1800, 1200)]
    plain = wall()
    check("clean sensor", a.dust(plain, wall(tilt=-0.1))[0], fine)
    check("marks on the wall only", a.dust(wall(marks=[(500, 400)]), wall(marks=[(900, 700)]))[0], fine)
    outcome, _, spots = a.dust(wall(marks=specks), wall(tilt=-0.1, marks=specks))
    check("dust", outcome, bad)
    found = sorted((round(px / 50), round(py / 50)) for px, py, _ in spots)
    checks.append(found == [(10, 8), (36, 24)])
    print(f"{'pass' if checks[-1] else 'FAIL'}  dust is found in the right places: {spots}")
    dead = [wall(), wall()]
    check("no dead pixels", a.dead_pixels(dead), fine)
    for frame in dead:
        frame[ys[:20], xs[:20]] = 0.01
    check("dead pixels", a.dead_pixels(dead), bad)

    vignette = wall(fall=0.5)
    check("even corners", a.shading(vignette, plain), fine)
    lopsided = vignette * (1 - 0.3 * np.clip(x, 0, 1) * np.clip(y, 0, 1)).astype(np.float32)
    check("one dark corner", a.shading(lopsided, plain), bad)
    check("aperture right", a.aperture_accuracy(wall(0.4), wall(0.1), 2.0), fine)
    check("aperture wrong", a.aperture_accuracy(wall(0.4), wall(0.1), 3.2), bad)
    check("good shutter", a.shutter([wall(0.40), wall(0.41)], plain), fine)
    check("uneven shutter", a.shutter([plain * (1 + 0.15 * y).astype(np.float32)] * 2, plain), bad)
    check("irregular shutter", a.shutter([wall(0.3), wall(0.4)], plain), bad)

    # Sharpness: squares with an exactly known blur, drawn at the size of a real photo.
    rows, columns = np.mgrid[0:400, 0:400].astype(float)
    angle, half = np.radians(chart.TILT), chart.SQUARE * 3
    right = (columns - 200.3) * np.cos(angle) + (rows - 199.6) * np.sin(angle)
    down = (rows - 199.6) * np.cos(angle) - (columns - 200.3) * np.sin(angle)
    for blur in (0.5, 0.8, 1.5, 2.5):

        def side(distance, blur=blur):
            return (erf((distance + half) / blur / 2**0.5) - erf((distance - half) / blur / 2**0.5)) / 2

        image = 0.45 - 0.42 * side(right) * side(down) + random.normal(0, 0.005, rows.shape)
        true = np.sqrt(np.log(2) / 2) / np.pi / blur
        edges = []
        sides = sharpness.square(image, 204, 197, 6.0, edges)
        error = max(abs(value / true - 1) for direction in sides for value in direction)
        checks.append(len(sides[0]) == len(sides[1]) == 2 and error < 0.05)
        verdict = "pass" if checks[-1] else "FAIL"
        print(f"{verdict}  sharpness of {true:.3f} cycles per pixel: at most {error * 100:.1f}% off")

        true = np.sqrt(np.log(10) / 2) / np.pi / blur
        if true < 0.5:
            fine = np.median([edge["fine"] for edge in edges])
            checks.append(abs(fine / true - 1) < 0.05)
            verdict = "pass" if checks[-1] else "FAIL"
            print(f"{verdict}  finest detail of {true:.3f} cycles per pixel: {(fine / true - 1) * 100:+.1f}% off")

    # Colour fringes: red moved by a known distance.
    texture = ndimage.gaussian_filter(random.normal(0, 1, (400, 600)), 1.5)
    moved = ndimage.shift(texture, (0.3, -0.8), order=3, mode="nearest")
    shift = a.shift_between(1 + 0.1 * texture, 1 + 0.1 * moved)
    checks.append(bool(np.allclose(shift, (-0.8, 0.3), atol=0.08)))
    print(f"{'pass' if checks[-1] else 'FAIL'}  shift between colours: {shift.round(2)} of (-0.8, 0.3)")
    for orientation, way in ((1, "upright"), (3, "upside down")):
        checks.append(reads_raw(orientation))
        print(f"{'pass' if checks[-1] else 'FAIL'}  phone RAW file, {way}")
    with tempfile.TemporaryDirectory() as folder:
        write_dng(Path(folder) / "photo.dng", np.full((600, 800), 500), 1, equivalent=None)
        about = phone.load(Path(folder) / "photo.dng", 35)[1]
    dim, light = developed_raw()
    checks.append(abs(dim - 4 * 60 / 1023) < 0.003 and abs(light - 4 * 120 / 1023) < 0.003)
    print(f"{'pass' if checks[-1] else 'FAIL'}  phone RAW file that is stored too dark")
    checks.append(about["focal"] == 35 and abs(about["sensor"] - 8.08) < 0.01)
    print(f"{'pass' if checks[-1] else 'FAIL'}  phone RAW file without equivalent focal length")
    print(f"{sum(checks)} of {len(checks)} passed")
    return all(checks)
