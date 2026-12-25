import numpy as np
import pytest

from realdetail import chart, ink


def test_a_black_disc_gets_larger_by_the_spread_of_the_ink() -> None:
    """Also where the sheet is worked out in strips."""
    rows, columns = np.mgrid[0:1000, 0:1000]
    away = np.hypot(rows - ink.STRIP, columns - 500)
    paper = ink.spread(np.where(away < 200, 0, 255).astype(np.uint8))
    radius = np.sqrt((1 - paper / 255).sum() / np.pi)
    assert radius == pytest.approx(200 + ink.SPREAD * chart.FINE, abs=0.1)
    assert (paper[away < 195] == 0).all()
    assert (paper[away > 205] == 255).all()


@pytest.mark.parametrize("light", [0, 255])
def test_paper_without_edges_stays_as_it_is(light: int) -> None:
    plain = np.full((50, 60), light, np.uint8)
    assert (ink.spread(plain) == plain).all()


def test_the_edge_of_a_black_half_moves_into_the_white() -> None:
    page = np.full((40, 40), 255, np.uint8)
    page[:, :20] = 0
    covered = (1 - ink.spread(page) / 255).sum(1)
    assert covered == pytest.approx(np.full(40, 20 + ink.SPREAD * chart.FINE), abs=0.05)
