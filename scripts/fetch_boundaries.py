"""Download official LA County place boundaries and save a small, simplified copy.

Source: LA County Countywide Statistical Areas (CSA), LA County Enterprise GIS / DPW.
It covers every incorporated city, every LA City neighborhood, Long Beach communities,
and every unincorporated community, with no gaps or overlaps.

Output: data/geo/places.geojson, one feature per place:
  properties: name, kind (city | neighborhood | unincorporated), parent (city name or null)
Whole-city shapes for cities split into neighborhoods (Los Angeles, Long Beach) are
merged from their parts so "Los Angeles" can be searched as one place.

Runs in GitHub Actions (needs internet + shapely), not on the public site.
"""
from __future__ import annotations

import json
import sys
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path

from shapely.geometry import mapping, shape
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "geo" / "places.geojson"
SOURCES = [
    "https://dpw.gis.lacounty.gov/dpw/rest/services/GIS_Web_Services/MapServer/4/query",
    "https://services.arcgis.com/RmCCgQtiZLDCtblq/ArcGIS/rest/services/Location_Service_Info/FeatureServer/4/query",
]
UA = "coplanla-bot/0.1 (+https://github.com/thejordanbautista/civicLA)"
TOLERANCE = 0.0002   # degrees, about 20 m: plenty for outlines at city scale
PRECISION = 5        # decimal places, about 1 m


def fetch(base: str) -> list[dict]:
    feats, offset = [], 0
    while True:
        q = urllib.parse.urlencode({
            "where": "1=1", "outFields": "*", "returnGeometry": "true",
            "outSR": "4326", "f": "geojson", "resultOffset": offset, "resultRecordCount": 500,
        })
        req = urllib.request.Request(f"{base}?{q}", headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=120) as r:
            page = json.load(r)
        got = page.get("features", [])
        feats += got
        if not got or not (page.get("exceededTransferLimit") or page.get("properties", {}).get("exceededTransferLimit")):
            if len(got) < 500:
                break
        offset += len(got)
    return feats


def field(props: dict, *names: str) -> str:
    low = {k.lower(): v for k, v in props.items()}
    for n in names:
        v = low.get(n.lower())
        if v not in (None, ""):
            return str(v).strip()
    return ""


def rnd(geom):
    def r(c):
        return [r(x) for x in c] if isinstance(c[0], (list, tuple)) else [round(c[0], PRECISION), round(c[1], PRECISION)]
    g = mapping(geom)
    return {"type": g["type"], "coordinates": r(g["coordinates"])}


def main() -> int:
    raw, used = None, None
    for src in SOURCES:
        try:
            raw = fetch(src)
            if len(raw) > 100:
                used = src
                break
        except Exception as exc:
            print(f"[skip] {src}: {exc}")
    if not raw:
        print("No source answered; keeping the existing file.")
        return 1
    print(f"{len(raw)} CSA features from {used}")
    print("fields:", sorted(raw[0]["properties"].keys()))

    parts = defaultdict(list)           # (name, kind, parent) -> [geoms]
    city_parts = defaultdict(list)      # city -> [geoms] for whole-city shapes
    for f in raw:
        if not f.get("geometry"):
            continue
        p = f["properties"]
        g = shape(f["geometry"]).buffer(0)
        ctype = field(p, "CITY_TYPE").lower()
        city = field(p, "LCITY", "CITY_NAME")
        comm = field(p, "COMMUNITY")
        if ctype.startswith("unincorp"):
            name = comm or field(p, "LABEL").replace("Unincorporated - ", "")
            parts[(name, "unincorporated", None)].append(g)
        elif comm and city and comm.lower() != city.lower():
            parts[(comm, "neighborhood", city)].append(g)
            city_parts[city].append(g)
        else:
            parts[(city or field(p, "LABEL"), "city", None)].append(g)

    for city, gs in city_parts.items():
        parts[(city, "city", None)].extend(gs)

    features = []
    for (name, kind, parent), gs in sorted(parts.items()):
        geom = unary_union(gs).simplify(TOLERANCE, preserve_topology=True)
        if geom.is_empty:
            continue
        features.append({"type": "Feature",
                         "properties": {"name": name, "kind": kind, "parent": parent},
                         "geometry": rnd(geom)})

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({
        "type": "FeatureCollection",
        "source": used,
        "attribution": "LA County Enterprise GIS, Countywide Statistical Areas",
        "features": features,
    }, separators=(",", ":"), ensure_ascii=False))
    kinds = defaultdict(int)
    for f in features:
        kinds[f["properties"]["kind"]] += 1
    print(f"wrote {len(features)} places {dict(kinds)} -> {OUT} ({OUT.stat().st_size // 1024} KB)")
    write_cpas()
    return 0


CPA_URL = "https://services5.arcgis.com/7nsPwEMP38bSkCjy/ArcGIS/rest/services/CPA/FeatureServer/0/query"
CPA_OUT = ROOT / "data" / "geo" / "la-cpa.geojson"


def write_cpas() -> None:
    """City of LA Community Plan Areas (LA City Planning), for plan updates that cover a whole area."""
    try:
        feats = fetch(CPA_URL)
    except Exception as exc:                 # noqa: BLE001
        print(f"community plan areas: failed ({exc}); keeping the old file")
        return
    out = []
    for f in feats:
        name = field(f.get("properties") or {}, "NAME_ALF", "NAME")
        if not name or not f.get("geometry"):
            continue
        geom = shape(f["geometry"]).buffer(0).simplify(TOLERANCE / 2, preserve_topology=True)
        out.append({"type": "Feature", "properties": {"name": name}, "geometry": rnd(geom)})
    CPA_OUT.write_text(json.dumps({"type": "FeatureCollection", "source": CPA_URL,
                                   "attribution": "Los Angeles City Planning, Community Plan Areas",
                                   "features": out}, separators=(",", ":"), ensure_ascii=False))
    print(f"wrote {len(out)} community plan areas -> {CPA_OUT}")


if __name__ == "__main__":
    sys.exit(main())
