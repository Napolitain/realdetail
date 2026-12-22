"""Checks the measurements on made-up photos with and without planted faults."""

import analysis as a
import chart
import numpy as np
import sharpness
from scipy import ndimage
from scipy.special import erf

SHAPE = (1600, 2400)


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
        sides = sharpness.square(image, 204, 197, 6.0)
        error = max(abs(value / true - 1) for direction in sides for value in direction)
        checks.append(len(sides[0]) == len(sides[1]) == 2 and error < 0.05)
        verdict = "pass" if checks[-1] else "FAIL"
        print(f"{verdict}  sharpness of {true:.3f} cycles per pixel: at most {error * 100:.1f}% off")

    # Colour fringes: red moved by a known distance.
    texture = ndimage.gaussian_filter(random.normal(0, 1, (400, 600)), 1.5)
    moved = ndimage.shift(texture, (0.3, -0.8), order=3, mode="nearest")
    shift = a.shift_between(1 + 0.1 * texture, 1 + 0.1 * moved)
    checks.append(bool(np.allclose(shift, (-0.8, 0.3), atol=0.08)))
    print(f"{'pass' if checks[-1] else 'FAIL'}  shift between colours: {shift.round(2)} of (-0.8, 0.3)")
    print(f"{sum(checks)} of {len(checks)} passed")
    return all(checks)
