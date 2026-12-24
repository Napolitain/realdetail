import hashlib
from dataclasses import replace
from pathlib import Path

import pytest
from PIL import Image

from realdetail import teardown
from realdetail.teardown import Copied, Doubt

START = 1_798_106_400  # 2026-12-24 10:00:00 UTC


def entry(shot: int = 1, name: str = "a.jpg", data: bytes = b"photo") -> Copied:
    digest = hashlib.sha256(data).hexdigest()
    return Copied("PHONE", shot, f"/sdcard/DCIM/Camera/{name}", len(data), START + 1, digest, START, START + 3, "+0100")


def dated(path: Path, time: str, zone: str = "") -> Path:
    image = Image.new("RGB", (8, 8))
    about = image.getexif()
    about.get_ifd(34665).update({36867: time} | ({36881: zone} if zone else {}))
    image.save(path, exif=about)
    return path


def test_everything_that_agrees_may_go(tmp_path: Path) -> None:
    one = entry()
    copy = dated(tmp_path / "a.jpg", "2026:12:24 11:00:01")
    assert teardown.objection(one, (one.size, one.modified), [one], copy) == ""


GOOD = entry()


@pytest.mark.parametrize(
    ("other", "why"),
    [
        (replace(GOOD, path="/sdcard/Download/a.jpg"), "not a photo of the camera"),
        (replace(GOOD, path="/sdcard/DCIM/../a.jpg"), "not a photo of the camera"),
        (replace(GOOD, path="/sdcard/DCIM/a.mp4"), "not a photo of the camera"),
        (replace(GOOD, size=6), "changed on the phone"),
        (replace(GOOD, before=START + 4), "not saved while"),
        (replace(GOOD, after=START - 2), "not saved while"),
    ],
)
def test_any_difference_keeps_a_photo(other: Copied, why: str) -> None:
    assert why in teardown.objection(other, (GOOD.size, GOOD.modified), [other], Path("a.jpg"))


def test_photos_need_a_copy_a_fitting_time_and_a_shot_of_their_own(tmp_path: Path) -> None:
    one = entry()
    now = (one.size, one.modified)
    assert "no identical copy" in teardown.objection(one, now, [one], None)
    burst = [one, entry(name="b.jpg")]
    assert "several such files" in teardown.objection(one, now, burst, Path("a.jpg"))
    assert teardown.objection(one, now, [one, entry(name="a.dng")], Path("missing.jpg")) == ""
    yesterday = dated(tmp_path / "a.jpg", "2026:12:23 11:00:01")
    assert "another time" in teardown.objection(one, now, [one], yesterday)


def test_time_uses_the_zone_of_the_file_before_that_of_the_phone(tmp_path: Path) -> None:
    assert teardown.taken_at(dated(tmp_path / "a.jpg", "2026:12:24 11:00:00"), "+0100") == START
    assert teardown.taken_at(dated(tmp_path / "b.jpg", "2026:12:24 02:00:00", "-08:00"), "+0100") == START
    assert teardown.taken_at(tmp_path / "missing.jpg", "+0100") is None


def test_list_must_be_whole(tmp_path: Path) -> None:
    ledger = tmp_path / "phone" / "list.jsonl"
    assert teardown.read(ledger) == []
    good = [entry(1), entry(1, "a.dng"), entry(2, "b.jpg")]
    teardown.write(ledger, good[:2])
    teardown.write(ledger, good[2:])
    assert teardown.read(ledger) == good
    for bad, why in (
        ([entry(1), entry(3, "b.jpg")], "misses a shot"),
        ([entry(1), entry(2, "b.jpg"), entry(1, "c.jpg")], "misses a shot"),
        ([entry(1), entry(2)], "twice"),
    ):
        ledger.unlink()
        teardown.write(ledger, bad)
        with pytest.raises(Doubt, match=why):
            teardown.read(ledger)
    ledger.write_text('{"shot": 1}\n')
    with pytest.raises(Doubt, match="damaged"):
        teardown.read(ledger)


def test_content_is_compared_on_the_phone_just_before(tmp_path: Path) -> None:
    (tmp_path / "a.jpg").write_bytes(b"photo")
    one, deleted = entry(), []
    listed = {one.path: (one.size, one.modified)}
    count, stay = teardown.remove([one], [tmp_path], lambda: listed, lambda _: "other", deleted.append)
    assert (count, deleted) == (0, [])
    assert "differs" in stay[one.path]


def test_stops_if_the_phone_does_something_unexpected(tmp_path: Path) -> None:
    (tmp_path / "a.jpg").write_bytes(b"photo")
    one = entry()
    now = (one.size, one.modified)
    with pytest.raises(Doubt, match="did not remove"):
        teardown.remove([one], [tmp_path], lambda: {one.path: now}, lambda _: one.sha256, lambda _: None)
    lists = iter([{one.path: now, "/sdcard/DCIM/mine.jpg": (1, 1)}, {}])
    with pytest.raises(Doubt, match=r"other photos are gone.*mine\.jpg"):
        teardown.remove([one], [tmp_path], lambda: next(lists), lambda _: one.sha256, lambda _: None)


def test_links_are_not_copies(tmp_path: Path) -> None:
    (tmp_path / "real").write_bytes(b"photo")
    (tmp_path / "a.jpg").symlink_to(tmp_path / "real")
    assert teardown.copy_of(entry(), [tmp_path, tmp_path / "missing"]) is None
    assert teardown.copy_of(replace(entry(), path="/sdcard/DCIM/real"), [tmp_path]) == tmp_path / "real"
