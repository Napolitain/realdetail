"""Which photo the page shows for a camera and a zoom, by the code of the page itself."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from realdetail import site

NODE = shutil.which("node")
RUN = "const [rows,kind,like,top,choice]=JSON.parse(process.argv[1]);console.log(fairest(rows,kind,"
RUN += "new Set(rows.filter(r=>like.includes(r.name))),top,choice).name)"


def photo(name: str, real: float | None, off: float, seconds: float = 0.01, focal: int = 35) -> dict[str, object]:
    return {"name": name, "values": {"real": real}, "off": off, "shot": {"seconds": seconds}, "focal": focal}


@pytest.mark.skipif(NODE is None, reason="needs Node.js")
@pytest.mark.parametrize(
    ("want", "rows", "usual", "kind"),
    [
        ("straight", [photo("sharp", 3000, 0.9), photo("straight", 2000, 0.2)], "", "finished"),
        ("quick", [photo("sharp", 3000, 0.2, 0.1), photo("quick", 2000, 0.3)], "", "finished"),
        ("slow", [photo("slow", 3000, 0.2, 0.1), photo("tilted", 2000, 0.9)], "", "finished"),
        ("middle", [photo("a", 1000, 0.2), photo("middle", 2000, 0.3), photo("c", 3000, 0.2)], "", "finished"),
        ("near", [photo("far", 3000, 0.2, focal=33), photo("near", 2000, 0.3)], "far", "finished"),
        ("straighter", [photo("straighter", 3000, 0.1), photo("usual", 2000, 0.4)], "usual", "finished"),
        ("usual", [photo("sharp", 3000, 0.2), photo("usual", 2000, 0.25)], "usual", "finished"),
        ("measured", [photo("unmeasured", None, 0.1), photo("measured", 2000, 0.9, 0.1)], "", "finished"),
        ("usual", [photo("a", 1, 0.2), photo("b", 2, 0.2), photo("usual", 3, 0.2)], "usual", "RAW"),
    ],
)
def test_the_fairest_photo_is_shown(want: str, rows: list[dict[str, object]], usual: str, kind: str) -> None:
    assert shown(rows, usual, kind, "fair") == want


@pytest.mark.skipif(NODE is None, reason="needs Node.js")
def test_the_sharpest_or_softest_is_shown_if_asked_for() -> None:
    rows = [photo("middle", 2000, 0.1), photo("sharp", 3000, 0.4, 0.1), photo("soft", 1000, 0.4), photo("no", None, 0)]
    assert [shown(rows, "", "finished", choice) for choice in ("fair", "sharp", "soft")] == ["middle", "sharp", "soft"]


def shown(rows: list[dict[str, object]], usual: str, kind: str, choice: str) -> str:
    page = Path(site.__file__).with_name("page.html").read_text()
    code = page[page.index("const ALIKE") : page.index("const closest=")]
    assert NODE is not None
    done = subprocess.run(
        [NODE, "-e", code + RUN, json.dumps([rows, kind, [usual], 35, choice])],
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()
