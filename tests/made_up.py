"""A made-up camera that draws photos of the wall with a known blur, bending and noise."""

import functools

import numpy as np
from PIL import Image
from scipy import ndimage

from realdetail import chart

FINE = 2  # points drawn across each pixel
WALL = 0.33  # mm for each pixel of the drawn wall


def draw_wall(board=False):
    """The five sheets, taped up as the instructions say, on a wall or on the outdoor board."""
    size = (round(chart.SHEET[0] / WALL), round(chart.SHEET[1] / WALL))
    page = np.asarray(Image.fromarray(chart.sheet(9)).resize(size, Image.Resampling.BOX)) / 255
    wall = np.full((round(1300 / WALL), round(1900 / WALL)), 0.9, np.float32)
    span = chart.BOARD_SPAN if board else chart.SPAN
    if board:
        # Brown cardboard before a busy background, with its blank sheets. The grey steps stay blank here.
        wall[:] = (
            np.random.default_rng(5)
            .uniform(0.1, 0.9, (13, 19))
            .repeat(400, 0)
            .repeat(400, 1)[: len(wall), : wall.shape[1]]
        )
        fill(wall, (0, 0), chart.BOARD, 0.3)
        for place in (chart.GREYS, *chart.BLANKS):
            fill(wall, place, chart.SHEET, 0.9)
    for x, y in ((-1, -1), (1, -1), (-1, 1), (1, 1), (0, 0)):
        row = round((650 + y * span[1] / 2) / WALL) - page.shape[0] // 2
        column = round((950 + x * span[0] / 2) / WALL) - page.shape[1] // 2
        wall[row : row + page.shape[0], column : column + page.shape[1]] = page * 0.9
    return wall


def fill(wall, place, size, light):
    """Draws a plain rectangle; `place` is its middle in mm from the middle of the wall."""
    left, top = 950 + place[0] - size[0] / 2, 650 + place[1] - size[1] / 2
    rows = slice(round(top / WALL), round((top + size[1]) / WALL))
    wall[rows, round(left / WALL) : round((left + size[0]) / WALL)] = light


class Camera:
    """`shape` is coarser than a real camera, so that the tests are quick."""

    def __init__(self, shape=(2400, 3200), sensor=34.6, barrel=0.0, board=False):
        self.shape, self.sensor, self.barrel = shape, sensor, barrel
        self.random = np.random.default_rng(3)
        self.wall = draw_wall(board)

    @functools.lru_cache(maxsize=4)  # noqa: B019 (cameras are few and short-lived)
    def photo(self, place, focal, blur):
        """The wall through a lens. Each pixel averages the light on its area."""
        fine = ndimage.gaussian_filter(self.view(place, focal), blur * FINE)
        return fine.reshape(self.shape[0], FINE, self.shape[1], FINE).mean((1, 3))

    @functools.lru_cache(maxsize=1)  # noqa: B019
    def view(self, place, focal):
        """The wall as seen from the tripod, pointed at the middle sheet."""
        x, y, z = place
        height, width = self.shape[0] * FINE, self.shape[1] * FINE
        scale = focal / self.sensor * width
        v, u = (
            np.mgrid[0:height, 0:width].astype(np.float32)
            - np.array([height / 2, width / 2], np.float32)[:, None, None]
        )
        bent = 1 + self.barrel * (u**2 + v**2) / (width / 2) ** 2
        v, u = v * bent, u * bent
        aside, tilt = np.arctan2(-x, z), np.arctan2(-y, np.hypot(x, z))
        down, ahead = v * np.cos(tilt) + scale * np.sin(tilt), scale * np.cos(tilt) - v * np.sin(tilt)
        right, ahead = u * np.cos(aside) + ahead * np.sin(aside), ahead * np.cos(aside) - u * np.sin(aside)
        rows, columns = (y + z * down / ahead + 650) / WALL, (x + z * right / ahead + 950) / WALL
        return ndimage.map_coordinates(self.wall, [rows, columns], order=1, mode="nearest")


def near(name: str, value: float | None, true: float, allowed: float) -> None:
    assert value is not None, name
    assert abs(value - true) <= allowed, f"{name}: {value} instead of {true:.3f}"
