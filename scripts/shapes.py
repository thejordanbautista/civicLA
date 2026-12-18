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


# ---------------------------------------------------------------- local OpenStreetMap extract
# The workflow downloads a weekly Geofabrik extract, trims it to LA County roads, rail and stations
# with osmium, and exports it as GeoJSON lines (OSM_LOCAL). Queries then run here, in seconds,
# instead of waiting on the busy public Overpass servers. Overpass stays as the fallback.
OSM_LOCAL = os.environ.get("OSM_LOCAL", str(ROOT / ".cache" / "osm" / "la.geojsonseq"))
_osm = None
def _local():
    global _osm
    if _osm is not None:
        return _osm or None
    path = Path(OSM_LOCAL)
    if not path.exists():
        _osm = False; return None
    t = time.time(); els = []
    with path.open() as fh:
        for line in fh:
            line = line.strip().lstrip("\x1e")
            if not line:
                continue
            f = json.loads(line); pr = f.get("properties") or {}; g = f.get("geometry") or {}
            tags = {k: str(v) for k, v in pr.items() if not k.startswith("@")}
            gt, c = g.get("type"), g.get("coordinates")
            if gt == "LineString":
                parts, kind = [c], "way"
            elif gt == "Polygon":
                parts, kind = [c[0]], "area"
            elif gt == "MultiPolygon":
                parts, kind = [poly[0] for poly in c], "area"
            elif gt == "Point":
                parts, kind = [[c]], "node"
            else:
                continue
            for coords in parts:
                xs = [q[0] for q in coords]; ys = [q[1] for q in coords]
                els.append({"kind": kind, "id": f"{pr.get('@type', '')}{pr.get('@id', '')}", "tags": tags, "coords": coords,
                            "bb": (min(xs), min(ys), max(xs), max(ys))})
    _osm = els
    print(f"    local OSM: {len(els)} features in {time.time() - t:.1f}s", flush=True)
    return _osm


def _match(tags: dict, f: dict) -> bool:
    if f.get("any") and not any(tags.get(k) in vs for k, vs in f["any"].items()):
        return False
    for k in ("highway", "railway"):
        if f.get(k) and tags.get(k) not in f[k]:
            return False
    if f.get("ref") and not re.search(rf"(^|;) ?{f['ref']}($|;)", tags.get("ref", "")):
        return False
    if f.get("name") and not re.search(f["name"], tags.get("name", ""), re.I):
        return False
    if f.get("usage") and tags.get("usage") not in f["usage"]:
        return False
    if f.get("no_service") and "service" in tags:
        return False
    for k, v in (f.get("eq") or {}).items():
        if tags.get(k) != v:
            return False
    return True


def _near(el, lng, lat, r_m) -> bool:
    kx = 111_320 * math.cos(math.radians(lat)); ky = 110_540
    x0, y0, x1, y1 = el["bb"]
    if x1 < lng - r_m / kx or x0 > lng + r_m / kx or y1 < lat - r_m / ky or y0 > lat + r_m / ky:
        return False
    cs = el["coords"]
    if el["kind"] == "area" and len(cs) > 3 and Polygon([((x - lng) * kx, (y - lat) * ky) for x, y in cs]).buffer(0).contains(Point(0, 0)):
        return True
    if len(cs) == 1:
        return math.hypot((cs[0][0] - lng) * kx, (cs[0][1] - lat) * ky) <= r_m
    line = LineString([((x - lng) * kx, (y - lat) * ky) for x, y in cs])
    return line.distance(Point(0, 0)) <= r_m


def _as_way(el) -> dict:
    # Shared OSM nodes share exact coordinates, so rounded coordinates stand in for node ids.
    return {"type": "way", "id": el["id"], "tags": el["tags"],
            "nodes": [(round(x, 7), round(y, 7)) for x, y in el["coords"]],
            "geometry": [{"lon": x, "lat": y} for x, y in el["coords"]]}


def parse_eq(q: str) -> dict:
    return dict(re.findall(r'\["([^"]+)"="([^"]+)"\]', q))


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
    L = _local()
    if L:
        return [_as_way(el) for el in L if el["kind"] == "way" and len(el["coords"]) > 1
                and not (el["bb"][2] < w or el["bb"][0] > e or el["bb"][3] < s or el["bb"][1] > n) and _match(el["tags"], f)]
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
        L = _local()
        if L:
            rr = a.get("radius", 3000)
            els = [{"lon": sum(c[0] for c in el["coords"]) / len(el["coords"]), "lat": sum(c[1] for c in el["coords"]) / len(el["coords"])}
                   for el in L if re.search(name, el["tags"].get("name", ""), re.I)
                   and ("station" not in a or re.search("station|halt", el["tags"].get("railway", "") + el["tags"].get("public_transport", "")))
                   and _near(el, hint[0], hint[1], rr)]
        else:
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
        L = _local()
        if L:
            found = [_as_way(el) for el in L if el["kind"] == "way" and len(el["coords"]) > 1 and _match(el["tags"], c) and _near(el, hint[0], hint[1], r)]
        else:
            found = overpass(f'way{tagq(c)}(around:{r},{hint[1]},{hint[0]});out geom;').get("elements", [])
        lines = [LineString([P.fwd(g["lon"], g["lat"]) for g in el["geometry"]]) for el in found if len(el.get("geometry", [])) > 1]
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
def build_graph(ws: list[dict], P: Proj, directed: bool, gap_m: float = 0):
    nodes, adj, owner, ends = {}, {}, {}, []
    def add(u, v, w, wid):
        adj.setdefault(u, []).append((v, w, wid))
    for wd in ws:
        ids, geom = wd["nodes"], wd["geometry"]
        tags = wd.get("tags", {})
        for nid, g in zip(ids, geom):
            nodes[nid] = P.fwd(g["lon"], g["lat"]); owner.setdefault(nid, set()).add(wd["id"])
        ends += [ids[0], ids[-1]]
        one = tags.get("oneway", "")
        implied = tags.get("highway") in ("motorway", "motorway_link") or tags.get("junction") == "roundabout"
        fwd_only = directed and (one in ("yes", "true", "1") or (implied and one != "no"))
        rev_only = directed and one == "-1"
        for u, v in zip(ids, ids[1:]):
            w = math.dist(nodes[u], nodes[v])
            if not rev_only: add(u, v, w, wd["id"])
            if not fwd_only: add(v, u, w, wd["id"])
    if gap_m:
        # Bridge small breaks in the mapped network (a busway interrupted at a junction, a missing link)
        # by joining a way's loose end to the nearest node of another way within gap_m.
        cell = {}
        for n, (x, y) in nodes.items():
            cell.setdefault((int(x // gap_m), int(y // gap_m)), []).append(n)
        for e in set(ends):
            if len(owner[e]) > 1:             # already joined to another way here
                continue
            x, y = nodes[e]; cx, cy = int(x // gap_m), int(y // gap_m); best = None
            for i in (-1, 0, 1):
                for j in (-1, 0, 1):
                    for n in cell.get((cx + i, cy + j), []):
                        if owner[n] & owner[e]:
                            continue
                        d = math.dist(nodes[n], (x, y))
                        if d <= gap_m and (best is None or d < best[0]):
                            best = (d, n)
            if best:
                add(e, best[1], best[0] * 1.5, "gap"); add(best[1], e, best[0] * 1.5, "gap")
    return nodes, adj


P_INV = None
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
            return [nodes[n] for n in path], sorted(set(wids), key=str)
        for v, w, wid in adj.get(u, []):
            nd = d + w
            if nd < dist.get(v, 1e18):
                dist[v] = nd; prev[v] = (u, wid); heapq.heappush(heap, (nd, v))
    # Say how far the reachable part gets, so a recipe can be fixed (gap size, wrong tags).
    far = min(dist, key=lambda n: math.dist(nodes[n], (B.x, B.y)))
    raise ValueError(f"no connected path between start and end along this feature; from the start it reaches "
                     f"{len(dist)} nodes, closest {math.dist(nodes[far], (B.x, B.y)):.0f} m from the end at "
                     f"{P_INV(nodes[far]) if P_INV else nodes[far]}")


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
    directed = spec.get("directed", "highway" in spec["match"])
    tries = [(directed, 0, ws), (False, 0, ws), (False, 80, ws), (False, 250, ws)]
    if spec.get("max_gap_m", 0) > 250:
        tries.append((False, spec["max_gap_m"], ws))
    if spec["match"].get("no_service"):
        # some main-line track is tagged as a siding or crossover; allow it as a last resort
        loose = ways({k: v for k, v in spec["match"].items() if k != "no_service"}, bbox_of(hints, spec.get("pad_m", 3000)))
        tries += [(False, 80, loose), (False, max(250, spec.get("max_gap_m", 0)), loose)]
    global P_INV
    P_INV = lambda xy: tuple(round(v, 5) for v in P.inv(*xy))
    for k, (dr, gap, wset) in enumerate(tries):
        try:
            nodes, adj = build_graph(wset, P, directed=dr, gap_m=gap)
            coords, wids = route(nodes, adj, A, B)
            break
        except ValueError as exc:
            print(f"      try {k} (directed={dr}, gap={gap} m): {exc}", flush=True)
            if k == len(tries) - 1:
                raise
    bridged = "gap" in wids
    wids = [w for w in wids if w != "gap"]
    line = LineString(coords)
    a_d, b_d = line.project(A), line.project(B)
    if b_d - a_d > 1:
        line = substring(line, a_d, b_d)
    line = line.simplify(1.0)                         # 1 m: removes duplicate points only
    straight = A.distance(B)
    info = {"from": how_a, "to": how_b, "osm_ways": wids, "length_mi": round(line.length / MILE, 2),
            "straight_mi": round(straight / MILE, 2)}
    if bridged:
        info["gaps_bridged_m"] = gap
    return line, P, info


def official_paths(source: str) -> list[list[list[float]]]:
    """Lines an agency publishes itself, e.g. 'metro-gis:noho-pasadena-corridor' (LA Metro's project layer)."""
    kind, key = source.split(":", 1)
    if kind == "metro-gis":
        rec = json.loads((ROOT / "data" / "catalog" / "metro-gis.json").read_text())["projects"][key]
        return [p for f in rec["features"] for p in f["paths"]]
    raise ValueError(f"unknown source {source}")


def build_snap(spec: dict):
    """Snap an official but schematic line (a planning map drawn with long straight strokes) onto the real
    streets or tracks it follows. Only OpenStreetMap ways within corridor_m of the official line are used,
    and each one costs more the farther it strays from it, so the route keeps to the line the agency drew
    while taking every real curve and corner."""
    paths = official_paths(spec["source"])
    allpts = [pt for p in paths for pt in p]
    P = Proj(sum(y for _, y in allpts) / len(allpts))
    corridor = spec.get("corridor_m", 250)
    off_lines = [ln for ln in (LineString([P.fwd(*pt) for pt in p]) for p in paths) if ln.length >= 100]
    off = unary_union(off_lines)
    zone = off.buffer(corridor)
    ws = [w for w in ways(spec["match"], bbox_of(allpts, corridor + 500))
          if len(w["geometry"]) > 1 and LineString([P.fwd(g["lon"], g["lat"]) for g in w["geometry"]]).intersects(zone)]
    if not ws:
        raise ValueError(f"no OpenStreetMap ways match {spec['match']} along the official line")
    nodes, adj = build_graph(ws, P, directed=False, gap_m=spec.get("gap_m", 60))
    # re-weight every edge by how far it sits from the official line
    scale = spec.get("stray_m", 60)
    for u, edges in adj.items():
        new = []
        for v, w, wid in edges:
            mx, my = (nodes[u][0] + nodes[v][0]) / 2, (nodes[u][1] + nodes[v][1]) / 2
            d = off.distance(Point(mx, my))
            new.append((v, w * (1 + (d / scale) ** 2), wid))
        adj[u] = new
    out, wids_all, info = [], set(), {"legs": 0, "legs_snapped": 0}
    step = spec.get("step_m", 600)
    for ln in off_lines:
        # Leg by leg along the official line: each leg is routed on the street network; a leg that can't be
        # (a tunnel, a stretch of private right-of-way) keeps the agency's own stroke.
        n = max(1, round(ln.length / step))
        cuts = [ln.interpolate(i / n, normalized=True) for i in range(n + 1)]
        coords = []
        for A, B in zip(cuts, cuts[1:]):
            info["legs"] += 1
            seg = substring(ln, ln.project(A), ln.project(B))
            leg = None
            try:
                c, wids = route(nodes, adj, A, B, k=12, snap_m=spec.get("snap_m", 150))
                cand = LineString(c) if len(c) > 1 else None
                if cand is not None:
                    off_by = max(cand.distance(seg.interpolate(t, normalized=True)) for t in (0, .25, .5, .75, 1))
                    back = max(seg.distance(Point(xy)) for xy in c[:: max(1, len(c) // 20)])
                    if off_by <= spec.get("max_off_m", 120) and back <= spec.get("max_off_m", 120) and cand.length <= seg.length * 1.5 + 100:
                        leg = list(cand.coords); wids_all |= {w for w in wids if w != "gap"}
                        info["legs_snapped"] += 1
            except ValueError:
                pass
            leg = leg or list(seg.coords)
            coords += leg if not coords else leg[1:] if math.dist(coords[-1], leg[0]) < 1 else leg
        out.append(LineString(coords).simplify(1.0))
    share = info["legs_snapped"] / max(1, info["legs"])
    if share < spec.get("min_share", 0.6):
        raise ValueError(f"only {info['legs_snapped']} of {info['legs']} legs follow mapped streets")
    info["snapped_share"] = round(share, 2)
    if share < 0.9:
        spec = {**spec, "quality": "approximate"}
    line = unary_union(out) if len(out) > 1 else out[0]
    info.update({"source": spec["source"], "osm_ways": sorted(wids_all, key=str)[:200], "length_mi": round(line.length / MILE, 2),
                 "quality": spec.get("quality", "mapped")})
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
        L = _local()
        if L:
            eq = parse_eq(spec["area"])
            elements = [{"type": "way", "geometry": [{"lon": x, "lat": y} for x, y in el["coords"]]}
                        for el in L if el["kind"] == "area" and all(el["tags"].get(k) == v for k, v in eq.items())
                        and _near(el, lng, lat, spec.get("radius_m", 150))]
        else:
            elements = overpass(f'(way{spec["area"]}(around:{spec.get("radius_m", 150)},{lat},{lng});'
                                f'relation{spec["area"]}(around:{spec.get("radius_m", 150)},{lat},{lng}););out geom;').get("elements", [])
        polys = []
        for el in elements:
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
                                      "properties": {"role": "project", "quality": f.get("quality", "mapped"), "label": f.get("label", ""), **info}})
                        if f.get("band_m", 0):
                            feats.append({"type": "Feature", "geometry": rnd(band(line_m, P, f["band_m"])),
                                          "properties": {"role": "band", "quality": f.get("quality", "mapped")}})
                        notes.append(info)
                    elif f["type"] == "snap":
                        line_m, P, info = build_snap(f)
                        feats.append({"type": "Feature", "geometry": rnd(transform(P.inv, line_m)),
                                      "properties": {"role": "project", "snapped": True,
                                                     "label": f.get("label", ""), **info}})
                        if f.get("band_m", 0):
                            feats.append({"type": "Feature", "geometry": rnd(band(line_m, P, f["band_m"])),
                                          "properties": {"role": "band", "quality": f.get("quality", "mapped")}})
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
