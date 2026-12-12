import sys
from pathlib import Path

from shapely.geometry import Polygon, box

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import osm_detail  # noqa: E402


def test_an_arcade_without_a_mapped_ground_floor_gets_its_back_wall():
    # a 30 x 20 m block, the south 4 m an arcade under the upper floors; OSM maps no ground-floor part
    fp = box(0, 0, 30, 20)
    arcade = box(0, 0, 30, 4)
    segs = osm_detail.back_wall_segments(arcade, fp, Polygon(), [arcade])
    assert len(segs) == 1 and abs(sum(s.length for s in segs) - 30) < 1.0     # less 0.4 m at each facade
    assert all(abs(c[1] - 4) < 1e-6 for s in segs for c in s.coords)       # along y = 4, not on the facade


def test_a_passage_through_the_building_gets_both_walls():
    fp = box(0, 0, 30, 20)
    passage = box(12, 0, 18, 20)
    segs = osm_detail.back_wall_segments(passage, fp, Polygon(), [passage])
    assert abs(sum(s.length for s in segs) - 40) < 2.0                       # x = 12 and x = 18, 20 m each


def test_a_fully_open_ground_floor_has_no_back_wall():
    fp = box(0, 0, 30, 20)
    segs = osm_detail.back_wall_segments(fp, fp, Polygon(), [fp])
    assert segs == []


# --- footbridges ------------------------------------------------------------------------------------------------

import numpy as np  # noqa: E402

import landmarks  # noqa: E402


class _Canal:
    """Quays at z = 0 either side of a canal 10 m wide along y (|x| < 5: water, no surface); `road`: the share of
    points on a road surface."""

    def __init__(self, road=0.0):
        self.road = road

    def z(self, x, y, default=None):
        return default if abs(x) < 5.0 else 0.0

    def on_carriageway(self, xy):
        return self.road


def _bridge(x0=-7.0, x1=7.0, **tags):
    return {"bridges": [{"id": 7538741, "line": np.array([[x0, 0.0], [x1, 0.0]]),
                         "tags": {"highway": "footway", "bridge": "yes", **tags}}]}


def _meshes():
    return {"steps": landmarks.Mesh(), "rail": landmarks.Mesh()}


def test_a_footbridge_over_a_canal_gets_a_deck_and_railings():
    """DelftCentre's Bagijnhofbrug (2026-12-12): a footway is no OpenDRIVE road, so the level had its two flights of
    steps on the quays and water between them; now a deck spans the canal at the quays' height, with railings."""
    m = _meshes()
    st = osm_detail.footbridges(_bridge(width="3"), _Canal(), m, log=lambda *a: None)
    assert st["bridges"] == 1 and st["deck_m"] == 14.0
    v = m["steps"].arrays()[0]
    assert v[:, 0].min() < -6.9 and v[:, 0].max() > 6.9             # over the whole way, quay to quay
    assert abs(v[:, 2].max() - 0.0) < 1e-6 and abs(v[:, 2].min() + osm_detail.DECK_THICK) < 1e-6
    assert abs(v[:, 1].max() - 1.5) < 1e-6                           # 3 m wide (its width tag)
    r = m["rail"].arrays()[0]
    assert abs(r[:, 2].max() - (osm_detail.RAIL_H + 0.03)) < 0.01 and abs(r[:, 1]).max() < 1.5


def test_a_footbridge_deck_starts_at_the_top_of_its_steps():
    m = _meshes()
    tops = [(np.array([-7.0, 0.0]), 1.12), (np.array([7.2, 0.1]), 0.96)]    # 7 steps up on each quay
    osm_detail.footbridges(_bridge(), _Canal(), m, tops, log=lambda *a: None)
    v = m["steps"].arrays()[0]
    west, east = v[v[:, 0] < -6.5], v[v[:, 0] > 6.5]
    assert abs(west[:, 2].max() - 1.12) < 0.02 and abs(east[:, 2].max() - 0.96) < 0.02


def test_footbridges_on_a_road_or_over_a_street_are_left_alone():
    m = _meshes()
    st = osm_detail.footbridges(_bridge(), _Canal(road=0.9), m, log=lambda *a: None)     # an OpenDRIVE bridge
    assert st["bridges"] == 0 and st["skipped_on_road"] == 1
    st = osm_detail.footbridges(_bridge(x0=6.0, x1=20.0), _Canal(), m, log=lambda *a: None)   # surface all along
    assert st["bridges"] == 0 and st["skipped_ground"] == 1 and m["steps"].arrays() is None


def test_parse_keeps_footbridges():
    data = {"elements": [
        {"type": "way", "id": 1, "tags": {"highway": "footway", "bridge": "yes", "name": "Bagijnhofbrug"},
         "geometry": [{"lat": 52.0, "lon": 4.0}, {"lat": 52.0, "lon": 4.0002}]},
        {"type": "way", "id": 2, "tags": {"highway": "footway"}, "geometry": [{"lat": 52.0, "lon": 4.0},
                                                                             {"lat": 52.0001, "lon": 4.0}]},
        {"type": "way", "id": 3, "tags": {"highway": "residential", "bridge": "yes"},
         "geometry": [{"lat": 52.0, "lon": 4.0}, {"lat": 52.0, "lon": 4.0003}]}]}
    osm = osm_detail.parse(data, lambda lat, lon: (lon * 1e5, lat * 1e5))
    assert [b["id"] for b in osm["bridges"]] == [1]
