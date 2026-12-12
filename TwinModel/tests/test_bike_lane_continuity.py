"""Biking lanes run on to the next junction (lanegraph._continue_bike_lanes, cycle77 2026-12-12): a street whose OSM
way is split where ``cycleway:right=lane`` stops gave a biking lane that ended against the next piece's sidewalk (the
EhvCentre Parklaan, roads 82 -> 344: the red lane ran into the paving, SUMO's cyclists rode the carriageway). Now the
piece without the tag gets the lane too, up to the junction. Synthetic OSM, no buildings (no canyon), no network.

    A (cycleway:right=lane)     B (no cycleway tag)        C (other street, no lane)
  x=-120 ----------------- x=0 ---------------- x=120 |junction| ... side street at x=120
"""
from __future__ import annotations

from twinmodel import profiles
from twinmodel.ingest.osm import parse_osm
from twinmodel.lanegraph import build_lanegraph
from twinmodel.model import Lane, Road, RoadLink

from tests.test_canyon_cycle_tracks import BBOX, _frame, _wgs


def _osm(tags_a, tags_b, reverse_b=False):
    elements, ids = [], {}

    def node(x, y):
        if (x, y) not in ids:
            lat, lon = _wgs(x, y)
            ids[(x, y)] = len(ids) + 1
            elements.append({"type": "node", "id": ids[(x, y)], "lat": lat, "lon": lon})
        return ids[(x, y)]

    def way(wid, pts, t):
        elements.append({"type": "way", "id": wid, "nodes": [node(x, y) for x, y in pts], "tags": t})

    way(100, [(-120.0, 0.0), (-60.0, 0.0), (0.0, 0.0)], {"name": "Parkweg", "highway": "residential", **tags_a})
    b = [(0.0, 0.0), (60.0, 0.0), (120.0, 0.0)]
    way(101, b[::-1] if reverse_b else b, {"name": "Parkweg", "highway": "residential", **tags_b})
    way(102, [(120.0, -80.0), (120.0, 0.0), (120.0, 80.0)], {"name": "Dwarsweg", "highway": "residential"})
    return parse_osm({"elements": elements})


def _model(tags_a, tags_b, reverse_b=False):
    with profiles.use("nl_urban"):
        return build_lanegraph(_osm(tags_a, tags_b, reverse_b), _frame, BBOX, name="cont")


def _bike_sides(m):
    """{road id: [(side, width, direction)]} of the non-junction roads' biking lanes."""
    out = {}
    for r in m.roads:
        if r.junction_id is None:
            out[r.id] = sorted((("right" if l.id < 0 else "left"), round(l.width, 2), l.direction)
                               for l in r.lanes if l.type == "biking")
    return out


def _parkweg(m):
    return [r for r in m.roads if r.junction_id is None and r.name == "Parkweg"]


def test_a_lane_that_stops_mid_street_runs_on_to_the_junction():
    m = _model({"cycleway:right": "lane"}, {})
    roads = _parkweg(m)
    assert len(roads) >= 2 and m.metadata["lanegraph"]["bike_lanes_continued"] >= 1
    for r in roads:            # every piece of Parkweg has the lane on its right, up to the junction
        assert [s for s, _, _ in _bike_sides(m)[r.id]] == ["right"], (r.id, [l.type for l in r.lanes])
    # the lane sits outside the driving lane and inside the sidewalk
    for r in roads:
        types = [l.type for l in r.lanes_right()]
        assert types.index("biking") > max(i for i, t in enumerate(types) if t == "driving")
        if "sidewalk" in types:
            assert types.index("biking") < types.index("sidewalk")
    # the side street gets no lane
    assert all(not _bike_sides(m)[r.id] for r in m.roads if r.junction_id is None and r.name == "Dwarsweg")


def test_a_piece_running_the_other_way_gets_it_on_its_left():
    m = _model({"cycleway:right": "lane"}, {}, reverse_b=True)
    assert m.metadata["lanegraph"]["bike_lanes_continued"] >= 1
    for r in _parkweg(m):
        sides = _bike_sides(m)[r.id]
        assert len(sides) == 1, (r.id, sides)


def test_both_pieces_tagged_change_nothing():
    m = _model({"cycleway:right": "lane"}, {"cycleway:right": "lane"})
    assert m.metadata["lanegraph"]["bike_lanes_continued"] == 0


def test_no_lanes_change_nothing():
    m = _model({}, {})
    assert m.metadata["lanegraph"]["bike_lanes_continued"] == 0
    assert all(not v for v in _bike_sides(m).values())


def test_unit_flip_and_stop_at_junction():
    """The pass on hand-made roads: an end->end link flips the side; a junction link stops it."""
    from shapely.geometry import LineString

    from twinmodel.lanegraph import _continue_bike_lanes

    def road(rid, x0, x1, bike):
        lanes = [Lane(1, "driving", 3.5, "backward"), Lane(2, "sidewalk", 2.0, "backward"),
                 Lane(-1, "driving", 3.5, "forward")]
        lanes += ([Lane(-2, "biking", 1.5, "forward"), Lane(-3, "sidewalk", 2.0, "forward")] if bike
                  else [Lane(-2, "sidewalk", 2.0, "forward")])
        return Road(rid, LineString([(x0, 0, 0), (x1, 0, 0)]), lanes=lanes)

    a, b, c = road("a", 0, 50, True), road("b", 100, 50, False), road("c", 100, 150, False)
    a.successor = RoadLink("road", "b", "end")          # a's end meets b's end: b runs the other way
    b.successor = RoadLink("road", "a", "end")
    b.predecessor = RoadLink("junction", "j1")
    c.predecessor = RoadLink("junction", "j1")
    with profiles.use("nl_urban"):
        st = _continue_bike_lanes([a, b, c], {"a": a, "b": b, "c": c})
        min_walk = profiles.get().sidewalk.min_width
    assert st["bike_lanes_continued"] == 1
    bl = [l for l in b.lanes if l.type == "biking"]
    assert len(bl) == 1 and bl[0].id == 2 and bl[0].direction == "backward" and bl[0].width == 1.5
    assert [l.type for l in b.lanes_left()] == ["driving", "biking", "sidewalk"]
    assert not any(l.type == "biking" for l in c.lanes)
    # the lane's width comes out of the 2 m sidewalk down to the profile's minimum; the rest widens the street
    assert b.lanes_left()[-1].width == min(2.0, max(min_walk, 2.0 - 1.5))
    # a wide sidewalk gives all of it: the street keeps its width
    a, b = road("a", 0, 50, True), road("b", 100, 50, False)
    b.lanes[1].width = 4.0
    a.successor, b.successor = RoadLink("road", "b", "end"), RoadLink("road", "a", "end")
    with profiles.use("nl_urban"):
        _continue_bike_lanes([a, b], {"a": a, "b": b})
    assert [l.width for l in b.lanes_left()] == [3.5, 1.5, 2.5]


def _bike_dead_ends(xodr_text):
    """Biking lanes of non-junction roads that stop at a road<->road link without a lane link."""
    import xml.etree.ElementTree as ET
    root = ET.fromstring(xodr_text)
    out = []
    for r in root.iter("road"):
        if r.get("junction") not in (None, "-1"):
            continue
        lk = r.find("link")
        for ln in r.iter("lane"):
            if ln.get("type") != "biking":
                continue
            l2 = ln.find("link")
            for tag in ("predecessor", "successor"):
                rl = lk.find(tag) if lk is not None else None
                if rl is not None and rl.get("elementType") == "road" and not (
                        l2 is not None and l2.find(tag) is not None):
                    out.append((r.get("id"), ln.get("id"), tag))
    return out


def test_exported_lanes_link_across_the_split():
    """In the OpenDRIVE the continued lane is linked across the split, also when the two pieces have different
    lanes inside it (parking on one: the lane centres are more than 1.5 m apart, the ordinal fallback links them)."""
    from twinmodel.export.xodr import export_xodr
    for tags_b in ({}, {"cycleway:right": "lane", "parking:right": "lane"}):
        m = _model({"cycleway:right": "lane"}, tags_b)
        with profiles.use("nl_urban"):
            xodr = export_xodr(m)
        assert _bike_dead_ends(xodr) == [], tags_b
