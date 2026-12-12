"""Painted crossings as wide as on the aerial photo (twinmodel.crossingwidth, layout77): a crossing built at the
profile's 4 m over a 10 m band of paint on the photo becomes 10 m (centred on the paint, clipped to the road), one
on a photo without a band keeps its width, and a second crossing on the same band is dropped."""
import numpy as np
from shapely.geometry import box

from twinmodel import crossingwidth
from twinmodel.ingest.imagery import OrthoImage
from twinmodel.model import Surface, TwinModel

RES = 0.25


def photo(paint_x=None, half=40.0):
    """Asphalt (grey 90) with a vertical band of paint (grey 210) between paint_x[0] and paint_x[1] over a road
    running along x (y in [-8, 8]); pavement (grey 150) outside it."""
    n = int(2 * half / RES)
    xs = -half + RES / 2 + RES * np.arange(n)
    X, Y = np.meshgrid(xs, xs)
    a = np.full((n, n), 150, np.uint8)
    a[np.abs(Y) <= 8] = 90
    if paint_x:
        a[(np.abs(Y) <= 8) & (X >= paint_x[0]) & (X <= paint_x[1])] = 210
    return OrthoImage(np.repeat(a[:, :, None], 3, axis=2), x0=xs[0], y0=xs[0], dx=RES, dy=RES)


def model(*crossings):
    m = TwinModel(name="t", origin_lat=0, origin_lon=0, bbox_wgs84=(0, 0, 0, 0))
    m.surfaces.append(Surface("road", "drivable", box(-40, -8, 40, 8)))
    for i, g in enumerate(crossings):
        m.surfaces.append(Surface(f"crossing_{i}", "crossing", g, tags={"walk_dir": [0.0, 1.0]}))
    return m


def width_along_x(g):
    x0, _, x1, _ = g.bounds
    return x1 - x0


def test_band_measured_and_recentred():
    m = model(box(-1, -8, 3, 8))                    # 4 m wide, centred at x = 1
    st = crossingwidth.apply(m, photo((-4.0, 6.0)))  # the paint: 10 m, centred at x = 1
    (c,) = [s for s in m.surfaces if s.kind == "crossing"]
    assert st["measured"] == 1
    assert abs(width_along_x(c.geometry) - 10.0) <= 0.5
    assert abs(c.geometry.centroid.x - 1.0) <= 0.3
    assert c.geometry.bounds[1] >= -8.06 and c.geometry.bounds[3] <= 8.06     # still kerb to kerb, on the road
    assert c.tags["width_source"] == "ortho" and abs(c.tags["width_m"] - 10.0) <= 0.5
    # an overlay on the road mesh for the export (export.ue: road_cover = road buffered 2 cm contains it)
    assert box(-40, -8, 40, 8).buffer(0.02).contains(c.geometry)


def test_shifted_band_moves_the_crossing():
    m = model(box(-2, -8, 2, 8))
    crossingwidth.apply(m, photo((0.5, 7.5)))        # 7 m of paint centred at x = 4, within reach
    (c,) = [s for s in m.surfaces if s.kind == "crossing"]
    assert abs(width_along_x(c.geometry) - 7.0) <= 0.5
    assert abs(c.geometry.centroid.x - 4.0) <= 0.4


def test_no_paint_keeps_the_profile_width():
    m = model(box(-2, -8, 2, 8))
    st = crossingwidth.apply(m, photo(None))
    (c,) = [s for s in m.surfaces if s.kind == "crossing"]
    assert st["measured"] == 0 and abs(width_along_x(c.geometry) - 4.0) < 1e-6
    assert "width_source" not in c.tags


def test_duplicate_on_one_band_dropped():
    m = model(box(-2, -8, 2, 8), box(-1, -8, 1, 8))
    st = crossingwidth.apply(m, photo((-5.0, 5.0)))
    assert st["dropped_duplicates"] == 1
    assert len([s for s in m.surfaces if s.kind == "crossing"]) == 1


def test_no_photo_changes_nothing():
    m = model(box(-2, -8, 2, 8))
    assert crossingwidth.apply(m, None)["measured"] == 0
