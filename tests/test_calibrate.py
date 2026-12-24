"""Tests for realdetail.calibrate."""

import json
import subprocess
from pathlib import Path

import pytest

from realdetail import calibrate
from realdetail.main import main
from realdetail.shapes import Shot
from realdetail.sheet import Stand
from realdetail.stance import Seen


def _make_seen(
    path: Path,
    focal: float = 85.0,
    width: float = 1125.0,
    roll: float = 0.1,
    light: float = 0.5,
    sides: tuple[float, float] | None = (-0.1, 0.05),
    turn: tuple[float, float] = (0.002, 0.002),
    aim_pt: tuple[float, float] = (4.0, 4.0),
) -> Seen:
    return Seen(
        path=path,
        kind="finished",
        megapixels=12.0,
        bits=8,
        focal=focal,
        shot=Shot(seconds=0.01, aperture=2.0, iso=100),
        time="2026:12:24 12:00:00",
        width=width,
        roll=roll,
        light=light,
        sides=sides,
        stand=Stand(turn=turn, aim=aim_pt, unsure=0.005),
    )


def test_load_profiles_and_match() -> None:
    profiles = calibrate.load_profiles(Path("profiles"))
    assert len(profiles) >= 2
    vivo = calibrate.DetectedDevice(transport="adb", model="V2454A", manufacturer="vivo")
    matched = calibrate.match_profile(vivo, profiles)
    assert matched is not None
    assert matched.how == "phone"
    assert matched.to_device().keep is False

    sony = calibrate.DetectedDevice(transport="cdb", model="ILCE-7RM5", manufacturer="Sony")
    matched_sony = calibrate.match_profile(sony, profiles)
    assert matched_sony is not None
    assert matched_sony.how == "sony"

    unknown = calibrate.DetectedDevice(transport="adb", model="UnknownPhone", manufacturer="Acme")
    assert calibrate.match_profile(unknown, profiles) is None


def test_load_profile_invalid_how(tmp_path: Path) -> None:
    bad = tmp_path / "bad.toml"
    bad.write_text('name = "Bad"\nhow = "bluetooth"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="phone, sony, or hand"):
        calibrate.load_profile(bad)


def test_evaluate_seen_pass_and_fail(tmp_path: Path) -> None:
    target = calibrate.Target(distance=2210.0, zoom=85.0, lux=630.0)
    tols = calibrate.Tolerances(distance=0.04, sideways=1.0, upright=1.0, roll=2.0, lux_ratio=4.0, position_mm=50.0)

    good = _make_seen(
        tmp_path / "good.jpg",
        focal=85.0,
        width=1125.0,
        roll=0.1,
        sides=(-0.1, 0.05),
        turn=(0.0, 0.0),
        aim_pt=(0.0, 0.0),
    )
    ev_good = calibrate.evaluate_seen("good.jpg", good, target, 1.0, tols)
    assert ev_good.chart_found is True
    assert ev_good.passed is True
    md = calibrate.render_evaluation(ev_good, "markdown")
    assert "**PASS**" in md
    assert "| Metric | Current | Target | Delta | Status |" in md

    bad = _make_seen(
        tmp_path / "bad.jpg",
        focal=85.0,
        width=1300.0,
        roll=4.0,
        sides=(-0.5, 0.9),
        turn=(0.06, 0.05),
        aim_pt=(120.0, 120.0),
    )
    ev_bad = calibrate.evaluate_seen("bad.jpg", bad, target, 1.0, tols)
    assert ev_bad.passed is False
    assert ev_bad.move != ""
    js = json.loads(calibrate.render_evaluation(ev_bad, "json"))
    assert js["passed"] is False
    statuses = {m["label"]: m["status"] for m in js["metrics"]}
    assert statuses["Light T/B"] == "WARN"
    assert statuses["Roll / tilt"] == "FAIL"


def test_target_from_reference(tmp_path: Path) -> None:
    (tmp_path / "setup.json").write_text(
        json.dumps(
            {
                "distance": 2210,
                "steps": [
                    {
                        "camera": "cam-a",
                        "series": "jpeg",
                        "zoom": 85.0,
                        "width": 1121,
                        "photos": 3,
                        "sideways": 0.2,
                        "upright": -0.3,
                        "roll": 0.1,
                        "right": 5,
                        "below": -10,
                        "lux": 500,
                    }
                ],
                "doubts": [],
            }
        ),
        encoding="utf-8",
    )
    fallback = calibrate.Target(distance=2210.0, zoom=80.0)
    target = calibrate.target_from_reference(tmp_path, "cam-a", fallback, "a4")
    assert target.zoom == 85.0
    assert target.sideways == pytest.approx(0.2)
    assert target.lux == pytest.approx(500.0)


def test_detect_connected_mocked(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        if cmd[:2] == ["adb", "devices"]:
            return subprocess.CompletedProcess(cmd, 0, "List of devices attached\nSERIAL1\tdevice\n", "")
        if "ro.product.model" in cmd:
            return subprocess.CompletedProcess(cmd, 0, "V2454A\n", "")
        if "ro.product.manufacturer" in cmd:
            return subprocess.CompletedProcess(cmd, 0, "vivo\n", "")
        if cmd[:2] == ["cdb", "status"]:
            return subprocess.CompletedProcess(cmd, 0, "ILCE-7RM5\n", "")
        return subprocess.CompletedProcess(cmd, 1, "", "")

    monkeypatch.setattr(calibrate.subprocess, "run", fake_run)
    found = calibrate.detect_connected()
    assert len(found) == 2
    assert found[0].transport == "adb"
    assert found[0].model == "V2454A"
    assert found[1].transport == "cdb"


def test_cli_list_profiles_and_empty_replay(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["calibrate", "--list-profiles"]) == 0
    out = capsys.readouterr().out
    assert "vivo-x200-ultra.toml" in out
    assert "sony-a7r5.toml" in out

    empty = tmp_path / "empty"
    empty.mkdir()
    assert main(["calibrate", "--path", str(empty)]) == 1
