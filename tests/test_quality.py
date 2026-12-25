from typing import TypedDict

import numpy as np
from scipy import ndimage

from realdetail import chart, faults, photos, quality, raw, sharpness
from realdetail.shapes import Edge, Floats, Noise
from tests.made_up import Camera, middle_of, near


class Look(TypedDict):
    """What the measurements say about one photo."""

    kept: float
    real: float
    dots: float
    halo: float
    direction: float
    curve: Floats


def test_real_and_invented_detail() -> None:
    """Real and invented detail, halos, colours and noise, each on a photo made with a known amount."""

    camera = Camera()
    clean = 0.45 * camera.photo((0.0, 0.0, 2210.0), 50, 0.8)
    middle, _ = middle_of(faults.planes(clean)[1])
    random = camera.random

    def look(image: Floats) -> Look:
        frame = raw.with_green(image, image)
        edges: list[Edge] = []
        sides = sharpness.measure(frame, middle, 1, edges)["centre"]
        seen = photos.texture(frame, middle)
        assert seen is not None
        dots, truth, _ = seen
        curve = np.median([edge["curve"] for edge in edges], axis=0)
        return {
            "kept": quality.kept(curve, dots),
            "real": quality.falls_below(truth),
            "dots": quality.falls_below(dots),
            "halo": float(np.median([edge["halo"] for edge in edges])),
            "direction": 200 * (sides[0] - sides[1]) / sum(sides),
            "curve": curve,
        }

    plain = look(clean + random.normal(0, 0.002, clean.shape))
    sharp = look(clean + 1.0 * (clean - ndimage.gaussian_filter(clean, 1.5)))
    wide = look(clean + 1.0 * (clean - ndimage.gaussian_filter(clean, 3)))
    # Software that keeps clean edges but smooths busy detail.
    corner, scale, along = sharpness.layout(clean, middle)
    y, x = np.mgrid[0 : clean.shape[0], 0 : clean.shape[1]]
    strong = np.zeros(clean.shape, bool)
    for way in (-1, 1):
        across, down = corner["centre"] + way * 95 * scale * along
        strong |= (np.abs(x - across) < 32 * scale) & (np.abs(y - down) < 32 * scale)
    soft = ndimage.gaussian_filter(clean, 1.5)
    smoothed = look(np.where(strong, clean, soft))
    invented = random.normal(0, 1, clean.shape)
    invented = ndimage.gaussian_filter(invented, 0.6) - ndimage.gaussian_filter(invented, 1.5)
    fake = look(clean + 0.05 * invented / invented.std())
    shaken = look(ndimage.uniform_filter1d(clean, 4, axis=1))
    true = np.exp(-2 * (np.pi * 0.8 * sharpness.GRID) ** 2) * np.sinc(sharpness.GRID)
    near("whole curve, largest error", round(float(np.abs(plain["curve"] - true).max()), 3), 0, 0.05)
    near("texture kept without processing", round(plain["kept"]), 100, 10)
    near("texture kept after even sharpening", round(sharp["kept"]), 100, 12)
    near("smoothed texture is noticed", int(smoothed["kept"] < plain["kept"] - 10), 1, 0)
    near("invented detail is not real detail", int(fake["real"] < 0.8 * plain["real"]), 1, 0)
    near("invented detail does not change texture", round(fake["dots"] / plain["dots"], 2), 1, 0.08)
    near("wide halos are wider", int(wide["halo"] > 1.2 * sharp["halo"]), 1, 0)
    near("equal in both directions", round(plain["direction"], 1), 0, 4)
    near("sideways shake is noticed", int(shaken["direction"] < -15), 1, 0)

    def pair(size: float) -> Noise:
        made: list[Floats] = []
        for _ in range(2):
            grain = random.normal(0, 1, clean.shape)
            grain = ndimage.gaussian_filter(grain, size) if size else grain
            made.append(clean + 0.004 * grain / grain.std())
        found = quality.noise(*made, middle)
        assert found is not None
        return found

    fine, spots = pair(0), pair(2.5)
    level = float(np.median(clean))
    true = 100 * 0.004 / level * np.sqrt(8e6 / clean.size) * np.sqrt(level / 0.4)
    near("grain of the wall", round(fine["grain"], 2), true, 0.1 * true)
    near("fine grain has no blotches", round(fine["blotches"], 2), 1, 0.12)
    near("blotches are noticed", int(spots["blotches"] > 1.8 and spots["smoothed"]), 1, 0)
    colours = np.repeat(clean[..., None], 3, axis=2).astype(np.float32)
    found: list[float] = []
    for amount in (0, 1):
        photo = raw.developed(colours, [0, 0, 0], 1.0, 0)
        # Red moved by a pixel, as bad colour processing does.
        photo.colours = colours if not amount else np.dstack([np.roll(clean, 1, 1), clean, clean])
        false = quality.false_colours(photo, middle)
        assert false is not None
        found.append(false)
    near("no false colours in grey", round(found[0], 2), 0, 0.1)
    near("false colours are noticed", int(found[1] > 3), 1, 0)
    even = dict.fromkeys(chart.NAMES, (0.2, 0.2))
    tilted = even | {"top right": (0.1, 0.1), "bottom right": (0.1, 0.1)}
    near("a soft right side", round(quality.tilt(tilted)[0], 1), 66.7, 0.1)
    near("top and bottom alike", round(quality.tilt(tilted)[1], 1), 0, 0.1)
