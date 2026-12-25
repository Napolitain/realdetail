"""A made-up camera that draws photos of the wall with a known blur, bending and noise."""

import functools
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

from realdetail import chart, detail, photos
from realdetail.shapes import Floats, Found, Measured

FINE = 2  # points drawn across each pixel
WALL = 0.33  # mm for each pixel of the drawn wall


def draw_wall(board: bool = False, second: bool = False, hung: tuple[int, int] = (0, 0)) -> Floats:
    """The five sheets, taped up as the instructions say, on a wall or on the outdoor board.
    With the sixth sheet of chart 2 if `second`, `hung` mm to the right and down from its place."""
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
    if second:
        page = np.asarray(Image.fromarray(detail.paper()).resize(size, Image.Resampling.BOX))
        row = round((650 + detail.PLACE[1] + hung[1]) / WALL) - page.shape[0] // 2
        column = round((950 + detail.PLACE[0] + hung[0]) / WALL) - page.shape[1] // 2
        wall[row : row + page.shape[0], column : column + page.shape[1]] = page * 0.9
    return wall


def fill(wall: Floats, place: tuple[int, int], size: tuple[int, int], light: float) -> None:
    """Draws a plain rectangle; `place` is its middle in mm from the middle of the wall."""
    left, top = 950 + place[0] - size[0] / 2, 650 + place[1] - size[1] / 2
    rows = slice(round(top / WALL), round((top + size[1]) / WALL))
    wall[rows, round(left / WALL) : round((left + size[0]) / WALL)] = light


class Camera:
    """`shape` is coarser than a real camera, so that the tests are quick."""

    def __init__(
        self,
        shape: tuple[int, int] = (2400, 3200),
        sensor: float = 34.6,
        barrel: float = 0.0,
        board: bool = False,
        second: bool = False,
        hung: tuple[int, int] = (0, 0),
    ) -> None:
        self.shape, self.sensor, self.barrel = shape, sensor, barrel
        self.random = np.random.default_rng(3)
        self.wall = draw_wall(board, second, hung)

    @functools.lru_cache(maxsize=4)  # noqa: B019 (cameras are few and short-lived)
    def photo(self, place: tuple[float, float, float], focal: float, blur: float) -> Floats:
        """The wall through a lens. Each pixel averages the light on its area."""
        fine = ndimage.gaussian_filter(self.view(place, focal), blur * FINE)
        return fine.reshape(self.shape[0], FINE, self.shape[1], FINE).mean((1, 3))

    @functools.lru_cache(maxsize=1)  # noqa: B019
    def view(self, place: tuple[float, float, float], focal: float) -> Floats:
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


def middle_of(green: Floats) -> tuple[Found, float]:
    """The middle sheet, which must be found, and its pixels for each mm."""
    found = chart.locate_middle(green)
    assert found is not None
    assert found.scale is not None
    return found, found.scale


def measured(path: Path) -> Measured:
    """All values of a photo, which must be measurable."""
    found = photos.measure(path)
    assert not isinstance(found, photos.Unmeasured)
    return found


def value(photo: Measured, name: str) -> float:
    """One value of a photo, which must be there."""
    found = photo["values"].get(name)
    assert found is not None, name
    return found


def near(name: str, value: float | None, true: float, allowed: float) -> None:
    assert value is not None, name
    assert abs(value - true) <= allowed, f"{name}: {value} instead of {true:.3f}"
