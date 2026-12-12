"""Painted crossings as wide as on the aerial photo.

Before (2026-12-12, Pavlo on the Shibuya twin: "one other diagonal zebra is missing"): every crossing of a twin was
the street profile's default width (``crossing.width``, 4 m in Japan) unless OSM tagged ``crossing:width``/``width``,
which it almost never does. At the Shibuya scramble the real bands are about 6-7 m (west, east, south), 10 m (north)
and 10 m (the one diagonal), so the twin's diagonal read as a thin strip lost in the junction, and the side crossings
looked like those of a side street.

Now ``apply`` measures each crossing on the build's own orthophoto (the twin's cached ``data/ortho_*.tif``, the photo
the ground is textured with), in the crossing's frame: for offsets u along the road (perpendicular to the walking
direction) it takes the brightness of the line the pedestrian walks (the 60th percentile along it: paint is the
brightest thing on asphalt, and a zebra's bars blur to light grey at 0.25-0.5 m per pixel), and the band is where
that profile stays above halfway between the asphalt and the paint plateau, around the crossing's own position. A
measurement counts only with a clear plateau (CONTRAST_MIN grey levels over the asphalt, both edges inside the
window, width within [MIN_W, MAX_W]); otherwise the crossing keeps its width. The new band runs over the crossing's
own length (kerb to kerb, as built) and is clipped to the road surface, so it never paints a pavement or an island;
a crossing cut out of the road surface keeps covering its own hole.
Crossings left covered by another one (two OSM nodes on one band, the same way mapped twice) are dropped.

Tags on a measured crossing: ``width_m``, ``width_source = "ortho"``, ``width_shift_m`` (its centre moved this far
along the road), ``width_ortho`` (the photo's provider). The export's report carries the counts
(``crossing_widths``). It is generic: any twin with an aerial photo, at export time (``twinmodel bake-export``), so a
re-export of an existing twin gets it too; the OpenDRIVE is not touched.
"""
from __future__ import annotations

import logging
from typing import Optional

import numpy as np
import shapely
from shapely.geometry import Polygon
from shapely.ops import unary_union

log = logging.getLogger(__name__)

STEP_U = 0.25          # m between profile samples along the road
STEP_T = 0.125         # m between samples along the walking line
REACH = 12.0           # m each side of the crossing's centre searched along the road
SEARCH = 3.0           # m: the paint plateau must start within this of the crossing's centre
MIN_W, MAX_W = 2.5, 20.0
CONTRAST_MIN = 15.0    # grey levels between the asphalt and the paint plateau
COVERED = 0.85         # a crossing this much inside the ones kept is a duplicate


def _sampler(ortho):
    lum = ortho.array.astype(np.float32).mean(axis=2)

    def sample(x, y):
        r, c = ortho.xy_to_rc(x, y)
        r = np.round(r).astype(int)
        c = np.round(c).astype(int)
        ok = (r >= 0) & (r < lum.shape[0]) & (c >= 0) & (c < lum.shape[1])
        out = np.full(np.shape(x), np.nan, dtype=np.float32)
        out[ok] = lum[r[ok], c[ok]]
        return out
    return sample


def profile(sample, centre, walk, t0, t1, reach=REACH):
    """(us, brightness per u): the 60th percentile brightness of the walking line t0..t1 (along ``walk``) at each
    offset u along the road from ``centre``."""
    w = np.asarray(walk, float)
    w = w / np.linalg.norm(w)
    r = np.array([-w[1], w[0]])
    us = np.arange(-reach, reach + 1e-9, STEP_U)
    ts = np.arange(t0, t1, STEP_T)
    out = np.full(len(us), np.nan)
    for i, u in enumerate(us):
        p = centre + np.outer(ts, w) + u * r
        v = sample(p[:, 0], p[:, 1])
        v = v[~np.isnan(v)]
        if len(v) >= max(4, len(ts) // 2):
            out[i] = np.percentile(v, 60)
    return us, out


def band(us, prof, search=SEARCH):
    """(width, centre offset, contrast) of the bright band around u = 0 in a profile, or None."""
    if np.isnan(prof).mean() > 0.2:
        return None
    p = np.where(np.isnan(prof), np.nanmedian(prof), prof)
    near = np.abs(us) <= search
    j = int(np.flatnonzero(near)[np.argmax(p[near])])
    base = float(np.percentile(p, 20))
    lo = hi = j
    peak = p[j]
    # the plateau: the median of the run above 80% of the way from the asphalt to the peak
    thr_hi = base + 0.8 * (peak - base)
    while lo > 0 and p[lo - 1] > thr_hi:
        lo -= 1
    while hi < len(p) - 1 and p[hi + 1] > thr_hi:
        hi += 1
    plateau = float(np.median(p[lo:hi + 1]))
    if plateau - base < CONTRAST_MIN:
        return None
    thr = base + 0.5 * (plateau - base)
    lo = hi = j
    while lo > 0 and p[lo - 1] > thr:
        lo -= 1
    while hi < len(p) - 1 and p[hi + 1] > thr:
        hi += 1
    if lo == 0 or hi == len(p) - 1:          # runs out of the window: not a band
        return None
    width = float(us[hi] - us[lo] + STEP_U)
    if not (MIN_W <= width <= MAX_W):
        return None
    return width, float((us[hi] + us[lo]) / 2), plateau - base


def _walk_dir(model, s):
    from .export.ue import crossing_walk_dir
    g = s.geometry
    poly = g if g.geom_type == "Polygon" else max(getattr(g, "geoms", [g]), key=lambda q: q.area)
    w = crossing_walk_dir(model, s, poly)
    if w is None:
        return None
    w = np.asarray(w, float)
    n = float(np.linalg.norm(w))
    return w / n if n > 1e-9 else None


def apply(model, ortho, provider: Optional[str] = None) -> dict:
    """Re-cut every crossing surface of ``model`` to its width on ``ortho`` (an ``ingest.imagery.OrthoImage`` in the
    model's frame); drop crossings covered by others. Returns counts for the report."""
    stats = {"crossings": 0, "measured": 0, "kept": 0, "dropped_duplicates": 0, "widths_m": []}
    xs = [s for s in model.surfaces if s.kind == "crossing" and not s.geometry.is_empty]
    if ortho is None or not xs:
        return stats
    sample = _sampler(ortho)
    road = unary_union([s.geometry for s in model.surfaces if s.kind in ("drivable", "parking")])
    cover = road.buffer(0.02) if not road.is_empty else None      # the export's road_cover (export.ue)
    road = road.buffer(-0.01) if not road.is_empty else road     # inside the export's road_cover: an overlay
    stats["crossings"] = len(xs)
    for s in xs:
        w = _walk_dir(model, s)
        if w is None:
            stats["kept"] += 1
            continue
        r = np.array([-w[1], w[0]])
        g = s.geometry
        c = np.asarray(g.centroid.coords[0])
        pts = np.asarray(shapely.get_coordinates(g))
        a = (pts - c) @ w
        b = (pts - c) @ r
        t0, t1 = float(a.min()), float(a.max())
        if t1 - t0 < 1.0:
            stats["kept"] += 1
            continue
        us, prof = profile(sample, c, w, t0 + 0.3, t1 - 0.3)
        got = band(us, prof)
        if got is None:
            stats["kept"] += 1
            continue
        width, shift, contrast = got
        if abs(width - float(b.max() - b.min())) < 0.5 and abs(shift) < 0.5:
            stats["kept"] += 1
            continue
        m = c + shift * r
        hw = width / 2
        rect = Polygon([m + t0 * w - hw * r, m + t1 * w - hw * r, m + t1 * w + hw * r, m + t0 * w + hw * r])
        new = rect.intersection(road) if not road.is_empty else rect
        if new.is_empty or new.area < 0.5 * min(rect.area, g.area):
            stats["kept"] += 1
            continue
        if cover is not None and not cover.contains(g):
            # a crossing cut out of the road surface (export: "as road") keeps filling its own hole
            new = unary_union([new, g])
        if new.geom_type == "GeometryCollection":
            new = unary_union([q for q in new.geoms if q.geom_type in ("Polygon", "MultiPolygon")])
        s.geometry = new
        s.tags = dict(getattr(s, "tags", None) or {})
        s.tags.update(width_m=round(width, 2), width_source="ortho", width_shift_m=round(shift, 2),
                      width_contrast=round(contrast, 1))
        if provider:
            s.tags["width_ortho"] = provider
        stats["measured"] += 1
        stats["widths_m"].append(round(width, 2))
    # duplicates: the biggest crossings first; one mostly inside those kept goes
    kept, drop = [], set()
    for s in sorted(xs, key=lambda q: -q.geometry.area):
        if kept:
            cover = unary_union([k.geometry for k in kept])
            if s.geometry.intersection(cover).area >= COVERED * s.geometry.area:
                drop.add(id(s))
                continue
        kept.append(s)
    if drop:
        model.surfaces[:] = [s for s in model.surfaces if id(s) not in drop]
    stats["dropped_duplicates"] = len(drop)
    log.info("crossing widths from the ortho: %d of %d measured (%s m), %d duplicates dropped",
             stats["measured"], stats["crossings"], ", ".join(f"{v:g}" for v in sorted(stats["widths_m"])),
             len(drop))
    return stats


def apply_from_build(model, build_dir, bbox_wgs84=None) -> dict:
    """``apply`` with the build's cached aerial photo (``export.realbuildings.find_ortho``); no photo: nothing."""
    from pathlib import Path
    from .export.realbuildings import find_ortho, ortho_provider
    from .ingest.imagery import OrthoImage
    bbox = bbox_wgs84 or getattr(model, "bbox_wgs84", None)
    if not bbox:
        return {"status": "no bbox"}
    path = find_ortho(Path(build_dir), tuple(bbox))
    if path is None:
        return {"status": "no ortho"}
    img = OrthoImage.from_geotiff(path)
    st = apply(model, img, provider=ortho_provider(path) or img.source or None)
    st["ortho"] = path.name
    return st
