"""Tests for realdetail.compare."""

import csv
import json
import pickle
from collections.abc import Sequence
from pathlib import Path

import pytest

from realdetail import changes, compare
from realdetail.cameras import TALL
from realdetail.main import main
from realdetail.shapes import Shot
from realdetail.stance import Seen


def _write_setup(folder: Path, distance: float, steps: list[dict[str, object]], doubts: list[str]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "setup.json").write_text(
        json.dumps({"distance": distance, "steps": steps, "doubts": doubts}),
        encoding="utf-8",
    )


def _write_quality(folder: Path, rows: list[dict[str, str]], more: Sequence[str] = ()) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    fields = ["camera", "series", "focal", "Real detail up to", "MTF50 centre", "Grain %", "Empty col", *more]
    with (folder / "all-values.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def _write_seen_cache(folder: Path, name: str, seen: Seen) -> None:
    cache_dir = folder / ".measured"
    cache_dir.mkdir(parents=True, exist_ok=True)
    (cache_dir / f"setup-{name}").write_bytes(pickle.dumps(seen))


def _make_seen(path: Path, focal: float, width: float, sides: tuple[float, float] | None) -> Seen:
    return Seen(
        path=path,
        kind="finished",
        megapixels=12.0,
        bits=8,
        focal=focal,
        shot=Shot(seconds=0.01, aperture=2.0, iso=100),
        time="2026:12:24 12:00:00",
        width=width,
        roll=0.2,
        light=0.5,
        sides=sides,
        stand=None,
    )


def test_parse_zoom_range() -> None:
    assert compare.parse_zoom_range("") == (None, None)
    assert compare.parse_zoom_range("35") == (35.0, 35.0)
    assert compare.parse_zoom_range("14:85") == (14.0, 85.0)
    assert compare.parse_zoom_range(":50") == (None, 50.0)
    assert compare.parse_zoom_range("28:") == (28.0, None)


def test_compare_two_sessions_markdown_and_json(tmp_path: Path) -> None:
    day1 = tmp_path / "day1"
    day2 = tmp_path / "day2"
    _write_setup(
        day1,
        2210,
        [
            {
                "camera": "cam-a",
                "series": "jpeg",
                "zoom": 35.0,
                "width": 2740,
                "photos": 3,
                "sideways": 1.0,
                "upright": -0.6,
                "unsure": 0.3,
                "roll": -0.2,
                "right": -42,
                "below": 25,
                "lux": 60,
                "paper": 0.45,
            }
        ],
        [],
    )
    _write_setup(
        day2,
        2210,
        [
            {
                "camera": "cam-a",
                "series": "jpeg",
                "zoom": 35.5,
                "width": 2665,
                "photos": 5,
                "sideways": 0.7,
                "upright": 2.5,
                "unsure": 0.5,
                "roll": 0.2,
                "right": -30,
                "below": -78,
                "lux": 14000,
                "paper": 0.72,
            }
        ],
        ["cam-a: the top is 0.9 stops brighter"],
    )
    _write_seen_cache(day1, "a", _make_seen(day1 / "cam-a/jpeg/1.jpg", 35.0, 2740.0, (-0.12, -0.04)))
    _write_seen_cache(day2, "b", _make_seen(day2 / "cam-a/jpeg/1.jpg", 35.5, 2665.0, (-0.40, 0.86)))
    _write_quality(
        day1,
        [{"camera": "cam-a", "series": "jpeg", "focal": "35", "Real detail up to": "2800", "MTF50 centre": "1500"}],
    )
    _write_quality(
        day2,
        [{"camera": "cam-a", "series": "jpeg", "focal": "36", "Real detail up to": "3000", "MTF50 centre": "1600"}],
    )

    md = compare.run([day1, day2], ["cam-a"], "jpeg", "", 2210, "a4", 0.08, "all", "markdown")
    assert "### Setup — Overall summary" in md
    assert "### Setup — Step-by-step" in md
    assert "### Quality — Step-by-step" in md
    assert "Empty col" not in md
    assert "35.0 → 35.5" in md
    assert "-0.12 → -0.40" in md
    assert "-0.04 → +0.86" in md
    assert "2800 → 3000" in md
    assert "Light changed sharply" in md
    assert "Top/bottom light shifted" in md
    assert "Pitch shifted" in md
    assert "the top is 0.9 stops brighter" in md

    js = json.loads(compare.run([day1, day2], ["cam-a"], "jpeg", "", 2210, "a4", 0.08, "all", "json"))
    assert js["mode"] == "compare"
    assert js["right"]["steps"][0]["tb_stops"] == pytest.approx(0.86)

    out_csv = compare.run([day1, day2], ["cam-a"], "jpeg", "", 2210, "a4", 0.08, "setup", "csv")
    rows = list(csv.DictReader(out_csv.splitlines()))
    assert len(rows) == 2
    assert rows[0]["zoom"] == "35.0"
    assert rows[1]["zoom"] == "35.5"


def test_single_path_two_cameras_and_check_mode(tmp_path: Path) -> None:
    session = tmp_path / "sess"
    _write_setup(
        session,
        2210,
        [
            {
                "camera": "cam-a",
                "series": "jpeg",
                "zoom": 24.0,
                "width": 3900,
                "photos": 2,
                "sideways": 0.1,
                "upright": 0.2,
                "unsure": 0.3,
                "roll": 0.0,
                "right": 0,
                "below": 5,
                "lux": 100,
                "paper": 0.5,
            },
            {
                "camera": "cam-b",
                "series": "jpeg",
                "zoom": 24.0,
                "width": 3950,
                "photos": 2,
                "sideways": 0.5,
                "upright": 0.4,
                "unsure": 0.3,
                "roll": 0.3,
                "right": -10,
                "below": 8,
                "lux": 110,
                "paper": 0.52,
            },
        ],
        [],
    )
    check_md = compare.run([session], ["cam-a"], "", "20:30", 2210, "a4", 0.08, "all", "markdown")
    assert "## Setup & quality check:" in check_md
    assert "No `all-values.csv` found" in check_md

    ab_md = compare.run([session], ["cam-a", "cam-b"], "", "", 2210, "a4", 0.08, "setup", "markdown")
    assert "## Compare: cam-a → cam-b" in ab_md


def test_cli_compare_and_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    day1 = tmp_path / "day1"
    _write_setup(day1, 2210, [], [])
    assert main(["compare", str(day1), "--format", "json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["mode"] == "check"

    with pytest.raises(SystemExit):
        main(["compare", str(day1), str(day1), str(day1)])


def test_stale_cache_pickle_is_skipped(tmp_path: Path) -> None:
    folder = tmp_path / "stale"
    cache_dir = folder / ".measured"
    cache_dir.mkdir(parents=True, exist_ok=True)
    (cache_dir / "setup-bad").write_bytes(b"not a valid pickle")
    assert compare.load_side(folder, compare.Query()).steps == []


def test_a_whole_test_is_compared_camera_by_camera(tmp_path: Path) -> None:
    old = [
        {"camera": "sony", "series": "jpeg", "focal": "85", "Real detail up to": "2000"},
        {"camera": "vivo", "series": "raw", "focal": "85", "Real detail up to": "1000"},
    ]
    more = [
        {"camera": "vivo", "series": "jpeg", "focal": "85", "Real detail up to": "1500"},
        {"camera": "canon", "series": "jpeg", "focal": "85", "Real detail up to": "800"},
    ]
    _write_quality(tmp_path / "before", old)
    _write_quality(tmp_path / "after", [old[0], {**old[1], "Real detail up to": "1100"}, *more])
    text = compare.run([tmp_path / "before", tmp_path / "after"], [], "", "", 2210, "a4", 0.08, "quality", "markdown")
    assert "| sony jpeg | 85 → 85 | 2000 → 2000 |" in text
    assert "| vivo raw | 85 → 85 | 1000 → 1100 |" in text
    assert "| canon jpeg | — → 85 | — → 800 |" in text


def test_only_changes_are_listed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    row = {"camera": "sony", "series": "jpeg", "focal": "85", "Real detail up to": "2000"}
    _write_quality(tmp_path / "before", [row, row, {**row, "focal": "35"}, {**row, "camera": "old"}])
    _write_quality(
        tmp_path / "after",
        [row, {**row, "Real detail up to": "1900"}, {**row, "focal": "35"}, {**row, "camera": "new"}],
    )
    both = [str(tmp_path / "before"), str(tmp_path / "after")]
    assert main(["compare", *both, "--only", "changes"]) == 0
    text = capsys.readouterr().out
    assert "- Same: 2 of 4 rows" in text
    assert "- New: 1\n  - new jpeg 85 mm: real detail 2000" in text
    assert "- Gone: 1\n  - old jpeg 85 mm" in text
    assert "- Changed: 1\n  - sony jpeg 85 mm #2: Real detail up to: 2000 → 1900" in text
    for wrong in ([*both, "--camera", "sony"], [both[0]], [both[0], str(tmp_path)]):
        with pytest.raises(SystemExit):
            main(["compare", *wrong, "--only", "changes"])


def test_new_columns_do_not_change_every_row(tmp_path: Path) -> None:
    for name, text in {
        "before": "camera,focal\nsony,85\n",
        "after": "camera,focal,Sensor limit\nsony,85,6336\n",
    }.items():
        (tmp_path / name).mkdir()
        (tmp_path / name / "all-values.csv").write_text(text)
    text = changes.document(tmp_path / "before", tmp_path / "after")
    assert "- Same: 1 of 1 rows" in text
    assert "- New values in each row: Sensor limit" in text


def test_two_photos_are_compared_over_the_same_wall(tmp_path: Path) -> None:
    """Both have 2 lines per mm of wall, but one shows 10% more wall under the same name."""
    row = {"camera": "a", "series": "jpeg", "focal": "300", "Grain %": "2"}
    _write_quality(tmp_path / "before", [{**row, "Real detail up to": "2200", TALL: "1100"}], [TALL])
    _write_quality(tmp_path / "after", [{**row, "Real detail up to": "2000", TALL: "1000"}], [TALL])
    _write_quality(tmp_path / "old", [{**row, "Real detail up to": "2200"}])
    told = [
        compare.run([tmp_path / name, tmp_path / "after"], [], "", "", 2210, "a4", 0.08, "quality", "markdown")
        for name in ("before", "old")
    ]
    assert "2000 → 2000" in told[0]
    assert "2.00 → 2.00" in told[0]
    assert "2200 → 2000" in told[1]
