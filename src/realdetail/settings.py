"""Whether a camera saved the kind of files that a test plan asks for."""

from collections.abc import Sequence
from pathlib import Path

from realdetail.photos import FINISHED, HDR, HEIF, RAW
from realdetail.raw import tags

JPEG = {".jpg", ".jpeg"}
KINDS = {"raw": RAW, "heif": HEIF, "jpeg": JPEG}


def depth(path: Path) -> tuple[int, bool]:
    """Bits for each colour of a finished photo, and whether it has an HDR contrast curve."""
    if path.suffix.lower() in JPEG:
        return 8, False
    import pillow_heif

    about = pillow_heif.open_heif(path, convert_hdr_to_8bit=False).info
    curve = (about.get("nclx_profile") or {}).get("transfer_characteristics")
    return int(about.get("bit_depth") or 8), curve in HDR


def missing(files: Sequence[Path], kinds: Sequence[str]) -> list[str]:
    """The kinds of file that a photo should have, and does not."""
    found = {file.suffix.lower() for file in files}
    return [kind for kind in kinds if not found & KINDS[kind]]


def problem(files: Sequence[Path], kinds: Sequence[str], bits: int) -> str:
    """What to change in the camera, or nothing. Taking the photo again would not help."""
    if lacking := missing(files, kinds):
        return f"it saved no {' and no '.join(lacking)} file: change the file format in the camera"
    for file in files:
        if file.suffix.lower() in FINISHED:
            has, hdr = depth(file)
            if hdr:
                return "it saves HDR photos (HLG or PQ): turn that off, because their contrast is not comparable"
            if has < bits and file.suffix.lower() not in JPEG:
                return f"its HEIF has {has} bits instead of {bits}: turn on 10-bit photos"
        flash = tags(file).get(37385)
        if isinstance(flash, int) and flash & 1:
            return "the flash fired: turn it off"
    return ""


def advice(kinds: Sequence[str], bits: int) -> str:
    """What a plan leaves out of the best that a camera could give, or nothing."""
    if not kinds:
        return "the plan does not say which `files` to expect, so the file format is not checked"
    better = []
    if "raw" not in kinds:
        better.append("RAW")
    if "heif" not in kinds:
        better.append("HEIF instead of JPEG")
    elif bits < 10:
        better.append("10-bit HEIF")
    return f"if this camera has it, also use {' and '.join(better)}" if better else ""
