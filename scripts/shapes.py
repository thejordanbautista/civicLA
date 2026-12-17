"""Build accurate project shapes from OpenStreetMap, following recipes in data/shapes/*.json.

Nothing is traced by hand. Each recipe says WHICH real feature the project covers (a freeway,
a street, a rail line, a busway, or a site) and WHERE it starts and ends, in the agency's own
words ("SR-91 between Atlantic Ave and Cherry Ave"). This script:

  1. downloads that feature's real geometry from OpenStreetMap (Overpass API),
  2. finds the start and end points where the named cross streets / freeways meet it,
  3. follows the actual road or track network between them (shortest path, one direction of
     travel on divided freeways, so the line never zig-zags between carriageways),
  4. trims the line exactly at the two points, and adds a soft corridor band,
  5. checks the result against the agency's stated length and other sanity limits.

Shapes that fail a check are NOT published; they're listed in data/shapes/report.json.
Output: data/geo/<project-id>.geojson, with the OSM way ids used, for auditing.
Map data © OpenStreetMap contributors (ODbL).

Runs in GitHub Actions (needs internet + shapely).
"""
from __future__ import annotations

import heapq
import hashlib
import json
import os
import math
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from shapely.geometry import LineString, MultiLineString, Point, Polygon, mapping, shape
from shapely.ops import nearest_points, substring, transform, unary_union

ROOT = Path(__file__).resolve().parents[1]
SPECS = ROOT / "data" / "shapes"
GEO = ROOT / "data" / "geo"
# Mirrors returned HTML error pages from GitHub's runners; the main server asks for exponential backoff when busy.
ENDPOINTS = ["https://overpass-api.de/api/interpreter", "https://maps.mail.ru/osm/tools/overpass/api/interpreter"]
CACHE = Path(os.environ.get("OVERPASS_CACHE", ROOT / ".cache" / "overpass"))
BUDGET_S = float(os.environ.get("SHAPES_BUDGET_S", 30 * 60))   # stop starting new projects after this
T0 = time.time()
UA = "coplanla-bot/0.1 (+https://github.com/thejordanbautista/civicLA)"
MILE = 1609.344


# ---------------------------------------------------------------- projection (local meters)
class Proj:
    def __init__(self, lat0: float):
        self.kx = 111_320 * math.cos(math.radians(lat0)); self.ky = 110_540
    def fwd(self, x, y, z=None): return (x * self.kx, y * self.ky)
    def inv(self, x, y, z=None): return (x / self.kx, y / self.ky)


# ---------------------------------------------------------------- Overpass
_cache: dict[str, dict] = {}
def overpass(q: str) -> dict:
    if q in _cache:
        return _cache[q]
    key = CACHE / (hashlib.sha1(q.encode()).hexdigest() + ".json")
    if key.exists():
        _cache[q] = json.loads(key.read_text()); return _cache[q]
    body = urllib.parse.urlencode({"data": f"[out:json][timeout:120];{q}"}).encode()
    last = None
    for attempt in range(7):
        url = ENDPOINTS[0] if attempt % 3 != 2 else ENDPOINTS[1]
        try:
            req = urllib.request.Request(url, data=body, headers={
                "User-Agent": UA, "Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded"})
            t = time.time()
            with urllib.request.urlopen(req, timeout=100) as r:
                raw = r.read()
            try:
                out = json.loads(raw)
            except ValueError:
                raise RuntimeError(f"not JSON ({len(raw)} bytes): {raw[:300]!r}")
            _cache[q] = out
            CACHE.mkdir(parents=True, exist_ok=True); key.write_text(json.dumps(out))
            print(f"    overpass {url.split('/')[2]} {time.time() - t:.1f}s {len(out.get('elements', []))} elements", flush=True)
            time.sleep(1.5)                      # be polite to the public servers
            return out
        except urllib.error.HTTPError as exc:
            last = f"HTTP {exc.code}: {exc.read()[:300]!r}"; print(f"    overpass {url.split('/')[2]} failed: {last}", flush=True)
            time.sleep(min(15 * 2 ** attempt, 240))
        except Exception as exc:                 # noqa: BLE001
            last = exc; print(f"    overpass {url.split('/')[2]} failed: {exc}", flush=True)
            time.sleep(min(15 * 2 ** attempt, 240))
    raise RuntimeError(f"Overpass failed: {last}")


def tagq(f: dict) -> str:
    """Spec filter -> Overpass tag filter. Keys: highway/railway (lists), ref, name (regex)."""
    parts = []
    for k in ("highway", "railway"):
        if f.get(k):
            parts.append(f'["{k}"~"^({"|".join(f[k])})$"]')
    if f.get("ref"):
        parts.append(f'["ref"~"(^|;) ?{f["ref"]}($|;)"]')
    if f.get("name"):
        parts.append(f'["name"~"{f["name"]}",i]')
    if f.get("usage"):
        parts.append(f'["usage"~"^({"|".join(f["usage"])})$"]')
    if f.get("no_service"):
        parts.append('[!"service"]')
    return "".join(parts)


def bbox_of(points, pad_m=2500):
    lats = [p[1] for p in points]; lngs = [p[0] for p in points]
    dlat = pad_m / 110_540; dlng = pad_m / (111_320 * math.cos(math.radians(sum(lats) / len(lats))))
    return (min(lats) - dlat, min(lngs) - dlng, max(lats) + dlat, max(lngs) + dlng)


def ways(f: dict, bbox) -> list[dict]:
    s, w, n, e = bbox
    res = overpass(f"way{tagq(f)}({s},{w},{n},{e});out body geom;")
    return [x for x in res.get("elements", []) if x["type"] == "way" and x.get("geometry")]


# ---------------------------------------------------------------- anchors
def resolve_anchor(a: dict, target_lines_m, P: Proj, county_boundary_m=None):
    """Return the anchor as a point in local meters, plus a note on how it was found."""
    hint = a.get("near")
    if "point" in a:
        return Point(P.fwd(*a["point"])), "given point"
    if a.get("county_line"):
        hits = target_lines_m.intersection(county_boundary_m)
        pts = [g for g in getattr(hits, "geoms", [hits]) if not g.is_empty]
        pts = [p if p.geom_type == "Point" else p.centroid for p in pts]
        if not pts:
            raise ValueError("feature does not reach the county line")
        h = Point(P.fwd(*hint)) if hint else pts[0]
        return min(pts, key=lambda p: p.distance(h)), "county line"
    if "station" in a or "site" in a:
        name = a.get("station") or a.get("site")
        kind = '["railway"~"station|halt"]' if "station" in a else ""
        res = overpass(f'nwr{kind}["name"~"{name}",i](around:{a.get("radius", 3000)},{hint[1]},{hint[0]});out center;')
        els = res.get("elements", [])
        if not els:
            raise ValueError(f"no feature named {name!r} near {hint}")
        h = Point(P.fwd(*hint))
        cands = [Point(P.fwd(e.get("lon", e.get("center", {}).get("lon")), e.get("lat", e.get("center", {}).get("lat")))) for e in els]
        return min(cands, key=lambda p: p.distance(h)), f"{'station' if 'station' in a else 'site'} {name}"
    if "crosses" in a:
        c = a["crosses"]
        r = a.get("radius", 2500)
        res = overpass(f'way{tagq(c)}(around:{r},{hint[1]},{hint[0]});out geom;')
        lines = [LineString([P.fwd(g["lon"], g["lat"]) for g in el["geometry"]]) for el in res.get("elements", []) if len(el.get("geometry", [])) > 1]
        if not lines:
            raise ValueError(f"crossing feature {c} not found near {hint}")
        cross = unary_union(lines)
        h = Point(P.fwd(*hint))
        inter = target_lines_m.intersection(cross)
        pts = [g if g.geom_type == "Point" else g.centroid for g in getattr(inter, "geoms", [inter]) if not g.is_empty]
        if pts:
            best = min(pts, key=lambda p: p.distance(h))
            if best.distance(h) < r * 1.5:
                return best, f"crosses {c.get('name') or c.get('ref')}"
        # no crossing (e.g. a street that ends at the freeway): closest point between the two
        near_target, _ = nearest_points(target_lines_m, cross)
        if near_target.distance(h) > r * 1.5:
            raise ValueError(f"{c} doesn't come near the feature at {hint}")
        return near_target, f"closest point to {c.get('name') or c.get('ref')}"
    raise ValueError(f"unknown anchor {a}")


# ---------------------------------------------------------------- network routing
def build_graph(ws: list[dict], P: Proj, directed: bool):
    nodes, adj = {}, {}
    def add(u, v, w, wid):
        adj.setdefault(u, []).append((v, w, wid))
    for wd in ws:
        ids, geom = wd["nodes"], wd["geometry"]
        tags = wd.get("tags", {})
        for nid, g in zip(ids, geom):
            nodes[nid] = P.fwd(g["lon"], g["lat"])
        one = tags.get("oneway", "")
        implied = tags.get("highway") in ("motorway", "motorway_link") or tags.get("junction") == "roundabout"
        fwd_only = directed and (one in ("yes", "true", "1") or (implied and one != "no"))
        rev_only = directed and one == "-1"
        for u, v in zip(ids, ids[1:]):
            w = math.dist(nodes[u], nodes[v])
            if not rev_only: add(u, v, w, wd["id"])
            if not fwd_only: add(v, u, w, wd["id"])
    return nodes, adj


def route(nodes, adj, A: Point, B: Point, k=10, snap_m=350):
    near = lambda p: sorted(((math.dist(xy, (p.x, p.y)), n) for n, xy in nodes.items()), key=lambda t: t[0])[:k]
    starts = [(d, n) for d, n in near(A) if d <= snap_m]
    ends = {n: d for d, n in near(B) if d <= snap_m}
    if not starts or not ends:
        raise ValueError("start or end point isn't on the network (nothing within 350 m)")
    dist = {n: d for d, n in starts}; prev = {}
    heap = [(d, n) for d, n in starts]; heapq.heapify(heap)
    while heap:
        d, u = heapq.heappop(heap)
        if d > dist.get(u, 1e18):
            continue
        if u in ends:
            path, wids = [u], []
            while path[-1] in prev:
                p, wid = prev[path[-1]]; path.append(p); wids.append(wid)
            path.reverse()
            return [nodes[n] for n in path], sorted(set(wids))
        for v, w, wid in adj.get(u, []):
            nd = d + w
            if nd < dist.get(v, 1e18):
                dist[v] = nd; prev[v] = (u, wid); heapq.heappush(heap, (nd, v))
    raise ValueError("no connected path between start and end along this feature")


# ---------------------------------------------------------------- one feature
def build_line(spec: dict, county_boundary_ll):
    hints = [a["near"] for a in (spec["from"], spec["to"]) if a.get("near")]
    hints += [a["point"] for a in (spec["from"], spec["to"]) if a.get("point")]
    P = Proj(sum(h[1] for h in hints) / len(hints))
    ws = ways(spec["match"], bbox_of(hints, spec.get("pad_m", 3000)))
    if not ws:
        raise ValueError(f"no OpenStreetMap ways match {spec['match']}")
    target = unary_union([LineString([P.fwd(g["lon"], g["lat"]) for g in w["geometry"]]) for w in ws if len(w["geometry"]) > 1])
    cb = transform(P.fwd, county_boundary_ll) if county_boundary_ll is not None else None
    A, how_a = resolve_anchor(spec["from"], target, P, cb)
    B, how_b = resolve_anchor(spec["to"], target, P, cb)
    nodes, adj = build_graph(ws, P, directed=spec.get("directed", "highway" in spec["match"]))
    coords, wids = route(nodes, adj, A, B)
    line = LineString(coords)
    a_d, b_d = line.project(A), line.project(B)
    if b_d - a_d > 1:
        line = substring(line, a_d, b_d)
    line = line.simplify(1.0)                         # 1 m: removes duplicate points only
    straight = A.distance(B)
    info = {"from": how_a, "to": how_b, "osm_ways": wids, "length_mi": round(line.length / MILE, 2),
            "straight_mi": round(straight / MILE, 2)}
    return line, P, info


def band(line_m, P: Proj, half_width_m: float):
    poly = line_m.buffer(half_width_m, cap_style=1, join_style=1, quad_segs=8).simplify(2.0)
    return transform(P.inv, poly)


def site(spec: dict):
    a = spec["at"]; hint = a.get("near") or a.get("point")
    P = Proj(hint[1])
    if "point" in a:
        pt = Point(P.fwd(*a["point"])); how = "given point"
    elif "crosses" in a and "match" in spec:
        ws = ways(spec["match"], bbox_of([hint], 1500))
        target = unary_union([LineString([P.fwd(g["lon"], g["lat"]) for g in w["geometry"]]) for w in ws if len(w["geometry"]) > 1])
        pt, how = resolve_anchor(a, target, P)
    else:
        pt, how = resolve_anchor(a, None, P)
    if spec.get("area"):
        # Use the real mapped outline (yard, station, plant) that contains or touches the point.
        lng, lat = P.inv(pt.x, pt.y)
        res = overpass(f'(way{spec["area"]}(around:{spec.get("radius_m", 150)},{lat},{lng});'
                       f'relation{spec["area"]}(around:{spec.get("radius_m", 150)},{lat},{lng}););out geom;')
        polys = []
        for el in res.get("elements", []):
            rings = [el.get("geometry")] if el["type"] == "way" else [m.get("geometry") for m in el.get("members", []) if m.get("role") == "outer"]
            for g in rings:
                if g and len(g) > 3:
                    polys.append(Polygon([P.fwd(c["lon"], c["lat"]) for c in g]).buffer(0))
        if polys:
            best = sorted(polys, key=lambda q: (not q.contains(pt), q.distance(pt), -q.area))[0]
            return transform(P.inv, best), {"at": how + "; outline from OpenStreetMap", "area_m2": round(best.area)}
    poly = transform(P.inv, pt.buffer(spec.get("radius_m", 150), quad_segs=16))
    return poly, {"at": how, "radius_m": spec.get("radius_m", 150)}


def rnd(geom):
    def r(c):
        return [r(x) for x in c] if isinstance(c[0], (list, tuple)) else [round(c[0], 6), round(c[1], 6)]
    g = mapping(geom); return {"type": g["type"], "coordinates": r(g["coordinates"])}


# ---------------------------------------------------------------- main
def county_outline():
    p = GEO / "places.geojson"
    if not p.exists():
        return None
    polys = [shape(f["geometry"]) for f in json.loads(p.read_text())["features"] if f["properties"]["kind"] != "neighborhood"]
    return unary_union([g.buffer(0) for g in polys]).boundary


def main(only: list[str]) -> int:
    county = county_outline()
    rp = SPECS / "report.json"
    old = json.loads(rp.read_text())["projects"] if rp.exists() else {}
    report = {"built": datetime.now(timezone.utc).isoformat(timespec="seconds"), "projects": dict(old)}
    def save():
        rp.write_text(json.dumps(report, indent=1) + "\n")
    for spec_file in sorted(SPECS.glob("*.json")):
        if spec_file.name == "report.json":
            continue
        specs = json.loads(spec_file.read_text())["projects"]
        # Projects without a good shape go first, so a busy-server run still makes progress.
        for pid, spec in sorted(specs.items(), key=lambda kv: (old.get(kv[0], {}).get("status") == "ok", kv[0])):
            if only and pid not in only:
                continue
            if time.time() - T0 > BUDGET_S:
                print(f"[later] {pid}: time budget used; kept previous shape", flush=True); continue
            print(f"--- {pid}", flush=True)
            if not spec.get("features"):
                report["projects"][pid] = {"status": "no shape", "scope": spec.get("scope")}
                continue
            feats, notes, ok = [], [], True
            for f in spec["features"]:
                try:
                    if f["type"] == "line":
                        line_m, P, info = build_line(f, county)
                        exp = f.get("expect_mi")
                        if exp and abs(info["length_mi"] - exp) / exp > f.get("tolerance", 0.15):
                            raise ValueError(f"length {info['length_mi']} mi vs stated {exp} mi")
                        if info["straight_mi"] > 0.3 and info["length_mi"] > info["straight_mi"] * f.get("max_detour", 1.6):
                            raise ValueError(f"path {info['length_mi']} mi is much longer than the {info['straight_mi']} mi between its ends")
                        feats.append({"type": "Feature", "geometry": rnd(transform(P.inv, line_m)),
                                      "properties": {"role": "project", "quality": "mapped", "label": f.get("label", ""), **info}})
                        if f.get("band_m", 0):
                            feats.append({"type": "Feature", "geometry": rnd(band(line_m, P, f["band_m"])),
                                          "properties": {"role": "band", "quality": "mapped"}})
                        notes.append(info)
                    elif f["type"] == "site":
                        poly, info = site(f)
                        feats.append({"type": "Feature", "geometry": rnd(poly),
                                      "properties": {"role": "site", "quality": "mapped", "label": f.get("label", ""), **info}})
                        notes.append(info)
                except Exception as exc:                 # noqa: BLE001
                    ok = False; notes.append({"error": str(exc), "feature": f.get("label") or f["type"]})
                    print(f"[check] {pid}: {exc}")
            report["projects"][pid] = {"status": "ok" if ok else "check", "features": notes}
            if ok:
                (GEO / f"{pid}.geojson").write_text(json.dumps({
                    "type": "FeatureCollection",
                    "source": "© OpenStreetMap contributors (ODbL); limits from the agency's project description",
                    "limits": spec.get("limits", ""),
                    "features": feats}, separators=(",", ":")))
                print(f"[ok] {pid}: " + "; ".join(f"{n.get('length_mi', '')} mi" if "length_mi" in n else n.get("at", "") for n in notes), flush=True)
            save()
    save()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
