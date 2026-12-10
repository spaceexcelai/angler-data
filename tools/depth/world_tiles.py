"""World coastal depth packs from the GEBCO_2026 grid (public domain), same look as the bundled Gulf layer.

One file per 5 x 5 degree tile that has a shelf (sea shallower than 100 m), so the app downloads
only where the angler fishes and keeps it for use at sea:

  gzip( uint32 LE json length | json | uint8 depth grid )
  json = {"idx": DepthIndex, "bands": FeatureCollection, "contours": FeatureCollection}
  grid = depth in whole metres (0 = land or drying, capped at 255) every 30 arc-seconds,
         rows south -> north, as the app's DepthGrid reads it.

Bands and lines are clipped to today's OSM coastline (reclaimed land and new islands get no colour).

  python world_tiles.py <gebco.tif|vrt> <land_polygons.shp> <outdir> <part> <parts>
"""
import gzip, json, struct, sys, time
from pathlib import Path

import numpy as np
import pyogrio
import pyogrio.raw
import shapely
import rasterio
import rasterio.features
from rasterio.windows import Window
from affine import Affine
from scipy import ndimage
from shapely.geometry import box, mapping, shape, LineString, MultiLineString
from shapely.ops import unary_union
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

TILE = 5                     # degrees
D = 1 / 240                  # GEBCO cell, 15 arc-seconds
N = TILE * 240               # cells per tile side
M = 8                        # margin cells read around a tile, so the blur has no edge
UP = 2
BANDS = [0, 2, 5, 10, 20, 30, 50, 80, 10000]
LINES = [5, 10, 20, 30, 50]
LAT_MIN, LAT_MAX = -60, 75   # no fishing packs for the ice seas
SOURCE = "GEBCO Compilation Group (2026) GEBCO 2026 Grid (doi: 10.5285/4f68d5c7-45eb-f999-e063-7086abc036fa)"


def key(lat0, lon0):
    return f"{lat0}_{lon0}"


def candidates(src):
    """Tiles with any sea between 0 and 100 m deep, read one 5-degree row of the grid at a time."""
    out = []
    for lat0 in range(LAT_MIN, LAT_MAX, TILE):
        c0, r0 = ~src.transform * (-180, lat0 + TILE)
        strip = src.read(1, window=Window(int(round(c0)), int(round(r0)), 360 * 240, N), boundless=True, fill_value=-5000)
        shelf = (strip > -100) & (strip < 0)
        for lon0 in range(-180, 180, TILE):
            c = (lon0 + 180) * 240
            if shelf[:, c:c + N].any():
                out.append((lat0, lon0))
    return out


def rnd(g):
    def r(c):
        if isinstance(c[0], (int, float)):
            return [round(c[0], 4), round(c[1], 4)]
        return [r(x) for x in c]
    if g["type"] == "GeometryCollection":
        return {"type": g["type"], "geometries": [rnd(x) for x in g["geometries"]]}
    return {"type": g["type"], "coordinates": r(g["coordinates"])}


def polys_only(g):
    """Keep the polygon parts of a clip result (intersections can leave lines or points)."""
    if g.is_empty:
        return g
    if g.geom_type in ("Polygon", "MultiPolygon"):
        return g
    if g.geom_type == "GeometryCollection":
        return unary_union([p for p in g.geoms if p.geom_type in ("Polygon", "MultiPolygon")])
    return g.__class__()


def lines_only(g):
    if g.is_empty:
        return g
    if g.geom_type in ("LineString", "MultiLineString"):
        return g
    if g.geom_type == "GeometryCollection":
        parts = []
        for p in g.geoms:
            if p.geom_type == "LineString":
                parts.append(p)
            elif p.geom_type == "MultiLineString":
                parts.extend(p.geoms)
        return MultiLineString(parts) if parts else MultiLineString()
    return MultiLineString()


def build(src, land_path, lat0, lon0):
    west, north = lon0 - M * D, lat0 + TILE + M * D
    col0, row0 = ~src.transform * (west, north)
    win = Window(int(round(col0)), int(round(row0)), N + 2 * M, N + 2 * M)
    z = src.read(1, window=win, boundless=True, fill_value=-5000).astype(np.float32)
    tile_box = box(lon0, lat0, lon0 + TILE, lat0 + TILE)
    _, _, wkb, _ = pyogrio.raw.read(land_path, bbox=(west, lat0 - M * D, lon0 + TILE + M * D, north), columns=[])
    geoms = [g.buffer(0) for g in shapely.from_wkb(wkb)] if wkb is not None and len(wkb) else []
    land = unary_union(geoms) if geoms else None

    # Smooth outlines: double the resolution, then a gentle blur (as the Gulf layer).
    zs = ndimage.gaussian_filter(ndimage.zoom(z, UP, order=1), sigma=1.4)
    d2 = D / UP
    tr = Affine(d2, 0, west, 0, -d2, north)
    sm = np.where(zs < 0, np.maximum(-zs, 0.1), 0)
    cls = np.full(sm.shape, -1, dtype=np.int16)
    for i in range(len(BANDS) - 1):
        cls[(sm > 0) & (sm >= BANDS[i]) & (sm < BANDS[i + 1])] = i
    near_sea = ndimage.binary_dilation(zs < 0, iterations=3 * UP)
    cls[(sm <= 0) & (zs >= 0) & (zs <= 3) & near_sea] = 99
    if land is not None:
        lm = rasterio.features.rasterize([(land, 1)], out_shape=cls.shape, transform=tr, fill=0, dtype="uint8").astype(bool)
        cls[(cls == -1) & ~lm & ndimage.binary_dilation(cls >= 0, iterations=4)] = 0
        cls[lm] = -1

    def clip(u, tol):
        if land is not None:
            u = u.difference(land)
        u = polys_only(u.intersection(tile_box))
        return u.simplify(tol, preserve_topology=True) if not u.is_empty else u

    feats = []
    dry = [shape(g) for g, v in rasterio.features.shapes(cls, mask=(cls == 99), transform=tr) if v == 99]
    if dry:
        u = clip(unary_union(dry), 0.0012)
        if not u.is_empty:
            feats.append({"type": "Feature", "properties": {"b": -1, "from": -3, "to": 0}, "geometry": rnd(mapping(u))})
    for i in range(len(BANDS) - 1):
        polys = [shape(g) for g, v in rasterio.features.shapes(cls, mask=(cls == i), transform=tr) if v == i]
        if not polys:
            continue
        u = clip(unary_union(polys), 0.0015)
        if u.is_empty:
            continue
        feats.append({"type": "Feature", "properties": {"b": i, "from": BANDS[i], "to": BANDS[i + 1]}, "geometry": rnd(mapping(u))})

    # Depth lines, on rows south -> north for matplotlib.
    xs = west + (np.arange(sm.shape[1]) + 0.5) * d2
    ys = north - (np.arange(sm.shape[0]) + 0.5) * d2
    lines = []
    if (sm > 0).any() and (sm < 50).any():
        cs = plt.contour(xs, ys[::-1], sm[::-1], levels=LINES)
        for lev, segs in zip(cs.levels, cs.allsegs):
            parts = [LineString(s) for s in segs if len(s) > 16]
            if not parts:
                continue
            m = MultiLineString(parts)
            if land is not None:
                m = m.difference(land)
            m = lines_only(m.intersection(tile_box))
            if m.is_empty:
                continue
            m = m.simplify(0.0015)
            lines.append({"type": "Feature", "properties": {"d": int(lev), "label": f"{int(lev)} m"}, "geometry": rnd(mapping(m))})
        plt.close("all")

    # 30 arc-second lookup grid for "depth here", rows south -> north.
    zt = z[M:M + N, M:M + N]
    depth = np.where(zt < 0, -zt, 0.0)
    if land is not None:
        ttr = Affine(D, 0, lon0, 0, -D, lat0 + TILE)
        lmt = rasterio.features.rasterize([(land, 1)], out_shape=zt.shape, transform=ttr, fill=0, dtype="uint8").astype(bool)
        depth[lmt] = 0
    g = np.clip(np.round(depth[::-1][::2, ::2]), 0, 255).astype(np.uint8)
    idx = {"s": lat0 + D / 2, "w": lon0 + D / 2, "dlat": 2 * D, "dlon": 2 * D, "rows": int(g.shape[0]), "cols": int(g.shape[1]),
           "box": [lon0, lat0, lon0 + TILE, lat0 + TILE], "source": SOURCE}
    js = json.dumps({"idx": idx, "bands": {"type": "FeatureCollection", "features": feats},
                     "contours": {"type": "FeatureCollection", "features": lines}}, separators=(",", ":")).encode()
    return gzip.compress(struct.pack("<I", len(js)) + js + g.tobytes(), 9), len(feats)


def main():
    tif, land_path, outdir, part, parts = sys.argv[1], sys.argv[2], Path(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5])
    outdir.mkdir(parents=True, exist_ok=True)
    with rasterio.open(tif) as src:
        t = time.time()
        cand = candidates(src)
        print(f"{len(cand)} coastal tiles ({time.time() - t:.0f}s)", flush=True)
        mine = cand[part::parts]
        for n, (lat0, lon0) in enumerate(mine):
            k = key(lat0, lon0)
            f = outdir / f"{k}.bin"
            if f.exists():
                continue
            t = time.time()
            try:
                data, nb = build(src, land_path, lat0, lon0)
            except Exception as e:  # one bad tile must not stop the rest
                print(f"FAIL {k}: {e}", flush=True)
                continue
            if nb == 0:
                print(f"{k}: nothing to draw", flush=True)
                continue
            f.write_bytes(data)
            print(f"[{n + 1}/{len(mine)}] {k} {len(data) // 1024} KB {time.time() - t:.1f}s", flush=True)


if __name__ == "__main__":
    main()
