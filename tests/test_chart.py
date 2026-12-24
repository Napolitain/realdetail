import numpy as np

from realdetail import chart, faults
from tests.made_up import Camera, near


def test_middle_sheet_is_found() -> None:
    """Whether the middle sheet is found, not another one, from close to far."""

    camera = Camera((1600, 2400), 35.7)
    for focal in (24, 35, 70, 230, 340):
        green = faults.planes(camera.photo((0.0, 0.0, 2210.0), focal, 0.35))[1]
        found = chart.locate_middle(green)
        away = np.hypot(*(np.array(found["centre"]) - (600, 400))) / found["scale"] if found else 9999.0
        near(f"middle sheet at {focal} mm, mm away", round(float(away), 1), 0, 6)
        scale = focal / camera.sensor * 1200 / 2210
        near("    its size", round(float(found.get("scale", 0) / scale), 2), 1, 0.12)
    # Something round on the wall that looks more like a disc than the real ones.
    y, x = np.mgrid[0 : green.shape[0], 0 : green.shape[1]]
    radius = chart.DISC * green.shape[1] / np.geomspace(600, 6000, 28)[14]
    away = np.hypot(x - 600, y - 580)
    green = np.where(away < 2 * radius, 0.9, green)
    green[away <= radius] = 0.0
    found = chart.locate_middle(green)
    off = np.hypot(*(np.array(found["centre"]) - (600, 400))) / found["scale"] if found else 9999.0
    near("a round lamp is not the middle sheet, mm away", round(float(off), 1), 0, 6)
