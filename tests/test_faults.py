import numpy as np

from realdetail import chart, faults
from tests.made_up import Camera, near


def test_bending_and_dark_corners_are_measured() -> None:
    """The further measurements, on a photo whose bending, shade and noise are known."""

    camera = Camera()
    camera.barrel = 0.12
    clean = 0.45 * camera.photo((0.0, 0.0, 1580 * 14 / 34.6), 14, 0.35)
    height, width = camera.shape
    y, x = np.mgrid[0:height, 0:width] - np.array([height / 2, width / 2])[:, None, None]
    clean = clean * (1 - 0.3 * (x**2 + y**2) / (width / 2) ** 2)
    one, _two = (clean + camera.random.normal(0, 0.003, camera.shape) for _ in range(2))
    found = chart.locate(faults.planes(one)[1])
    corner = 1 + (height / width) ** 2
    bent = faults.distortion(one, found)
    assert bent is not None
    near("distortion", bent["percent"], 100 * (1 / (1 + 0.12 * corner) - 1), 0.4)
    far = np.mean([((2 * np.array(found.places[n]) - (width / 2, height / 2)) ** 2).sum() for n in chart.NAMES[:4]])
    shade = -np.log2(1 - 0.3 * far / (width / 2) ** 2)
    near("dark corners", faults.dark_corners(one, found), shade, 0.03)
