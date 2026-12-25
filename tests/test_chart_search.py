import numpy as np
from hypothesis import given, settings
from hypothesis import strategies as st
from scipy import signal

from realdetail import chart
from realdetail.shapes import Floats


def plainly(image: Floats, radius: float) -> Floats:
    """How much each place looks like the disc, each sum worked out by itself over the whole photo."""
    shape, inside = chart.template(radius)
    alike, total, squares = (
        signal.fftconvolve(values, weights[::-1, ::-1], mode="same")
        for values, weights in ((image, shape), (image, inside), (image**2, inside))
    )
    return alike / np.sqrt(np.maximum(squares - total**2 / inside.sum(), 1e-6) * (shape**2).sum())


@settings(max_examples=25, deadline=None)
@given(
    seed=st.integers(0, 1000),
    height=st.integers(60, 130),
    width=st.integers(60, 130),
    radii=st.lists(st.floats(1, 45), min_size=1, max_size=4),
    whole=st.booleans(),
)
def test_shared_transforms_find_the_same(seed: int, height: int, width: int, radii: list[float], whole: bool) -> None:
    """Also at the borders of the photo, and for discs larger than the largest shared size or the photo."""
    image = np.random.default_rng(seed).uniform(0, 1, (height, width))
    image[: height // 3] = 0.5  # an even area, where small errors count most
    area = (slice(0, height), slice(0, width))
    if not whole:
        area = (slice(height // 4, height * 3 // 4), slice(width // 4, width * 3 // 4))
    radii = [*radii, 160.0]
    for radius, found in zip(radii, chart.likenesses(image, radii, area), strict=True):
        np.testing.assert_allclose(found, plainly(image, radius)[area], atol=1e-6)
