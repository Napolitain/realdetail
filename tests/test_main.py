from pathlib import Path

from PIL import Image

from realdetail import chart, faults, main
from realdetail.photos import finished
from tests.made_up import middle_of


def test_every_chart_is_written(tmp_path: Path) -> None:
    assert main.main(["charts", str(tmp_path)]) == 0
    assert {file.name for file in tmp_path.iterdir()} == {
        "sharpness-a4.pdf",
        "sharpness-letter.pdf",
        "sharpness-a3.pdf",
        "grey-steps-a4.pdf",
        "outdoor-board-a4.pdf",
        "sharpness-a4-v2.pdf",
        "outdoor-board-a4-v2.pdf",
    }


def test_papers_hold_the_whole_drawing() -> None:
    for paper in chart.PAPERS.values():
        assert chart.SHEET[0] * paper.size <= paper.width + 0.1
        assert chart.SHEET[1] * paper.size <= paper.height + 0.1


def test_sheet_can_be_found(tmp_path: Path) -> None:
    page = Image.fromarray(chart.sheet(4))
    wall = Image.new("L", (2400, 1800), 230)
    wall.paste(page, ((2400 - page.width) // 2, (1800 - page.height) // 2))
    wall.convert("RGB").save(tmp_path / "wall.png")
    _, scale = middle_of(faults.planes(finished(tmp_path / "wall.png"))[1])
    assert abs(scale - 2) < 0.2
