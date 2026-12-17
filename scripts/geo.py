"""Tiny geometry helpers (pure Python, no dependencies) for build-time place matching."""
from __future__ import annotations

import math


def polygons(geom: dict) -> list[list[list[list[float]]]]:
    """Return a list of polygons, each a list of rings [[lng, lat], ...]."""
    if geom["type"] == "Polygon":
        return [geom["coordinates"]]
    if geom["type"] == "MultiPolygon":
        return list(geom["coordinates"])
    return []


def bbox(geom: dict) -> list[float]:
    xs, ys = [], []
    def walk(c):
        if isinstance(c[0], (int, float)):
            xs.append(c[0]); ys.append(c[1])
        else:
            for x in c:
                walk(x)
    walk(geom["coordinates"])
    return [min(xs), min(ys), max(xs), max(ys)]


def _in_ring(x: float, y: float, ring) -> bool:
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def contains(geom: dict, pt, box=None) -> bool:
    x, y = pt
    if box and not (box[0] <= x <= box[2] and box[1] <= y <= box[3]):
        return False
    for poly in polygons(geom):
        if _in_ring(x, y, poly[0]) and not any(_in_ring(x, y, h) for h in poly[1:]):
            return True
    return False


def meters(a, b) -> float:
    lat = math.radians((a[1] + b[1]) / 2)
    dx = (b[0] - a[0]) * 111_320 * math.cos(lat)
    dy = (b[1] - a[1]) * 110_540
    return math.hypot(dx, dy)


def densify(coords, step_m: float = 100):
    out = [coords[0]]
    for a, b in zip(coords, coords[1:]):
        n = max(1, int(meters(a, b) // step_m))
        for k in range(1, n + 1):
            out.append([a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n])
    return out


def samples(geom: dict, step_m: float = 100) -> list[list[float]]:
    """Points along a project's geometry, used to test which places it touches."""
    t, c = geom["type"], geom["coordinates"]
    if t == "Point":
        return [c]
    if t == "MultiPoint":
        return list(c)
    if t == "LineString":
        return densify(c, step_m)
    if t == "MultiLineString":
        return [p for line in c for p in densify(line, step_m)]
    if t in ("Polygon", "MultiPolygon"):
        pts = [p for poly in polygons(geom) for ring in poly[:1] for p in densify(ring, step_m)]
        return pts
    return []
