"""Checks the measurements on made-up photos with and without planted faults."""

import numpy as np
from scipy import ndimage

import analysis as a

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

    texture = ndimage.gaussian_filter(random.normal(0, 1, SHAPE), 1.2)
    texture *= 0.2 + 0.8 * (x > -0.5)  # Less detail on the left, which must not matter.
    texture = 0.3 + 0.05 * texture / texture.std()

    def shot(blur=0.0, corner=False):
        image = ndimage.gaussian_filter(texture, blur) if blur else texture
        if corner:
            image = np.where((x > 0.4) & (y > 0.4), ndimage.gaussian_filter(texture, 4), image)
        return (image + random.normal(0, 0.004, SHAPE)).astype(np.float32)

    sharp = [shot(), shot()]
    check("good lens", a.lens([shot(1), shot(1)], sharp), fine)
    check("one soft corner", a.lens([shot(1, True), shot(1, True)], sharp), bad)
    check("plain wall instead of detail", a.lens([plain, wall()], [wall(), wall()]), bad)
    check("steady autofocus", a.autofocus([shot(1), shot(1)]), fine)
    check("missed autofocus", a.autofocus([shot(1), shot(4)]), bad)
    print(f"{sum(checks)} of {len(checks)} passed")
    return all(checks)
