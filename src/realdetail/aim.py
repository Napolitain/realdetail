"""Guides the person, with real photos, until a phone stands right for a test.

Each photo is taken at the longest zoom, which is the most exact, and gives angle, distance and light.
Then one movement is said, and once the phone is still again the next photo checks it. Only if the
middle sheet is not in view, one photo at a wide zoom shows where it is.
"""

import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

import numpy as np

from realdetail import chart, faults, photos, sharpness
from realdetail.cameras import DIAGONAL
from realdetail.check import ROLLED, ZOOMED, Spot, allowed, leeway
from realdetail.conditions import CLIPPED
from realdetail.shapes import Floats

AWAY = 0.04  # of the distance
POINTED = 0.8  # degrees that the camera may point beside the disc
STRICTER = 0.8  # than the check that comes next, so that this one never stops what was just put right
SHADE = 0.5  # stops between two quarters of the middle sheet
UNLIKELY = 0.4  # further off in size than this, something else was taken for the sheet
TRIES = 60  # photos before giving up

TEXTS = {
    "en": {
        "start": "Calibration. Let go of the phone.",
        "values": "Angle: {}. Distance: {}. Light: {}.",
        "angle": "{} degrees sideways, {} up or down",
        "unknown": "unknown",
        "unsure": "about {}, not certain",
        "lost": "I cannot find the disc. Point the phone at the middle sheet, and clear the view.",
        "back": "Move the tripod back by {} centimetres.",
        "closer": "Move the tripod {} centimetres closer.",
        "left": "Slide the tripod {} centimetres to the left.",
        "right": "Slide the tripod {} centimetres to the right.",
        "raise": "Raise the tripod by {} centimetres.",
        "lower": "Lower the tripod by {} centimetres.",
        "tilt up": "Tilt the phone up by {} degrees.",
        "tilt down": "Tilt the phone down by {} degrees.",
        "clockwise": "Turn the phone clockwise, like a steering wheel, by {} degrees.",
        "counterclockwise": "Turn the phone counterclockwise, like a steering wheel, by {} degrees.",
        "pan right": "Swivel the phone to the right by {} degrees.",
        "pan left": "Swivel the phone to the left by {} degrees.",
        "shade": "There is a shadow on the middle sheet. Remove it.",
        "bright": "White paper is too bright. Lower the exposure.",
        "done": "Calibration done. Do not touch anything, and stay out of the view.",
    },
    "fr": {
        "start": "Calibration. Lâche le téléphone.",
        "values": "Angle : {}. Distance : {}. Lumière : {}.",
        "angle": "{} degrés de côté, {} en hauteur",
        "unknown": "inconnu",
        "unsure": "environ {}, incertaine",
        "lost": "Je ne trouve pas le rond. Vise la feuille du milieu, et dégage la vue.",
        "back": "Recule le trépied de {} centimètres.",
        "closer": "Avance le trépied de {} centimètres.",
        "left": "Décale le trépied de {} centimètres vers la gauche.",
        "right": "Décale le trépied de {} centimètres vers la droite.",
        "raise": "Monte le trépied de {} centimètres.",
        "lower": "Descends le trépied de {} centimètres.",
        "tilt up": "Incline le téléphone de {} degrés vers le haut.",
        "tilt down": "Incline le téléphone de {} degrés vers le bas.",
        "clockwise": "Tourne le téléphone comme un volant, de {} degrés vers la droite.",
        "counterclockwise": "Tourne le téléphone comme un volant, de {} degrés vers la gauche.",
        "pan right": "Pivote le téléphone de {} degrés vers la droite.",
        "pan left": "Pivote le téléphone de {} degrés vers la gauche.",
        "shade": "Il y a une ombre sur la feuille du milieu. Enlève-la.",
        "bright": "Le papier blanc est trop clair. Baisse l'exposition.",
        "done": "Calibration terminée. Ne touche plus à rien, et reste hors du champ.",
    },
}
VOICES = {"en": "Samantha", "fr": "Thomas"}


class Aimed(NamedTuple):
    """Where one photo shows the middle sheet. Lengths in mm on the wall."""

    x: float  # of the disc, to the right of the middle of the photo
    y: float  # below it
    width: float  # of the wall in the photo, from corner to corner
    shade: float  # stops between the brightest and the darkest quarter of the sheet


class Move(NamedTuple):
    what: str  # a name in TEXTS
    much: float = 0.0  # cm for the tripod, degrees for the phone


class Analysis(NamedTuple):
    """All that one photo tells."""

    aimed: Aimed
    spot: Spot


def shade(raw: Floats, disc: Floats, scale: float) -> float:
    """How much darker white paper is in one quarter of the middle sheet than in another."""
    green = faults.planes(raw)[1]
    x, y = disc / 2
    across, down = 135 * scale / 2, 90 * scale / 2
    quarters = []
    for left, top in ((x - across, y - down), (x, y - down), (x - across, y), (x, y)):
        part = green[max(round(top), 0) : max(round(top + down), 0), max(round(left), 0) : max(round(left + across), 0)]
        if part.size:
            quarters.append(max(float(np.percentile(part, 90)), 1e-6))
    return float(np.log2(max(quarters) / min(quarters))) if quarters else 0.0


def aimed(file: Path, distance: float, zoom: float) -> Aimed | None:
    """Where the middle sheet is, or None if it is not there in about the size expected at this zoom."""
    raw = photos.load(file) if file.suffix.lower() in photos.RAW else photos.finished(file)
    middle = chart.locate_middle(faults.planes(raw)[1])
    if middle is None:
        return None
    corner, scale, _ = sharpness.layout(raw, middle)
    height, width = raw.shape
    whole = float(np.hypot(width, height) / scale)
    if abs(whole * zoom / (DIAGONAL * distance) - 1) > UNLIKELY:
        return None
    x, y = (corner["centre"] - np.array([width, height]) / 2) / scale
    return Aimed(float(x), float(y), whole, shade(raw, corner["centre"], scale))


def far(found: Analysis, zoom: float) -> float | None:
    """How far the camera is, in mm: from the file, or else from the zoom that the plan names. None if
    the chart shows another zoom, because then a wrong zoom would look like a wrong distance."""
    if found.spot.distance is not None:
        return found.spot.distance
    return None if abs(found.spot.zoom / zoom - 1) > ZOOMED else found.aimed.width * zoom / DIAGONAL


def move(found: Analysis, distance: float, zoom: float) -> Move | None:
    """The next thing to do, or None if all is right. The tripod comes first, as it changes the rest."""
    here, spot = found
    away = far(found, zoom)
    off = 0.0 if away is None else away - distance
    if abs(off) > allowed(spot, AWAY) * distance:
        return Move("closer" if off > 0 else "back", abs(off) / 10)
    # Also if the phone is parallel to the wall: turning it to the disc would only hide that it stands aside.
    limit = STRICTER * leeway(spot, distance)
    for place, over, under in ((spot.right, "left", "right"), (spot.below, "raise", "lower")):
        if place is not None and abs(place) > limit:
            return Move(over if place > 0 else under, abs(place) / 10)
    up, side = (float(np.degrees(np.arctan2(value, distance))) for value in (-here.y, here.x))
    for value, over, under, most in (
        (up, "tilt up", "tilt down", POINTED),
        (spot.roll, "clockwise", "counterclockwise", ROLLED),
        (side, "pan right", "pan left", POINTED),
    ):
        if abs(value) > most:
            return Move(over if value > 0 else under, abs(value))
    if spot.paper >= CLIPPED:
        return Move("bright")
    return Move("shade") if here.shade > SHADE else None


def values(found: Analysis, distance: float, zoom: float, language: str) -> str:
    """Angle, distance and light in one sentence."""
    texts, spot = TEXTS[language], found.spot

    def number(value: float) -> str:
        return f"{abs(value):.1f}".replace(".", "," if language == "fr" else ".")

    angle = texts["unknown"]
    if spot.sideways is not None and spot.upright is not None:
        angle = texts["angle"].format(number(spot.sideways), number(spot.upright))
    light = texts["unknown"] if spot.lux is None else f"{float(f'{spot.lux:.2g}'):.0f} lux"
    away = far(found, zoom)
    length = texts["unknown"] if away is None else f"{away / 10:.0f} cm"
    if away is not None and AWAY < abs(away / distance - 1) <= allowed(spot, AWAY):
        length = texts["unsure"].format(length)
    return texts["values"].format(angle, length, light)


def speaker(language: str, say: Callable[[str], None]) -> Callable[[str], None]:
    """Prints, and on a Mac also speaks if the plan names a language."""

    def tell(text: str) -> None:
        say(text)
        if language and sys.platform == "darwin":
            subprocess.run(["say", "-v", VOICES[language], text], check=False)

    return tell


def line_up(
    analyse: Callable[[float], Analysis | None],
    wait: Callable[[], None],
    tell: Callable[[str], None],
    zooms: tuple[float, float],
    distance: float,
    language: str,
) -> Analysis | None:
    """Takes photos at the longest of two zooms, and says angle, distance, light and one movement, until
    nothing is left to do. `wait` returns once the person has moved the phone. None if it took too long."""
    texts, (wide, longest) = TEXTS[language], zooms
    for _ in range(TRIES):
        found, zoom = analyse(longest), longest
        if found is None:
            found, zoom = analyse(wide), wide
        if found is None:
            tell(texts["lost"])
            wait()
            continue
        todo = move(found, distance, zoom)
        if todo is None and zoom == longest:
            tell(values(found, distance, zoom, language))
            return found
        if todo is not None:
            whole = todo.what in ("back", "closer", "left", "right", "raise", "lower")
            much = f"{todo.much:.0f}" if whole else f"{todo.much:.1f}".replace(".", "," if language == "fr" else ".")
            tell(f"{values(found, distance, zoom, language)} {texts[todo.what].format(much)}")
            wait()
    return None
