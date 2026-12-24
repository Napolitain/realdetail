"""What is known about each camera, in `profiles/`: found out once, and used by every command.

A profile holds the same values as a `[[camera]]` of a test plan, so that both are read by the same
code. `profiles/README.md` explains them.
"""

import json
import tomllib
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import NamedTuple

from realdetail.outside import Problem, run

FOLDER = Path(__file__).resolve().parents[2] / "profiles"
QUICK = 10  # seconds for a camera to say its name


class Connected(NamedTuple):
    """A camera on a cable. Its number is only for adb and cdb: never show or save it."""

    how: str  # phone or sony, as in a plan
    number: str
    model: str
    maker: str


def load(name: str, folder: Path = FOLDER) -> dict[str, object]:
    """The values of a profile, by its name or its path, without the notes for people."""
    path = Path(name).expanduser() if name.endswith(".toml") else folder / f"{name}.toml"
    try:
        values = tomllib.loads(path.read_text())
    except FileNotFoundError:
        raise Problem(f"there is no profile {path}: let the camera-profile skill make one") from None
    except tomllib.TOMLDecodeError as wrong:
        raise Problem(f"{path.name} is not a TOML file: {wrong}") from None
    values.pop("notes", None)
    found: dict[str, object] = {"folder": path.stem}
    found.update(values)
    return found


def names(folder: Path = FOLDER) -> list[str]:
    return sorted(path.stem for path in folder.glob("*.toml"))


def phones(ask: Callable[..., str] = run) -> list[Connected]:
    """Android phones that allow this computer to use them."""
    found = []
    for line in ask("adb", "devices", seconds=QUICK).splitlines()[1:]:
        match line.split():
            case [number, "device"]:
                model, maker = (
                    ask("adb", "-s", number, "shell", "getprop", f"ro.product.{what}", seconds=QUICK).strip()
                    for what in ("model", "manufacturer")
                )
                found.append(Connected("phone", number, model, maker))
            case _:
                pass
    return found


def sonys(ask: Callable[..., str] = run) -> list[Connected]:
    """Cameras that cdb sees."""
    listed = json.loads(ask("cdb", "devices", "--json", seconds=QUICK))
    return [Connected("sony", one["id"], one["name"], "Sony") for one in listed]


def connected(ask: Callable[..., str] = run) -> tuple[list[Connected], list[str]]:
    """All cameras on a cable, and why others may be missing."""
    found: list[Connected] = []
    why: list[str] = []
    for look in (phones, sonys):
        try:
            found += look(ask)
        except Problem as problem:
            why.append(str(problem))
    return found, why


def fits(camera: Connected, how: str, model: str, maker: str) -> bool:
    """Whether a profile is made for this camera."""
    return (
        camera.how == how
        and bool(model)
        and model.lower() in camera.model.lower()
        and maker.lower() in camera.maker.lower()
    )


def matching(camera: Connected, folder: Path = FOLDER) -> list[str]:
    """The names of the profiles for a camera. There can be several, such as one for each camera app."""
    found = []
    for name in names(folder):
        values = load(name, folder)
        about = (str(values.get(key, "")) for key in ("how", "match_model", "match_manufacturer"))
        if fits(camera, *about):
            found.append(name)
    return found


def detected(cameras: Sequence[Connected], why: Sequence[str], folder: Path = FOLDER) -> str:
    """The one profile for what is connected, or a Problem that says what to do."""
    if not cameras:
        reasons = f" ({'; '.join(why)})" if why else ""
        raise Problem(f"no camera found: check the cable, unlock it, and allow USB debugging or PC Remote{reasons}")
    found = [name for camera in cameras for name in matching(camera, folder)]
    if not found:
        models = ", ".join(camera.model for camera in cameras)
        raise Problem(f"no profile for {models}: let the camera-profile skill make one")
    if len(found) > 1:
        raise Problem(f"several profiles fit: choose one with --profile: {', '.join(found)}")
    return found[0]


def reached(how: str, model: str, maker: str, ask: Callable[..., str] = run) -> Callable[..., str]:
    """Runs adb or cdb for the camera of a profile only, so that no other one is ever tapped."""
    cameras = phones(ask) if how == "phone" else sonys(ask)
    found = [camera for camera in cameras if fits(camera, how, model, maker)]
    if len(found) != 1:
        raise Problem(f"{len(found) or 'no'} cameras of the model {model} are connected, and it must be one")
    flag, number = "-s" if how == "phone" else "--device", found[0].number

    def only(program: str, *words: str, seconds: float = 120) -> str:
        return ask(program, flag, number, *words, seconds=seconds)

    return only
