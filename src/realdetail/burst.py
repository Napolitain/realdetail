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
# Seconds after a photo. At 0, a vivo X200 Ultra skipped its processing for 1 photo in 10. The next
# pause is used once that happens.
PAUSES = (0.7, 1.5, 3.0)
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


def script(app: str, shutter: Sequence[int], series: Sequence[Series], pause: float) -> str:
    """What the phone runs, with a pause after each photo. It touches the screen only while the camera
    app is in front."""
    here = f"dumpsys window | grep mCurrentFocus | grep -qF {shlex.quote(app)}"
    press = f"input tap {shutter[0]} {shutter[1]}" if shutter else "input keyevent 25"
    lines = [
        f"cd {FOLDER} || exit 1",
        "newest() { ls -t | head -1; }",
        f"front() {{ {here} || {{ echo closed; exit 0; }}; }}",
        "shot() {",
        f"  old=$(newest); at=$(date +%s); {press}; i=0",
        '  while [ "$(newest)" = "$old" ]; do',
        '    i=$((i+1)); [ $i -gt 120 ] && { echo "none $1"; exit 0; }; sleep 0.05',
        "  done",
        '  echo "shot $1 $at $(date +%s) $(newest)"',
        f"  sleep {pause}",
        "}",
    ]
    for one in series:
        lines.append("front")
        lines += [f"input tap {x} {y}; sleep {ZOOM}" for x, y in one.taps]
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
