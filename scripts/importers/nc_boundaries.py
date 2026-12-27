"""Neighborhood council boundaries, from the City of LA's ArcGIS organization (EmpowerLA's published layer).

  https://services5.arcgis.com/7nsPwEMP38bSkCjy/ArcGIS/rest/services/Neighborhood_Council_Boundaries_(2018)/FeatureServer/0

99 certified councils, each a polygon with its name. build.py uses them to tie each council's meetings to
the places it covers, so a place always shows its own neighborhood council (names alone don't match:
"Historic Highland Park" covers Highland Park). Read weekly; kept as is between reads.

Writes data/catalog/nc-boundaries.json (GeoJSON FeatureCollection).
"""
from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

LAYER = "https://services5.arcgis.com/7nsPwEMP38bSkCjy/ArcGIS/rest/services/Neighborhood_Council_Boundaries_(2018)/FeatureServer/0"
UA = "coplanla/1.0 (+https://github.com/thejordanbautista/civicLA; public civic directory)"


def run(path: Path, max_age_days: int = 7) -> list[dict]:
    if path.exists():
        old = json.loads(path.read_text())
        age = time.time() - datetime.fromisoformat(old.get("checked", "2000-01-01T00:00:00+00:00")).timestamp()
        if old.get("features") and age < max_age_days * 86400:
            print(f"nc-boundaries: {len(old['features'])} councils (kept, read {age / 86400:.1f} days ago)")
            return old["features"]
    q = urllib.parse.urlencode({"where": "1=1", "outFields": "Name", "outSR": 4326, "f": "geojson",
                                "geometryPrecision": 5, "maxAllowableOffset": 0.0001})
    req = urllib.request.Request(f"{LAYER}/query?{q}", headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=90) as r:
        fc = json.load(r)
    feats = [{"type": "Feature", "properties": {"name": f["properties"]["Name"].strip()}, "geometry": f["geometry"]}
             for f in fc.get("features", []) if f.get("geometry") and (f.get("properties") or {}).get("Name")]
    if len(feats) < 80:
        raise RuntimeError(f"only {len(feats)} councils came back")
    path.write_text(json.dumps({"source": LAYER, "checked": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                "type": "FeatureCollection", "features": feats}))
    print(f"nc-boundaries: {len(feats)} councils read")
    return feats
