import json
from collections.abc import Callable
from pathlib import Path

import pytest

from realdetail import outside, profiles, session

PHONE = """
name = "Made up"
how = "phone"
match_model = "MU-1"
match_manufacturer = "acme"
app = "camera.app/"
steps = [{ zoom = 35, taps = [[1, 2]] }, { zoom = 225, ask = "Pinch to 10x." }, { zoom = 50 }]

[notes]
anything = "goes"
"""


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    (tmp_path / "made-up.toml").write_text(PHONE)
    return tmp_path


def cables(*models: str, sony: str = "") -> Callable[..., str]:
    """Answers like adb and cdb. Each phone has its place in the list as its number."""

    def ask(*words: str, seconds: float = 0) -> str:
        match words:
            case ("adb", "devices"):
                rows = "".join(f"{number}\tdevice\n" for number in range(len(models)))
                return f"List of devices attached\n{rows}9\tunauthorized\n\n"
            case ("adb", "-s", number, "shell", "getprop", what):
                return f"{models[int(number)] if what.endswith('model') else 'ACME'}\n"
            case ("cdb", "devices", "--json"):
                if not sony:
                    raise outside.Problem("cdb is not installed")
                return json.dumps([{"id": "1:2", "usb": "054c:0e0c", "name": sony}])
            case _:
                return " ".join(words)

    return ask


def test_profiles_of_the_repository_are_valid_and_private() -> None:
    assert {"sony-a7r5", "vivo-x200-ultra"} <= set(profiles.names())
    for name in profiles.names():
        one = session.device({"profile": name})
        assert one.folder == name
        assert one.match_model
        assert "/Users/" not in (profiles.FOLDER / f"{name}.toml").read_text()


def test_a_plan_replaces_values_of_a_profile(folder: Path) -> None:
    one = session.device({"profile": "made-up", "series": "night", "zooms": [35, 225]}, folder)
    assert (one.folder, one.series, one.app) == ("made-up", "night", "camera.app/")
    assert [step.zoom for step in one.steps] == [225, 35]
    assert one.steps[1].taps == [[1, 2]]
    assert session.device({"profile": str(folder / "made-up.toml")}).name == "Made up"


@pytest.mark.parametrize(
    ("values", "why"),
    [
        ({"profile": "other"}, "no profile"),
        ({"zooms": [36]}, "does not have"),
        ({"colour": "red"}, "`colour` is not known"),
        ({"bits": "ten"}, "`bits` must be a whole number"),
        ({"steps": [{"zoom": "far"}]}, "`zoom` must be a number"),
        ({"steps": [{"taps": [[1, 2]]}]}, "needs its `zoom`"),
        ({"setup": [[1, 2, 3]]}, "a tap is"),
        ({"lenses": [{"glass": 6.5, "shows": 23.8}]}, "every lens needs"),
        ({"lenses": [{"focal": 6.5}]}, "`focal` is not known"),
        ({"start": "messages.app/.Main"}, "same app"),
        ({"saves": "/sdcard/Pictures"}, "`saves`"),
        ({"saves": "/sdcard/DCIM/../Pictures"}, "`saves`"),
    ],
)
def test_mistakes_in_a_profile_are_explained(folder: Path, values: dict[str, object], why: str) -> None:
    with pytest.raises(session.Problem, match=why):
        session.device({"profile": "made-up"} | values, folder)


def test_broken_and_incomplete_profiles(folder: Path) -> None:
    (folder / "broken.toml").write_text("name =")
    with pytest.raises(session.Problem, match="not a TOML file"):
        session.device({"profile": "broken"}, folder)
    with pytest.raises(session.Problem, match="no `folder` and no `how` and no `steps`"):
        session.device({"name": "x"})


def test_connected_cameras_find_their_profile(folder: Path) -> None:
    found, why = profiles.connected(cables("MU-1B", sony="ILCE-7RM5"))
    assert [(one.how, one.model) for one in found] == [("phone", "MU-1B"), ("sony", "ILCE-7RM5")]
    assert why == []
    assert profiles.detected(found, why, folder) == "made-up"
    assert profiles.matching(found[1], folder) == []
    assert profiles.matching(found[1]) == ["sony-a7r5"]


def test_what_to_do_without_one_clear_profile(folder: Path) -> None:
    found, why = profiles.connected(cables())
    with pytest.raises(session.Problem, match=r"no camera found.*cdb is not installed"):
        profiles.detected(found, why, folder)
    with pytest.raises(session.Problem, match="no profile for Other"):
        profiles.detected(profiles.connected(cables("Other"))[0], [], folder)
    (folder / "second-app.toml").write_text(PHONE)
    with pytest.raises(session.Problem, match="made-up, second-app"):
        profiles.detected(profiles.connected(cables("MU-1"))[0], [], folder)


def test_only_the_camera_of_the_profile_is_ever_used() -> None:
    ask = cables("Other", "MU-1", sony="ILCE-7RM5")
    assert profiles.reached("phone", "MU-1", "acme", ask)("adb", "shell", "x") == "adb -s 1 shell x"
    assert profiles.reached("sony", "ILCE-7RM5", "", ask)("cdb", "shoot") == "cdb --device 1:2 shoot"
    with pytest.raises(session.Problem, match="no cameras"):
        profiles.reached("phone", "MU-2", "", ask)
    with pytest.raises(session.Problem, match="2 cameras"):
        profiles.reached("phone", "MU-1", "", cables("MU-1", "MU-1"))


def test_the_person_is_asked_once_for_each_step(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []

    def confirm(text: str) -> bool:
        asked.append(text)
        return True

    monkeypatch.setattr(outside, "confirm", confirm)
    far, near = session.Step(70, ask="Turn to 70."), session.Step(35)
    camera = session.Sony(session.Device("Sony", "sony", "sony", [far, near]))
    for step in (far, far, near, far):
        camera.prepare(step)
    assert asked == ["Turn to 70.", "Turn to 70."]
    monkeypatch.setattr(outside, "confirm", lambda _: False)
    camera.prepare(near)
    with pytest.raises(session.Problem, match="needs a person at the keyboard"):
        camera.prepare(far)


def test_enter_confirms_and_no_keyboard_does_not(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("builtins.input", lambda: "")
    assert outside.confirm("Turn it.")

    def closed() -> str:
        raise EOFError

    monkeypatch.setattr("builtins.input", closed)
    assert not outside.confirm("Turn it.")


def test_fast_capture_stops_for_each_step_that_needs_a_hand() -> None:
    a, b, c, d = (session.Step(zoom, ask=ask) for zoom, ask in ((225, ""), (100, "Pinch."), (50, ""), (35, "Pinch.")))
    found = session.batches([(Path(), step, 5) for step in (a, b, c, d)])
    assert [[step.zoom for _, step, _ in batch] for batch in found] == [[225], [100, 50], [35]]


def test_opening_the_app_and_swiping(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(session.time, "sleep", lambda _: None)
    sent: list[str] = []

    def adb(*words: str, seconds: float = 0) -> str:
        if words[2] == "dumpsys":
            return f"mCurrentFocus=Window{{1 u0 {'camera.app' if sent else 'home.app'}/.Main}}"
        sent.append(" ".join(words[2:]))
        return ""

    step = session.Step(35, [[1, 2, 3, 4, 300]])
    device = session.Device(
        "Phone", "phone", "phone", [step], app="camera.app/", start="camera.app/.Main", setup=[[5, 6]]
    )
    phone = session.Phone(device, tmp_path, adb)
    session.begin(device, phone)
    phone.prepare(step)
    assert sent == ["am start -n camera.app/.Main", "input tap 5 6", "input swipe 1 2 3 4 300"]
    phone.open()  # already in front: not started again, but still put into the right mode
    assert sent[3:] == ["input tap 5 6"]
