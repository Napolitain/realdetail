"""The shapes of the data that the other modules hand to each other."""

from pathlib import Path
from typing import NamedTuple, NotRequired, TypedDict

import numpy as np
from numpy.typing import NDArray

from realdetail.fair import Placement

type Floats = NDArray[np.floating]
type Point = tuple[float, float]  # x, y in pixels
type Sides = tuple[list[float], list[float]]  # sharpness of the edges: sideways, up and down
type Values = dict[str, float | None]


class Found(NamedTuple):
    """Where the discs of the chart are, in pixels of one colour."""

    places: dict[str, Point]
    scale: float | None = None  # pixels for each mm, roughly, if only the middle sheet was looked for


class Edge(TypedDict):
    """What one slanted edge shows besides its MTF50."""

    curve: Floats
    halo: float
    peak: float
    fine: float | None
    peaked: float
    overshoot: float


class Bend(TypedDict):
    """Distortion in %, and how unsure it is."""

    percent: float
    unsure: float


class Noise(TypedDict):
    """Noise of plain paper."""

    grain: float
    blotches: float
    colour_noise: float
    smoothed: bool


class View(TypedDict):
    """Pictures of a photo, and their places in mm from the middle of the chart: left, top, width, height."""

    whole: str
    sheet: str
    wholeAt: list[float]
    sheetAt: list[float]


class Look(TypedDict):
    """A quick check of one photo: where the chart is, how sharp and light it is, and a tiny copy."""

    seen: float
    tilt: float
    sharp: float | None
    light: float
    tiny: Floats


class Shot(TypedDict):
    """The exposure of a photo."""

    seconds: float
    aperture: float
    iso: int


class Unmeasured(NamedTuple):
    """A photo that could not be measured at all, and why."""

    path: Path
    problem: str


class Taken(TypedDict):
    """A photo and its values."""

    path: Path
    values: Values


class Pictured(Taken):
    """A photo with close-ups of the places of the four outer sheets."""

    corners: NotRequired[list[str]]


class Measured(Pictured):
    """Everything that one photo shows. With a `problem`, there are no values."""

    kind: str
    megapixels: float
    scale: float
    crop: str
    view: View
    seen: float  # mm of wall from corner to corner of the photo
    tall: float  # mm of wall from top to bottom, by the scale in the middle
    apart: float | None  # % between the scales by the dots and by the squares of the middle sheet
    lines: int
    curves: NotRequired[dict[str, Floats]]
    hung: NotRequired[str]
    problem: NotRequired[str]


class Item(Measured):
    """A measured photo, with what its file and its folders say."""

    camera: str
    series: str
    stated: float
    lens: str
    reach: list[float]
    shot: Shot
    lux: float | None
    place: Placement
    lenses: list[float]
    cam: str


class Scored(TypedDict):
    """Values, and the most lines that the pixels can hold."""

    lines: int
    values: Values


class Row(Scored):
    """One line of the report: all photos of one camera at one zoom."""

    cam: str
    camera: str
    lens: str
    reach: list[float]
    series: str
    kind: str
    megapixels: int
    focal: int  # as the camera calls it, which can be some percent off: a name, not for comparing
    tall: float  # mm of wall from top to bottom of the photo, cut to 3:2 if it is taller
    zoom: float  # mm, the lens of a phone whose photo, cut to 3:2, is as high; every comparison uses it
    apart: float | None
    photos: int
    spread: float
    range: list[float] | None
    unstable: bool
    scale: float
    smoothed: bool
    crop: str
    corners: list[str] | None
    shot: Shot
    lux: float | None
    light: str  # the group
    angle: float | None  # degrees from straight in front
    off: float  # how badly the camera was placed; over 1 is too far off for a fair comparison
    left: int  # photos that do not count, because these were placed better
    aside: bool  # another row shows the same, and was placed better
    view: View
    hung: str | None
    curves: dict[str, list[float]]
    doubt: NotRequired[bool]
    limit: NotRequired[list[str]]


class About(TypedDict, total=False):
    """One camera in names.json."""

    name: str
    lenses: list[float] | str


Changes = TypedDict("Changes", {"changes lenses": bool}, total=False)


class Known(About, Changes):
    """One camera in names.json, with the key that has a space."""


class Line(TypedDict):
    """One line of the page: a camera, or one lens of it."""

    id: str
    name: str
    lenses: list[float] | str
    lens: str


class Report(TypedDict):
    """The data in report.html."""

    cameras: list[Line]
    grid: list[float]
    rows: list[Row]
    wall: float  # mm of wall in the height of a 3:2 photo, times its zoom
    notes: list[str]
    problems: list[str]
    titles: dict[str, str]
    printed: str
