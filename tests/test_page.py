"""Which photo the page shows for a camera and a zoom, by the code of the page itself."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from realdetail import light, site

NODE = shutil.which("node")
RUN = "const [rows,kind,like,top,choice]=JSON.parse(process.argv[1]);console.log(fairest(rows,kind,"
RUN += "new Set(rows.filter(r=>like.includes(r.name))),top,choice).name)"


def photo(name: str, real: float | None, off: float, seconds: float = 0.01, focal: int = 35) -> dict[str, object]:
    return {"name": name, "values": {"real": real}, "off": off, "shot": {"seconds": seconds}, "zoom": focal}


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


@pytest.mark.skipif(NODE is None, reason="needs Node.js")
@pytest.mark.parametrize(
    ("zoom", "want", "nearest"),
    [(35, "straight", 36), (50, "long", 48), (28, "straight", 36), (24, None, 36), (230, None, 48)],
)
def test_corners_are_only_from_photos_close_to_the_zoom(zoom: int, want: str | None, nearest: int) -> None:
    rows = [
        photo("straight", 2000, 0.1, focal=36) | {"corners": ["a"]},
        photo("sharp", 3000, 0.9, focal=36) | {"corners": ["a"]},
        photo("long", 2000, 0.1, focal=48) | {"corners": ["a"]},
        photo("no corners", 2000, 0.1, focal=zoom) | {"corners": None},
    ]
    run = f"const f=cornered({json.dumps(rows)},{zoom},'finished',new Set(),'fair');"
    found = json.loads(in_page(run + "console.log(JSON.stringify([f.r?f.r.name:null,f.top]))"))
    assert found == [want, nearest]


@pytest.mark.skipif(NODE is None, reason="needs Node.js")
def test_scores_are_counted_over_the_same_wall() -> None:
    """Three photos with 2 lines per mm of wall, which show 1000, 500 and 200 mm, under misleading names."""
    values = [
        {"real": 2.0 * tall, "sensor": 4.0 * tall, "sensor pixels": 3.0 * tall, "grain": 100 / tall, "kept": 90}
        for tall in (1000, 500, 200)
    ]
    rows = [
        {"focal": name, "zoom": 50000 / tall, "values": one, "curves": {}}
        for name, tall, one in zip((70, 90, 300), (1000, 500, 200), values, strict=True)
    ]
    run = f"const D={{wall:50000}};console.log(JSON.stringify([tall(100),...{json.dumps(rows)}"
    run += ".map(r=>{const c=cropped(r,100),v=c.v;"
    run += "return[v.real,v.sensor,v['sensor pixels'],v.grain,v.kept,c.far]})]))"
    wall, wide, same, narrow = json.loads(in_page(run, start="const tall=", end="// Values of the corners", skip=True))
    assert wall == 500
    assert wide == same == [1000, 2000, 1500, 0.2, 90, False]
    assert narrow == [None, None, None, None, 90, True]


@pytest.mark.skipif(NODE is None, reason="needs Node.js")
def test_the_sharpest_is_the_one_with_most_lines_on_the_same_wall() -> None:
    rows = [photo("more of the wall", 3000, 0.1, focal=34), photo("less", 2950, 0.1, focal=36)]
    assert shown(rows, "", "finished", "sharp") == "less"


def shown(rows: list[dict[str, object]], usual: str, kind: str, choice: str) -> str:
    return in_page(RUN, json.dumps([rows, kind, [usual], 35, choice]))


def in_page(
    run: str, *arguments: str, start: str = "const ALIKE", end: str = "const closest=", skip: bool = False
) -> str:
    """What `run` prints after a part of the page: the one that chooses photos, or another. With `skip`, without
    the functions in between that need the whole page."""
    page = Path(site.__file__).with_name("page.html").read_text()
    code = page[page.index(start) : page.index(end)]
    if skip:
        code = code[: code.index("const own=")] + code[code.index("// Cropping keeps the pixels") :]
    assert NODE is not None
    done = subprocess.run([NODE, "-e", code + run, *arguments], capture_output=True, text=True, check=True)
    return done.stdout.strip()


@pytest.mark.skipif(NODE is None, reason="needs Node.js")
def test_every_group_of_light_is_a_scenario_from_dark_to_bright() -> None:
    names = [light.named(f"{low}-{high}") for low, high in light.GROUPS]
    mixed = [names[-1], "about 400 lux", "unknown light", *names[:-1]]
    run = f"console.log(JSON.stringify([Object.keys(SCENES),{json.dumps(mixed)}"
    run += ".sort((a,b)=>brightness(a)-brightness(b))]))"
    known, ordered = json.loads(in_page(run, start="// What the groups of light", end="const lamp="))
    assert known == names
    assert ordered == ["unknown light", *names[:-1], "about 400 lux", names[-1]]


@pytest.mark.skipif(NODE is None, reason="needs Node.js")
@pytest.mark.parametrize(
    ("off", "clicks", "want"),
    [
        ([], ["a"], ["a"]),
        ([], ["a", "a"], []),
        (["a"], ["b"], ["a", "b"]),
        (["a", "b"], ["c"], []),  # the last one: all come back
        (["a", "other light"], ["b", "c"], ["other light"]),
    ],
)
def test_a_camera_can_be_switched_off_but_never_all(off: list[str], clicks: list[str], want: list[str]) -> None:
    run = f"const off=new Set({json.dumps(off)});for(const id of {json.dumps(clicks)})flip(off,id,['a','b','c']);"
    found = in_page(run + "console.log(JSON.stringify([...off].sort()))", start="const settle=", end="const lit_here=")
    assert json.loads(found) == want
