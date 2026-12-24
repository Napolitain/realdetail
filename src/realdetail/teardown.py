"""Removes photos of a test from a phone, once the computer surely has them.

Every photo that a test plan takes is written down when it is copied. Only those can be removed,
and only while everything still agrees: the phone, the time, the shot number, and the content of
both copies. With any doubt a photo stays on the phone.
"""

import hashlib
import json
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from realdetail.photos import FINISHED, RAW
from realdetail.raw import tags

ROOT = "/sdcard/DCIM/"  # nothing outside is ever removed
SLACK = 2  # seconds: phones write times without fractions


class Doubt(Exception):
    """A reason to stop removing photos."""


@dataclass(frozen=True)
class Copied:
    """One file of one shot, as it was when it was copied. Times are in seconds, by the phone's own clock."""

    phone: str  # serial number
    shot: int  # 1 for the first shot of this phone in the plan
    path: str  # on the phone
    size: int
    modified: int
    sha256: str
    before: int  # just before the shutter was pressed
    after: int  # once the file was complete
    zone: str  # time zone of the phone, such as +0100


def digest(path: Path) -> str:
    """SHA-256 of a file here."""
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def write(ledger: Path, entries: Iterable[Copied]) -> None:
    """Adds copied files to the list of a phone."""
    ledger.parent.mkdir(parents=True, exist_ok=True)
    with ledger.open("a") as file:
        file.writelines(json.dumps(asdict(entry)) + "\n" for entry in entries)


def read(ledger: Path) -> list[Copied]:
    """All copied files, or a Doubt if the list was damaged or edited: shots must count up without gaps."""
    if not ledger.exists():
        return []
    try:
        entries = [Copied(**json.loads(line)) for line in ledger.read_text().splitlines()]
    except (TypeError, ValueError) as wrong:
        raise Doubt(f"{ledger} is damaged: {wrong}") from None
    numbers = [entry.shot for entry in entries]
    if list(dict.fromkeys(numbers)) != list(range(1, len(set(numbers)) + 1)) or numbers != sorted(numbers):
        raise Doubt(f"{ledger} misses a shot")
    if len({entry.path for entry in entries}) != len(entries):
        raise Doubt(f"{ledger} names a photo twice")
    return entries


def taken_at(path: Path, zone: str) -> float | None:
    """When a photo says it was taken, or None. Without a time zone in the file, it is that of the phone."""
    try:
        about = tags(path)
        written, own = (str(about.get(tag) or "").strip("\0 ") for tag in (36867, 36881))
        return datetime.strptime(f"{written} {own or zone}", "%Y:%m:%d %H:%M:%S %z").timestamp()
    except OSError, SyntaxError, TypeError, ValueError:
        return None


def copy_of(entry: Copied, folders: Sequence[Path]) -> Path | None:
    """The same photo on the computer, also if it was set aside or sorted since. Its content must be the same."""
    name = Path(entry.path).name
    found: Iterator[Path] = (file for folder in folders if folder.exists() for file in folder.rglob("*"))
    return next(
        (
            file
            for file in found
            if file.name == name
            and file.is_file()
            and not file.is_symlink()
            and file.stat().st_size == entry.size
            and digest(file) == entry.sha256
        ),
        None,
    )


def objection(entry: Copied, now: tuple[int, int], entries: Sequence[Copied], copy: Path | None) -> str:
    """Why a photo must stay on the phone, or nothing. `now` is its size and time there."""
    kind = Path(entry.path).suffix.lower()
    same = [other for other in entries if other.shot == entry.shot and Path(other.path).suffix.lower() == kind]
    if not entry.path.startswith(ROOT) or ".." in Path(entry.path).parts or kind not in RAW | FINISHED:
        return "it is not a photo of the camera"
    if len(same) != 1:
        return "one shot gave several such files, so one may be yours"
    if now != (entry.size, entry.modified):
        return "it was changed on the phone"
    if not entry.before - SLACK <= entry.modified <= entry.after + SLACK:
        return "it was not saved while the test took it"
    if copy is None:
        return "this computer has no identical copy"
    at = taken_at(copy, entry.zone)
    if at is not None and not entry.before - SLACK <= at <= entry.after + SLACK:
        return "it says that it was taken at another time"
    return ""


def remove(
    entries: Sequence[Copied],
    folders: Sequence[Path],
    listed: Callable[[], dict[str, tuple[int, int]]],
    hashed: Callable[[str], str],
    delete: Callable[[str], None],
    only: set[str] | None = None,
) -> tuple[int, dict[str, str]]:
    """Removes what is safely copied, or `only` some of it. Returns how many files, and why others stay."""
    before = listed()
    gone: set[str] = set()
    stay: dict[str, str] = {}
    for entry in entries:
        if entry.path not in before or (only is not None and entry.path not in only):
            continue  # Removed earlier, or by the person.
        why = objection(entry, before[entry.path], entries, copy_of(entry, folders))
        if not why and hashed(entry.path) != entry.sha256:
            why = "its content on the phone differs from the copy"
        if why:
            stay[entry.path] = why
            continue
        delete(entry.path)
        gone.add(entry.path)
        left = listed()
        if entry.path in left:
            raise Doubt(f"the phone did not remove {entry.path}")
        if lost := before.keys() - gone - left.keys():
            raise Doubt(f"other photos are gone from the phone too, such as {min(lost)}. Look there before going on")
    return len(gone), stay
