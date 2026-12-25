"""Builds the public website from a measured folder, without anything private.

Only what is named here is copied. Pictures are cut to the chart and saved again, so they hold
no place, date or serial number, and names of photo files are left out.
"""

import base64
import hashlib
import io
import json
import re
import shutil
from collections.abc import Sequence
from pathlib import Path
from typing import cast

from PIL import Image

from realdetail import chart, detail, drawing
from realdetail.shapes import Point, Report, Row

ROW = (
    *("cam", "camera", "lens", "reach", "series", "kind", "megapixels", "focal", "photos", "spread"),
    *("tall", "zoom", "apart"),
    *(
        "scale",
        "smoothed",
        "range",
        "unstable",
        "shot",
        "lux",
        "light",
        "angle",
        "off",
        "left",
        "aside",
        "lines",
        "curves",
        "values",
        "doubt",
        "limit",
        "hung",
    ),
)
# What may be seen, in mm from the middle: the five sheets and a narrow border.
SEEN, SEEN_BOARD = (
    (across / 2 + chart.SHEET[0] / 2 + 10, down / 2 + chart.SHEET[1] / 2 + 10)
    for across, down in (chart.SPAN, chart.BOARD_SPAN)
)
LARGEST = 25 * 2**20  # bytes in one file that Cloudflare Pages accepts
OUTSIDE = re.compile(r'<link rel="stylesheet" href="https://fonts[^>]*>')
FONT = """@font-face{font-family:Archivo;font-weight:400 800;font-stretch:75% 125%;font-display:swap;
src:url(font/archivo.woff2) format("woff2")}"""
DATA = re.compile(r"const D=(\{.*\});$", re.MULTILINE)


class Unsafe(Exception):
    """Something that must not be published."""


def picture(data: str) -> Image.Image:
    """The picture in a data address, without anything but its pixels."""
    with Image.open(io.BytesIO(base64.b64decode(data.split(",", 1)[1]))) as image:
        return image.convert("RGB").copy()


def save(image: Image.Image, folder: Path) -> str:
    """Writes a picture under a name that says nothing, and returns its address on the site."""
    file = io.BytesIO()
    image.save(file, "WEBP", quality=82, method=4)
    name = f"{hashlib.sha256(file.getvalue()).hexdigest()[:20]}.webp"
    (folder / name).write_bytes(file.getvalue())
    return f"{folder.name}/{name}"


def cut(image: Image.Image, place: Sequence[float], seen: Point) -> tuple[Image.Image, list[float]]:
    """The part of a picture within `seen` mm of the middle, and its place on the wall in mm."""
    left, top, width, height = place
    dots = image.width / width
    x0, y0 = max(left, -seen[0]), max(top, -seen[1])
    x1, y1 = min(left + width, seen[0]), min(top + height, seen[1])
    box = [round((x0 - left) * dots), round((y0 - top) * dots), round((x1 - left) * dots), round((y1 - top) * dots)]
    return image.crop((box[0], box[1], box[2], box[3])), [x0, y0, x1 - x0, y1 - y0]


def public(row: Row, folder: Path) -> dict[str, object]:
    """One row of the page with only what may be public."""
    # Behind the outdoor board may be people or a house: cut to it unless the wall chart was recognized.
    seen = SEEN if row.get("hung") == "wall" else SEEN_BOARD
    whole, whole_at = cut(picture(row["view"]["whole"]), row["view"]["wholeAt"], seen)
    sheet, sheet_at = cut(picture(row["view"]["sheet"]), row["view"]["sheetAt"], seen)
    corners = row.get("corners")
    named: dict[str, object] = dict(row)
    return {name: named[name] for name in ROW} | {
        "crop": save(picture(row["crop"]), folder),
        "corners": [save(picture(one), folder) for one in corners] if corners is not None else None,
        "view": {
            "whole": save(whole, folder),
            "sheet": save(sheet, folder),
            "wholeAt": whole_at,
            "sheetAt": sheet_at,
            "photo": row["view"]["wholeAt"],
        },
    }


def build(folder: Path, out: Path, address: str | None = None) -> dict[str, int]:
    """Writes the website of a measured `folder` to `out`, and returns the size of each file.

    A site with several addresses names the main one, `address`, so that search engines count them as one.
    """
    if address is not None and not ADDRESS.fullmatch(address):
        raise Unsafe(f"{address} is not an address such as https://example.org")
    template = Path(__file__).with_name("page.html").read_text()
    found = DATA.search((folder / "report.html").read_text())
    if not found:
        raise Unsafe("report.html has no data: run `realdetail measure` first")
    data = cast("Report", json.loads(found[1]))
    if out.exists():
        # Only ever clear a folder that this function made.
        if any(out.iterdir()) and not (out / ".realdetail-site").exists():
            raise Unsafe(f"{out} holds something else")
        shutil.rmtree(out)
    (out / "pictures").mkdir(parents=True)
    (out / ".realdetail-site").touch()
    (out / ".assetsignore").write_text(".realdetail-site\n.assetsignore\n")
    (out / "_headers").write_text(HEADERS + (MAIN.format(address=address) if address is not None else ""))
    page: dict[str, object] = {name: data[name] for name in ("cameras", "grid", "wall", "notes", "titles")}
    page["problems"] = [f"{len(data['problems'])} photos"] if data["problems"] else []
    page["rows"] = [public(row, out / "pictures") for row in data["rows"]]
    page["printed"] = save(picture(data["printed"]), out / "pictures")
    # Drawn again, not taken from the report, and without loss.
    sheet = drawing.picture()
    name = f"pictures/{hashlib.sha256(sheet).hexdigest()[:20]}.webp"
    (out / name).write_bytes(sheet)
    page["drawing"] = drawing.drawing(name)
    # Visitors load nothing from other servers, which would see their addresses.
    shutil.copytree(Path(__file__).with_name("font"), out / "font")
    template = OUTSIDE.sub(f"<style>{FONT}</style>", template)
    text = json.dumps(page, ensure_ascii=False).replace("<", "\\u003c")
    (out / "index.html").write_text(template.replace("/*DATA*/null", text))
    detail.write_all(out / "charts")
    check(out)
    return {str(file.relative_to(out)): file.stat().st_size for file in out.rglob("*") if file.is_file()}


HEADERS = """/*
  X-Content-Type-Options: nosniff
  Referrer-Policy: no-referrer
  Content-Security-Policy: default-src 'none'; img-src 'self'; font-src 'self'; script-src 'unsafe-inline'; \
style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'
/pictures/*
  Cache-Control: public, max-age=31536000, immutable
"""
MAIN = """/
  Link: <{address}/>; rel="canonical"
"""
ADDRESS = re.compile(r"https://[a-z0-9-]+(\.[a-z0-9-]+)+")
PRIVATE = {
    "a file name of a photo": re.compile(r"(IMG_|DSC|PXL_)\d|\bP\d{7}\b|\d{8}_\d{6}"),
    "a folder of a computer": re.compile(r"/(Users|home)/\w"),
    "an email address": re.compile(r"\b[\w.]+@[\w-]+\.[a-z]{2,}"),
    "a tailnet address": re.compile(r"\.ts\.net"),
    "something loaded from another server": re.compile(r"""(?:src|href)=["']?https?://|url\(["']?https?://"""),
}


def check(out: Path) -> None:
    """Stops if something private or too large is on the site."""
    text = (out / "index.html").read_text()
    for what, pattern in PRIVATE.items():
        if seen := pattern.search(text):
            raise Unsafe(f"the page holds {what}: {seen[0]}")
    for file in out.rglob("*"):
        if file.is_file() and file.stat().st_size > LARGEST:
            raise Unsafe(f"{file.name} is too large for Cloudflare Pages")
        if file.suffix == ".webp":
            with Image.open(file) as image:
                if image.getexif() or image.info.keys() & {"exif", "xmp", "icc_profile"}:
                    raise Unsafe(f"{file.name} holds more than pixels")
