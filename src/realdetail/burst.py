"""Takes all missing photos of a plan on a phone in one go. Copying and checking come afterwards.

The phone runs one small script, so that nothing waits for the computer. A phone may first save a
quick version of a photo and replace it some seconds later, so photos are copied only once no file
changes any more. The script says when each photo was taken, which tells later whose photo it is.
"""

import shlex
from collections.abc import Sequence
from typing import NamedTuple

FOLDER = "/sdcard/DCIM/Camera"
FOCUS = 1.0  # seconds from the tap on the disc to the first photo of a zoom
ZOOM = 0.35  # seconds from one zoom tap to the next
PAUSE = 1.5  # seconds after a photo. At 0, a vivo X200 Ultra skipped its processing for 1 photo in 10
# If photos are rushed even so, the next ones wait until the phone has saved the photo before. A vivo
# replaces its quick version after up to 2.6 s; a phone that never does would make it wait forever.
SAVED = 4.0
LIMIT = 180.0  # seconds for all photos of a run, even when waiting for each
ONCE = 0.5  # seconds that a photo itself takes
SETTLE = 0.6  # seconds after the last zoom tap


class Series(NamedTuple):
    """The photos of one zoom that are still missing."""

    name: str  # of its folder
    taps: Sequence[Sequence[int]]
    disc: tuple[int, int]  # where to focus on the screen
    count: int


class Shot(NamedTuple):
    """One photo, by the phone's own clock."""

    name: str
    file: str  # the first file that appeared
    before: int
    after: int


def gesture(touch: Sequence[int]) -> str:
    """What `input` of a phone does for a tap at x and y, or for a swipe to another place in some milliseconds."""
    return f"{'tap' if len(touch) == 2 else 'swipe'} {' '.join(map(str, touch))}"


def longest(series: Sequence[Series]) -> float:
    """The seconds to wait at most for a photo to be saved, so that all of them fit into LIMIT."""
    zooming = sum(len(one.taps) * ZOOM + SETTLE + FOCUS for one in series)
    each = (LIMIT - zooming) / max(sum(one.count for one in series), 1) - ONCE
    return round(min(max(each, PAUSE), SAVED), 1)


def script(
    app: str, shutter: Sequence[int], series: Sequence[Series], careful: bool = False, folder: str = FOLDER
) -> str:
    """What the phone runs, with a pause after each photo. It touches the screen only while the camera
    app is in front. If `careful`, it also waits until the files of a photo were replaced or added to,
    and then stay the same for half a second."""
    here = f"dumpsys window | grep mCurrentFocus | grep -qF {shlex.quote(app)}"
    press = f"input tap {shutter[0]} {shutter[1]}" if shutter else "input keyevent 25"
    lines = [
        f"cd {shlex.quote(folder)} || exit 1",
        "newest() { ls -t | head -1; }",
        f"front() {{ {here} || {{ echo closed; exit 0; }}; }}",
        'files() { ls -ln "${1%.*}".*; }',
        "saved() {",
        "  was=$2; new=0; calm=0; i=0",
        f"  while [ $i -lt {round((longest(series) - PAUSE) * 10)} ] && [ $calm -lt 5 ]; do",
        '    now=$(files "$1")',
        '    if [ "$now" != "$was" ]; then new=1; calm=0; was=$now; else calm=$((calm+new)); fi',
        "    i=$((i+1)); sleep 0.1",
        "  done",
        "}",
        "shot() {",
        f"  old=$(newest); at=$(date +%s); {press}; i=0",
        '  while [ "$(newest)" = "$old" ]; do',
        '    i=$((i+1)); [ $i -gt 120 ] && { echo "none $1"; exit 0; }; sleep 0.05',
        "  done",
        '  echo "shot $1 $at $(date +%s) $(newest)"',
        '  first=$(newest); was=$(files "$first")',
        f"  sleep {PAUSE}",
        *(['  saved "$first" "$was"'] if careful else []),
        "}",
    ]
    for one in series:
        lines.append("front")
        lines += [f"input {gesture(touch)}; sleep {ZOOM}" for touch in one.taps]
        lines.append(f"sleep {SETTLE}; front; input tap {one.disc[0]} {one.disc[1]}; sleep {FOCUS}")
        lines += [f"shot {shlex.quote(one.name)}"] * one.count
    return "\n".join(lines)


def shots(answer: str) -> tuple[list[Shot], str]:
    """The photos that the phone says it took, and why it stopped early, or nothing."""
    found: list[Shot] = []
    why = ""
    for line in answer.splitlines():
        match line.split(" ", 4):
            case ["shot", name, before, after, file]:
                found.append(Shot(name, file.strip(), int(before), int(after)))
            case ["none", *_]:
                why = "the phone took no photo"
            case ["closed"]:
                why = "open the camera app, and keep the screen on"
            case _:
                pass
    return found, why
