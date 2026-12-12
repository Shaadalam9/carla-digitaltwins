"""The carriageway as wide as an official street-surface map draws it (lanegraph._street_area_carriageway): outside
the street canyons, where the map's carriageway (NL: BGT rijbaan + parkeervlak) is wider than the twin's lanes, the
extra width is parking bays along the kerbs. Before, TUeCampus De Zaale east of Atlas (a 10 m brick rijbaan with cars
along both kerbs) had 7 m of lanes and the bays were raised grey pavement (surface77, round 77). Synthetic OSM and
areas, no network; an open street (no buildings: no canyon), centre line y = 0.
"""
from __future__ import annotations

from shapely.geometry import box

from twinmodel import profiles
from twinmodel.ingest.osm import parse_osm
from twinmodel.lanegraph import build_lanegraph

from tests.test_canyon_cycle_tracks import BBOX, _frame, _wgs

ZAALE = {"highway": "unclassified", "maxspeed": "30", "surface": "paving_stones", "sidewalk": "both"}


def _osm(tags: dict):
    elements, ids = [], {}

    def node(x, y):
        if (x, y) not in ids:
            lat, lon = _wgs(x, y)
            ids[(x, y)] = len(ids) + 1
            elements.append({"type": "node", "id": ids[(x, y)], "lat": lat, "lon": lon})
        return ids[(x, y)]

    elements.append({"type": "way", "id": 100, "nodes": [node(x, 0.0) for x in (-120.0, -40.0, 40.0, 120.0)],
                     "tags": {"name": "Teststraat", **tags}})
    return parse_osm({"elements": elements})


def _road(tags=None, areas=None):
    with profiles.use("nl_urban"):
        m = build_lanegraph(_osm(tags or ZAALE), _frame, BBOX, name="cw", street_areas=areas)
    r = max((r for r in m.roads if r.junction_id is None), key=lambda r: r.length)
    return r, m.metadata["lanegraph"]


def _band(y0, y1, kind, dy=0.0):
    return (box(-125.0, y0 + dy, 125.0, y1 + dy), kind)


def _bgt(half, dy=0.0, bays=None):
    """The rijbaan |y| < half (with parkeervlak bands of `bays` m along both kerbs inside it), pavement 2 m beyond."""
    out = [_band(-half, half, "carriageway", dy)] if not bays else [
        _band(-half + bays, half - bays, "carriageway", dy),
        _band(half - bays, half, "parking", dy), _band(-half, -half + bays, "parking", dy)]
    return out + [_band(half, half + 2.0, "pedestrian", dy), _band(-half - 2.0, -half, "pedestrian", dy)]


def _types(r):
    return [(l.type, round(l.width, 2)) for l in sorted(r.lanes, key=lambda l: -l.id)]


def test_no_map_or_a_map_as_wide_as_the_lanes_changes_nothing():
    plain, _ = _road()
    for areas in (None, [], _bgt(plain.width_left() + 0.2)):
        r, _ = _road(areas=areas)
        assert _types(r) == _types(plain) and "carriageway_source" not in r.tags


def test_a_wider_rijbaan_gets_bays_along_both_kerbs():
    plain, _ = _road()
    assert not [l for l in plain.lanes if l.type == "parking"]
    r, st = _road(areas=_bgt(5.0))                     # De Zaale: a 10 m rijbaan, 7 m of lanes in the twin
    park = [l for l in r.lanes if l.type == "parking"]
    drive = [l for l in r.lanes if l.type == "driving"]
    assert len(park) == 2 and {l.id > 0 for l in park} == {True, False}
    assert all(abs(l.width - 2.0) < 0.05 and l.tags["parking_source"] == "street_area" for l in park)
    assert all(2.99 <= l.width <= 3.1 for l in drive)                         # narrowed to make room
    carr = sum(l.width for l in r.lanes if l.type in ("driving", "parking"))
    assert abs(carr - 10.0) < 0.15 and r.tags["street_area_bays"] == "both"
    # the bays lie between the traffic and the pavement, which keeps its width
    for side in (r.lanes_left(), r.lanes_right()):
        assert [l.type for l in side] == ["driving", "parking", "sidewalk"]
    assert st["street_area_bay_sides"] == 2 and st["street_area_bay_roads"] == 1


def test_the_carriageway_moves_onto_the_map():
    r, _ = _road(areas=_bgt(5.0, dy=1.5))              # the BGT 1.5 m left of the OSM line
    y = [c[1] for c in r.reference_line.coords]
    centre = sum(y) / len(y) + (r.width_left(("driving", "parking")) - r.width_right(("driving", "parking"))) / 2
    assert abs(centre - 1.5) < 0.2


def test_drawn_parkeervlak_gives_bays_on_a_faster_road():
    tags = dict(ZAALE, highway="tertiary", maxspeed="50")
    r, _ = _road(tags, _bgt(5.0))                      # rijbaan only: a 50 km/h road's extra is not parking
    assert not [l for l in r.lanes if l.type == "parking"]
    r, _ = _road(tags, _bgt(5.0, bays=2.0))            # the bays drawn as parkeervlak
    assert len([l for l in r.lanes if l.type == "parking"]) == 2


def test_cycle_lanes_one_ways_and_no_parking_tags_keep_their_lanes():
    for tags in (dict(ZAALE, **{"cycleway:both": "shared_lane"}),     # the extra is the advisory cycle lane
                 dict(ZAALE, oneway="yes"),                             # a divided road's half with a buffer
                 dict(ZAALE, **{"parking:both": "no"})):
        r, _ = _road(tags, _bgt(5.0))
        assert not [l for l in r.lanes if l.type == "parking"], tags


def test_room_for_one_bay_goes_where_the_map_draws_it():
    areas = [_band(-3.5, 5.5, "carriageway"), _band(-5.5, -3.5, "parking"),
             _band(5.5, 7.5, "pedestrian"), _band(-7.5, -5.5, "pedestrian")]
    r, _ = _road(dict(ZAALE, maxspeed="50"), areas)    # 11 m: one parkeervlak row on the right, 2 m of wide rijbaan
    park = [l for l in r.lanes if l.type == "parking"]
    assert len(park) == 1 and park[0].id < 0 and r.tags["street_area_bays"] == "right"


def test_a_spread_of_widths_is_not_a_street():
    areas = [(box(-125.0, -3.5, 0.0, 3.5), "carriageway"), (box(0.0, -9.0, 125.0, 9.0), "carriageway")]
    r, _ = _road(areas=areas)                          # half lanes, half a square: no single width
    assert not [l for l in r.lanes if l.type == "parking"]
